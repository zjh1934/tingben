package com.tingben.app.core

import android.content.Context
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

/**
 * R419 · 首页片段与悬浮朗读球共用的合成执行体。
 *
 * R424 · 补 Step 5 欠账：块级断点 / 单块重试 / 死信记录。
 * 只在「用户点球」这一次手势里按文本哈希复用未完成的任务档案，
 * 只补缺失块，不重做已成功的块；**绝不启动自动续跑、不排队重放**。
 * 首页 InputReadUi.synth 走自己的单块链路，不调本执行体；
 * 默认 ResumePolicy.OFF 把新逻辑整段关掉，行为与 R419 逐分支等价。
 *
 * 切分沿用 TextSplitter.split() 的句末标点 / 软切 / 硬切口径，**一个数字都不改**。
 * 逐块直出 wav，不转码、不生成 m4a、不拼 merged 作为播放前置。
 *
 * 仲裁：每块每次尝试都独立 awaitAndAcquire(OWNER_CLIP) / release，
 * 与首页片段 / 试听同源；远端整批优先时排队等待，不抢锁、不判失败、
 * 不删任何请求（R405 语义不动）。退避只在**释放锁之后**，让路方能插队。
 */
object ClipTaskRunner {

    /** OFF＝R419 老行为；RESUME＝断点 / 重试 / 死信，只给悬浮球用。 */
    enum class ResumePolicy { OFF, RESUME }

    /** 切块口径版本：一改，旧档案自动失效，防止拿旧分块去套新文本。 */
    private const val SPLIT_VERSION = "r419-v1"
    private const val MIN_WAV_BYTES = 44L
    private const val MAX_ATTEMPTS = 3

    data class Parts(
        val files: List<File>,
        val failed: Int,
        val dead: List<Int> = emptyList(),
        val taskKey: String = "",
    )

    // ── 任务档案（只记非正文事实） ───────────────────────────────────
    private fun metaFile(dir: File, key: String) = File(dir, key + ".parts.json")

    private fun readMeta(f: File): JSONObject? = try {
        when (val r = AtomicJson.read(f)) {
            is AtomicJson.Read.Ok -> JSONObject(r.text)
            else -> null
        }
    } catch (_: Throwable) { null }

    private fun writeMeta(f: File, o: JSONObject) {
        try { AtomicJson.write(f, o.toString()) } catch (_: Throwable) { }
    }

