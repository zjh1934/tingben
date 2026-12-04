package com.tingben.app.core

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.media.ExifInterface
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.util.Locale
import kotlin.math.max

/**
 * R422 · 「手动上传诊断日志」的图片与文字注释准备层。
 *
 * 用户口径（R422 原话）：日志不是自动上传，是手动上传；还要能上传
 * 「图片加注文字注释」。所以这一层只做「用户点上传之后、任何 PUT 之前」
 * 的本地准备：选进来的图压到 RULES 单文件上限内、每张图的注释过一遍
 * 凭证黑名单，任何一张不合格就整次会话中止并给可点的中文提示，
 * 绝不静默丢图、绝不先传一半再补。
 *
 * 零新依赖：平台自带 BitmapFactory / Canvas / android.media.ExifInterface
 * （API 24+，minSdk 26 可用），不引 androidx.exifinterface、不引 Coil。
 * 全程不读剪贴板、不监听网络、不排重试队列、不做 OCR。
 */
internal object LogUploadImages {

    // R422 · 配额取 diagnostic-vault/registry.json 已有真值，不另立一套：
    // image_max_per_session=3 / image_max_single_kb=600 / image_long_edge=1080 /
    // image_role=shot01,shot02,shot03 / session_files=8 / session_mb=8。
    const val MAX_IMAGES = 3
    private const val IMAGE_LIMIT_BYTES = 600 * 1024  // 单图硬限 600 KB（registry）
    private const val MAX_EDGE = 1080                 // 解码长边，先 bounds 后采样防 OOM
    private const val CAPTION_MAX = 120               // 与 RULES 第 6/8 章 note ≤120 字同口径

    internal data class ImagePart(
        val index: Int,
        val fileName: String,
        val bytes: ByteArray,
        val sha256: String,
        val caption: String,
    )

    internal sealed class Prep {
        data class Ok(val parts: List<ImagePart>, val totalBytes: Int) : Prep()
        data class Fail(val hint: String) : Prep()
    }

