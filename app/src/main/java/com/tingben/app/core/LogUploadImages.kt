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
 * R423 · 「手动上传诊断日志」的图片与文字注释准备层。
 *
 * 按 diagnostic-vault/RULES.md v1.2（远端权威规范）：
 *  · 附图不设固定张数上限，按单次会话 16 MiB 装，装不下的留在 App 列表再点一次；
 *  · 单图长边 1080、JPEG q82 起、目标 320 KB，压不到目标也收最终那份，
 *    只有超过单文件 2 MiB 才留在列表里，绝不静默丢图；
 *  · 文件名 img_{nn}_{sha8}.jpg，注释 ≤200 字进 _session.json.attachments[].caption；
 *  · 图片内文字不做 OCR；读不出来的图原地留红字提示，不替用户丢掉。
 *
 * 零新依赖：平台自带 BitmapFactory / Canvas / android.media.ExifInterface。
 * 只做本地准备，不做任何网络、不排重试队列、不读剪贴板、不监听网络。
 */
internal object LogUploadImages {

    const val SESSION_LIMIT_BYTES = 16 * 1024 * 1024   // RULES v1.2 第 9 章：单次会话 ≤16 MiB
    const val SESSION_RESERVE_BYTES = 64 * 1024        // 给 _session.json / manifest 留余量
    private const val SINGLE_HARD_BYTES = 2 * 1024 * 1024 // RULES 单文件 ≤2 MiB
    private const val TARGET_BYTES = 320 * 1024        // registry: image_max_single_kb
    private const val MAX_EDGE = 1080                  // registry: image_long_edge
    private const val CAPTION_MAX = 200                // registry: image_caption_max

    internal data class ImagePart(
        val index: Int,
        val fileName: String,
        val bytes: ByteArray,
        val sha8: String,
        val sha256: String,
        val caption: String,
    )

    internal sealed class Prep {
        data class Ok(
            val parts: List<ImagePart>,
            val totalBytes: Int,
            val remaining: List<Pair<Uri, String>>,
            val hint: String,
        ) : Prep()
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
        // 统一铺白底再转 JPEG，避免带 alpha 的 PNG 压出黑底；EXIF/GPS 随重编码丢掉。
        val flat = Bitmap.createBitmap(turned.width, turned.height, Bitmap.Config.ARGB_8888)
        Canvas(flat).apply {
            drawColor(Color.WHITE)
            drawBitmap(turned, 0f, 0f, Paint(Paint.ANTI_ALIAS_FLAG))
        }
        if (turned !== raw) turned.recycle()
        if (flat !== raw) raw.recycle()
        return flat
    }

    /** q82 起逐级降质；压不到 320 KB 也收最终那份，但必须压进 2 MiB。 */
    private fun compress(bmp: Bitmap): ByteArray? {
        val ladder = intArrayOf(82, 70, 55, 40)
        var best: ByteArray? = null
        for (q in ladder) {
            val bos = ByteArrayOutputStream()
            val ok = bmp.compress(Bitmap.CompressFormat.JPEG, q, bos)
            if (!ok) continue
            val arr = bos.toByteArray()
            if (arr.size <= TARGET_BYTES) return arr
            if (best == null || arr.size < best!!.size) best = arr
        }
        return best
    }

    /**
     * R426 · 只给「关于听本 → 上传诊断日志」列表里那一排小图看一眼。
     *
     * 选图回调里立刻做：复用同一套 decode（bounds 采样 / EXIF 转正 / 白底），
     * 再缩到 256 长边压成 q72 的小 JPEG。**不进上传会话、零网络、不写索引**；
     * 真正上传仍走 prepare() 的 1080 / q82 / 320KB / 16 MiB 口径，一字不动。
     * 读不出来返回 null，由 UI 在那一排原地留红字，绝不静默丢图。
     */
    suspend fun thumbnail(c: Context, uri: Uri): ByteArray? = withContext(Dispatchers.IO) {
        val bmp = decode(c, uri, 1.0) ?: return@withContext null
        val longest = max(bmp.width, bmp.height).toFloat()
        val small = if (longest > 256f) {
            val k = 256f / longest
            Bitmap.createScaledBitmap(
                bmp, (bmp.width * k).toInt().coerceAtLeast(1),
                (bmp.height * k).toInt().coerceAtLeast(1), true)
        } else bmp
        val bos = ByteArrayOutputStream()
        val ok = try { small.compress(Bitmap.CompressFormat.JPEG, 72, bos) }
        catch (_: Throwable) { false }
        if (small !== bmp) small.recycle()
        bmp.recycle()
        if (ok) bos.toByteArray() else null
    }

    /**
     * 只做本地准备，零网络。按 16 MiB 预算截取前缀：装得下的进本次会话，
     * 装不下 / 读不出 / 注释不合格的原样留在 App 列表里，机主再点一次接着传。
     */
    suspend fun prepare(c: Context, items: List<Pair<Uri, String>>, budgetBytes: Int): Prep =
        withContext(Dispatchers.IO) {
            if (budgetBytes <= 0) {
                return@withContext Prep.Ok(emptyList(), 0, items,
                    "这次会话预算已满，图留在列表里，再点一次接着传")
            }
            val parts = ArrayList<ImagePart>()
            val rest = ArrayList<Pair<Uri, String>>()
            var used = 0
            var hint = ""
            var stopped = false
            for ((i, item) in items.withIndex()) {
                if (stopped) { rest.add(item); continue }
                val n = i + 1
                val caption = item.second.trim()
                if (caption.length > CAPTION_MAX) {
                    rest.add(item)
                    hint = "第 $n 张图的注释超过 $CAPTION_MAX 字，已留在列表里，请精简后再传"
                    continue
                }
                if (CAPTION_BLACK.any { it.containsMatchIn(caption) }) {
                    rest.add(item)
                    hint = "第 $n 张图的注释疑似含令牌 / 邮箱 / 手机号 / 书名 / 路径，已留在列表里，请改写后再传"
                    continue
                }
                var bmp = decode(c, item.first, 1.0)
                if (bmp == null) {
                    rest.add(item)
                    hint = "第 $n 张图读不出来，已留在列表里，请换一张或移除"
                    continue
                }
                var bytes = compress(bmp)
                if (bytes == null || bytes.size > SINGLE_HARD_BYTES) {
                    bmp.recycle()
                    bmp = decode(c, item.first, 0.75)
                    if (bmp == null) {
                        rest.add(item)
                        hint = "第 $n 张图二次解码失败，已留在列表里，请换一张或移除"
                        continue
                    }
                    bytes = compress(bmp)
                }
                bmp.recycle()
                val arr = bytes
                if (arr == null || arr.size > SINGLE_HARD_BYTES) {
                    rest.add(item)
                    hint = "第 $n 张图压不到单文件 2 MiB，已留在列表里，请裁一下再传"
                    continue
                }
                if (used + arr.size > budgetBytes) {
                    rest.add(item)
                    hint = "16 MiB 会话预算已装满，剩下的图留在列表里，再点一次接着传"
                    stopped = true
                    continue
                }
                val full = sha256(arr)
                val short = full.take(8)
                val name = String.format(Locale.US, "img_%02d_%s.jpg", parts.size + 1, short)
                parts.add(ImagePart(parts.size + 1, name, arr, short, full, caption))
                used += arr.size
            }
            if (rest.isNotEmpty() && hint.isEmpty())
                hint = "还有 " + rest.size + " 张图留在列表里，点一次上传接着传"
            Prep.Ok(parts, used, rest, hint)
        }
}