    /** 正文 SHA-256 前 8 位：只用于辨认「是不是同一段文本」，绝不落正文。 */
    private fun textHash(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
            .take(4).joinToString("") { String.format(Locale.US, "%02x", it) }

    /**
     * R424 · 点球时挑任务键：扫 clips/ 下未完成且文本哈希一致的档案复用，
     * 没有就新建时间有序 + 随机后缀的键。只在这里查，绝不在启动时自动续跑。
     */
    fun pickTaskKey(c: Context, text: String): String {
        val dir = ClipLibrary.dir(c)
        val hash = textHash(text)
        val files = try {
            dir.listFiles()?.filter { it.name.endsWith(".parts.json") }
        } catch (_: Throwable) { null }
        if (files != null) {
            for (f in files) {
                val o = readMeta(f) ?: continue
                val st = o.optString("status", "")
                if (o.optString("textHash") == hash &&
                    o.optString("splitVersion") == SPLIT_VERSION &&
                    st != "DONE" && st != "CANCELLED") {
                    return o.optString("taskKey", f.name.removeSuffix(".parts.json"))
                }
            }
        }
        val ts = SimpleDateFormat("yyMMddHHmmss", Locale.US).format(Date())
        return ts + UUID.randomUUID().toString().replace("-", "").take(4)
    }

    /** 异常只映射成短码；异常原文、正文一律不进档案、不进日志。 */
    private fun shortCode(t: Throwable?): String = when {
        t == null -> "write"
        t is IllegalArgumentException -> "arg"
        t is IOException -> "io"
        t.message?.contains("太长") == true -> "toolong"
        t.message?.contains("先放点文字") == true -> "blank"
        t.message?.contains("本地引擎没装载") == true -> "noengine"
        t.message?.contains("正在做整本书") == true -> "busy"
        t.message?.contains("已取消") == true -> "cancel"
        else -> "synth"
    }

    /** 参数类 / 引擎硬错重试一百次也是同一个错，直接死信，不白占锁。 */
    private fun nonRetryable(t: Throwable?): Boolean {
        if (t == null) return false
        if (t is IllegalArgumentException) return true
        val m = t.message.orEmpty()
        return m.contains("太长") || m.contains("先放点文字") ||
            m.contains("本地引擎没装载") || m.contains("正在做整本书") ||
            m.contains("已取消")
    }

    private fun blockState(doc: JSONObject, i: Int): String {
        val a = doc.optJSONArray("blocks") ?: return "PENDING"
        if (i >= a.length()) return "PENDING"
        return a.optJSONObject(i)?.optString("state", "PENDING") ?: "PENDING"
    }

    private fun setBlock(doc: JSONObject, i: Int, state: String, bytes: Long) {
        val a = doc.optJSONArray("blocks") ?: JSONArray()
        while (a.length() <= i) {
            a.put(JSONObject().put("state", "PENDING").put("bytes", 0))
        }
        a.put(i, JSONObject().put("state", state).put("bytes", bytes))
        doc.put("blocks", a)
    }

    private fun addDead(doc: JSONObject, i: Int, code: String, attempt: Int) {
        val a = doc.optJSONArray("dead") ?: JSONArray()
        a.put(JSONObject().put("idx", i).put("errCode", code).put("attempt", attempt))
        doc.put("dead", a)
    }

    /**
     * OFF：与 R419 逐分支等价（不读写档案、不重试、失败仍 failed++ 删残文件）。
     * RESUME：幂等跳过已 DONE 块、单块最多 3 次尝试、死信落盘、按序返回成功块。
     */
    suspend fun run(
        c: Context,
        text: String,
        id: String,
        cancelled: () -> Boolean = { false },
        onProgress: suspend (Int, Int) -> Unit = { _, _ -> },
        policy: ResumePolicy = ResumePolicy.OFF,
    ): Result<Parts> = withContext(Dispatchers.IO) {
        val chunks = TextSplitter.split(text).first.filter { it.isNotBlank() }
        if (chunks.isEmpty())
            return@withContext Result.failure(IllegalStateException("没有可合成的文字"))
        val dir = ClipLibrary.dir(c)
        val out = mutableListOf<File>()
        var failed = 0

        // ── OFF：首页语义一字不动 ────────────────────────────────────
        if (policy == ResumePolicy.OFF) {
            for ((i, chunk) in chunks.withIndex()) {
                if (cancelled()) return@withContext Result.failure(IllegalStateException("已取消"))
                if (!SynthArbiter.awaitAndAcquire(SynthArbiter.OWNER_CLIP)) {
                    failed++
                    onProgress(i + 1, chunks.size)
                    continue
                }
                val f = File(dir, java.lang.String.format(Locale.US, "%s_part%03d.wav", id, i))
                try {
                    val r = runCatching {
                        ClipSynth.synthesize(c, chunk, "clip_ball.wav", "悬浮朗读球", outFile = f)
                    }
                    if (r.isSuccess && f.isFile && f.length() > MIN_WAV_BYTES) out += f
                    else {
                        failed++
                        try { f.delete() } catch (_: Throwable) { }
                    }
                } finally {
                    SynthArbiter.release(SynthArbiter.OWNER_CLIP)
                }
                onProgress(i + 1, chunks.size)
            }
            return@withContext if (out.isEmpty())
                Result.failure(IllegalStateException("一块也没合成出来"))
            else Result.success(Parts(out, failed))
        }

        // ── RESUME：断点 / 重试 / 死信 ───────────────────────────────
        val meta = metaFile(dir, id)
        val hash = textHash(text)
        val old = readMeta(meta)
        val reusable = old != null &&
            old.optString("textHash") == hash &&
            old.optString("splitVersion") == SPLIT_VERSION &&
            old.optInt("total", -1) == chunks.size &&
            old.optString("status") != "DONE"
        val doc = if (reusable) old!! else JSONObject().apply {
            put("taskKey", id); put("textHash", hash)
            put("splitVersion", SPLIT_VERSION); put("total", chunks.size)
            put("status", "RUNNING"); put("blocks", JSONArray()); put("dead", JSONArray())
        }
        // 复用不成立时清掉同键旧块，防止旧文本的残 wav 被当成本次成功块。
        if (!reusable) {
            for (i in chunks.indices) {
                val f = File(dir, java.lang.String.format(Locale.US, "%s_part%03d.wav", id, i))
                try { if (f.isFile) f.delete() } catch (_: Throwable) { }
            }
        }
        doc.put("status", "RUNNING")
        writeMeta(meta, doc)

        for ((i, chunk) in chunks.withIndex()) {
            if (cancelled()) {
                doc.put("status", "INTERRUPTED")
                writeMeta(meta, doc)
                return@withContext Result.failure(IllegalStateException("已取消"))
            }
            val f = File(dir, java.lang.String.format(Locale.US, "%s_part%03d.wav", id, i))
            // 幂等三条件：档案 DONE + 文件真实在 + 文本哈希与分块版本已核对。
            if (blockState(doc, i) == "DONE" && f.isFile && f.length() > MIN_WAV_BYTES) {
                out += f
                onProgress(i + 1, chunks.size)
                continue
            }

            var done = false
            var yielded = false
            var last: Throwable? = null
            for (attempt in 1..MAX_ATTEMPTS) {
                if (cancelled()) {
                    doc.put("status", "INTERRUPTED")
                    writeMeta(meta, doc)
                    return@withContext Result.failure(IllegalStateException("已取消"))
                }
                if (!SynthArbiter.awaitAndAcquire(SynthArbiter.OWNER_CLIP)) {
                    // 让路 / 拿锁超时不是合成失败：留 PENDING，下次点球再补，不写死信。
                    yielded = true
                    break
                }
                val r = try {
                    runCatching {
                        ClipSynth.synthesize(c, chunk, "clip_ball.wav", "悬浮朗读球", outFile = f)
                    }
                } finally {
                    SynthArbiter.release(SynthArbiter.OWNER_CLIP)
                }
                val ok = r.isSuccess && f.isFile && f.length() > MIN_WAV_BYTES
                if (ok) {
                    // 复测字节在写 DONE 之前，杀在两步之间也不会留下假成功。
                    setBlock(doc, i, "DONE", f.length())
                    writeMeta(meta, doc)
                    out += f
                    done = true
                    break
                }
                last = r.exceptionOrNull()
                try { f.delete() } catch (_: Throwable) { }
                if (nonRetryable(last)) break
                if (attempt < MAX_ATTEMPTS) {
                    // 退避必须在锁已释放之后，让路方才能插队。
                    delay(300L * attempt)
                }
            }
            if (!done) {
                // 让路留 PENDING，其余记死信；死信块绝不当成功块入队。
                if (!yielded) {
                    val code = shortCode(last)
                    setBlock(doc, i, "DEAD", 0)
                    addDead(doc, i, code, MAX_ATTEMPTS)
                    failed++
                    EventLog.ui("CLIP_BALL_DEAD_BLOCK",
                        "key=${id.take(6)} idx=$i code=$code")
                }
                writeMeta(meta, doc)
            }
            onProgress(i + 1, chunks.size)
        }

        val allDone = out.size == chunks.size
        doc.put("status", if (allDone) "DONE" else "INTERRUPTED")
        writeMeta(meta, doc)
        if (out.isEmpty())
            return@withContext Result.failure(IllegalStateException("一块也没合成出来"))
        val dead = mutableListOf<Int>()
        val arr = doc.optJSONArray("dead") ?: JSONArray()
        for (i in 0 until arr.length()) dead += arr.optJSONObject(i)?.optInt("idx", -1) ?: -1
        Result.success(Parts(out, failed, dead.filter { it >= 0 }, id))
    }
}