    /** 与 core/LogUpload.kt 的凭证黑名单同源，但只对用户主动写的注释生效。 */
    private val CAPTION_BLACK = listOf(
        Regex("ghp_[A-Za-z0-9]{20,}"),
        Regex("github_pat_[A-Za-z0-9_]{20,}"),
        Regex("(gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
        Regex("Authorization:\\s*Bearer\\s+\\S+", RegexOption.IGNORE_CASE),
        Regex("(?i)(token|sig|key)=[A-Za-z0-9%._-]{12,}"),
        Regex("1[3-9]\\d{9}"),
        Regex("[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}"),
        Regex("《[^》]{1,40}》"),
        Regex("/data/data/|/storage/emulated/0/"),
        Regex("^[A-Za-z0-9_\\-]{32,}$"),
    )

    /** 完整 SHA-256：会话单 attachments[] 记全值，files[] 取前 12（RULES 第 6 章）。 */
    private fun sha256(b: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(b)
            .joinToString("") { String.format(Locale.US, "%02x", it) }

    private fun sampleSize(w: Int, h: Int): Int {
        var s = 1
        val longest = max(w, h)
        while (longest / (s * 2) > MAX_EDGE) s *= 2
        return s.coerceAtLeast(1)
    }

    /** content Uri 每次都要重新开流；第一个流被 EXIF 消费后不能接着 decode。 */
    private fun decode(c: Context, uri: Uri, shrink: Double): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        try {
            c.contentResolver.openInputStream(uri)?.use {
                BitmapFactory.decodeStream(it, null, bounds)
            }
        } catch (_: Throwable) { return null }
        val w = bounds.outWidth
        val h = bounds.outHeight
        if (w <= 0 || h <= 0) return null
        var base = sampleSize(w, h)
        if (shrink < 1.0) base = (base / shrink).toInt().coerceAtLeast(1)
        val opts = BitmapFactory.Options().apply { inSampleSize = base }
        val raw = try {
            c.contentResolver.openInputStream(uri)?.use {
                BitmapFactory.decodeStream(it, null, opts)
            }
        } catch (_: Throwable) { null } ?: return null

        val deg = try {
            c.contentResolver.openInputStream(uri)?.use {
                when (ExifInterface(it).getAttributeInt(
                    ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
                    ExifInterface.ORIENTATION_ROTATE_90 -> 90f
                    ExifInterface.ORIENTATION_ROTATE_180 -> 180f
                    ExifInterface.ORIENTATION_ROTATE_270 -> 270f
                    else -> 0f
                }
            }
        } catch (_: Throwable) { 0f } ?: 0f

        val turned = if (deg == 0f) raw else {
            val m = Matrix().apply { postRotate(deg) }
            Bitmap.createBitmap(raw, 0, 0, raw.width, raw.height, m, true)
        }
        // 统一铺白底再转 JPEG，避免带 alpha 的 PNG 压出黑底
        val flat = Bitmap.createBitmap(turned.width, turned.height, Bitmap.Config.ARGB_8888)
        Canvas(flat).apply {
            drawColor(Color.WHITE)
            drawBitmap(turned, 0f, 0f, Paint(Paint.ANTI_ALIAS_FLAG))
        }
        if (turned !== raw) turned.recycle()
        if (flat !== raw) raw.recycle()
        return flat
    }

    private fun compress(bmp: Bitmap): ByteArray? {
        val ladder = intArrayOf(92, 77, 62, 47)
        var best: ByteArray? = null
        for (q in ladder) {
            val bos = ByteArrayOutputStream()
            val ok = bmp.compress(Bitmap.CompressFormat.JPEG, q, bos)
            if (!ok) continue
            val arr = bos.toByteArray()
            if (arr.size <= IMAGE_LIMIT_BYTES) return arr
            if (best == null || arr.size < best!!.size) best = arr
        }
        return best
    }

    /**
     * 只做本地准备，零网络。全部成功才返回 Ok；任何一张失败都整次 Fail，
     * 调用方据此根本不发起 PUT，天然不会留下「传了一半」的残目录。
     */
    suspend fun prepare(c: Context, items: List<Pair<Uri, String>>): Prep =
        withContext(Dispatchers.IO) {
            if (items.size > MAX_IMAGES) {
                return@withContext Prep.Fail("一次最多带 $MAX_IMAGES 张图，请先少选几张")
            }
            val parts = ArrayList<ImagePart>(items.size)
            var total = 0
            for ((i, item) in items.withIndex()) {
                val n = i + 1
                val caption = item.second.trim()
                if (caption.length > CAPTION_MAX) {
                    return@withContext Prep.Fail("第 $n 张图的注释超过 $CAPTION_MAX 字，请精简后再传")
                }
                if (CAPTION_BLACK.any { it.containsMatchIn(caption) }) {
                    return@withContext Prep.Fail(
                        "第 $n 张图的注释疑似含令牌 / 邮箱 / 手机号 / 书名 / 路径，请改写后再传")
                }
                var bmp = decode(c, item.first, 1.0)
                    ?: return@withContext Prep.Fail("第 $n 张图读不出来（可能是 HEIC 或已失效），请换一张")
                var bytes = compress(bmp)
                if (bytes == null || bytes.size > IMAGE_LIMIT_BYTES) {
                    bmp.recycle()
                    bmp = decode(c, item.first, 0.75)
                        ?: return@withContext Prep.Fail("第 $n 张图太大，压不到 600 KB，请裁一下再传")
                    bytes = compress(bmp)
                }
                bmp.recycle()
                val arr = bytes
                    ?: return@withContext Prep.Fail("第 $n 张图太大，压不到 600 KB，请裁一下再传")
                if (arr.size > IMAGE_LIMIT_BYTES) {
                    return@withContext Prep.Fail("第 $n 张图太大，压不到 600 KB，请裁一下再传")
                }
                val sha = sha256(arr)
                val name = String.format(Locale.US, "shot%02d.jpg", n)
                parts.add(ImagePart(n, name, arr, sha, caption))
                total += arr.size
            }
            Prep.Ok(parts, total)
        }
}
