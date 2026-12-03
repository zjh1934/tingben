package com.tingben.app.core

import android.content.Context
import android.provider.Settings
import com.tingben.app.BuildConfig
import com.tingben.app.diag.EventLog
import com.tingben.app.relay.LogUploadClient
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * R419 · 「上传诊断日志」业务层：把已有 EventLog.exportBundle() 的包
 * 再过一遍脱敏复验，按 diagnostic-vault/RULES.md 的四层路径写进用户自己的私有仓。
 *
 * 三条硬规矩：
 *  1. 完全手动：只有用户点「上传」才发，绝无后台/崩溃自动上报；
 *  2. 脱敏复验不通过就中止，不提供静默绕过，日志原文一个字不进 EventLog；
 *  3. 任何失败都不丢日志，UI 给「导出文件」兜底。
 *
 * 零新依赖：平台自带 HTTP 栈在 relay 包内复用，业务层只用 org.json 与项目已有协程。
 */
// R421 · LogUploadClient 是 internal，其嵌套 Res / UiError 同为 internal；
// 本对象若声明为 public，Kotlin 会报「public 暴露 internal 参数/返回类型」。
// 只在同 module 内被 LogUploadUi 使用，收成 internal 即可，API 行为一字不动。
internal object LogUpload {

    private const val APP_ID = "tingben"          // 编译期写死，禁止由用户输入拼装路径
    private const val PACKAGE = "com.tingben.app"
    private const val SANITIZE_PASS = "r419-v1"
    private const val MAX_BYTES = 2 * 1024 * 1024   // RULES 第 9 章：单文件 ≤2 MiB
    const val REPO_HINT = "zjh1934/diagnostic-vault"

    internal sealed class State {
        object Idle : State()
        object Validating : State()
        object Uploading : State()
        data class Done(val name: String, val bytes: Int, val url: String) : State()
        data class Failed(val err: LogUploadClient.UiError) : State()
        object NeedReauth : State()
    }

    // ── 脱敏复验 ────────────────────────────────────────────────────────
    private val BLACK = listOf(
        Regex("ghp_[A-Za-z0-9]{20,}"),
        Regex("github_pat_[A-Za-z0-9_]{20,}"),
        Regex("(gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"),
        Regex("Authorization:\\s*Bearer\\s+\\S+", RegexOption.IGNORE_CASE),
        Regex("(?i)(token|sig|key)=[A-Za-z0-9%._-]{12,}"),
        Regex("1[3-9]\\d{9}"),
        Regex("[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}"),
        Regex("《[^》]{1,40}》"),
        Regex("/data/data/|/storage/emulated/0/")
    )

    private data class Sanitized(val text: String, val blackHits: Int, val dropped: Int)

    /**
     * 返回脱敏后文本、黑名单命中数、正文长行丢弃数。
     * 只有黑名单命中才中止上传；长行丢弃是「业务红线过滤」，不能把日志里
     * 一句正常的中文环境说明误判成敏感内容，否则这个功能几乎传不出去。
     * 全程不返回原文、不把原文写进日志。
     */
    private fun sanitize(text: String): Sanitized {
        var out = text
        var hits = 0
        for (r in BLACK) {
            val m = r.findAll(out).toList()
            if (m.isNotEmpty()) {
                hits += m.size
                out = r.replace(out, "[REDACTED]")
            }
        }
        var dropped = 0
        val lines = out.lineSequence().map { line ->
            val t = line.trim()
            if (t.length > 40 && t.none { it == '|' || it == ':' || it == '=' }) {
                dropped++
                "[DROP:content]"
            } else line
        }.toList()
        return Sanitized(lines.joinToString("\n"), hits, dropped)
    }

    // ── 会话路径 ────────────────────────────────────────────────────────
    private fun tz() = TimeZone.getTimeZone("Asia/Shanghai")

    private fun sessionId(c: Context): String {
        val now = SimpleDateFormat("yyyyMMddHHmm", Locale.US).apply { timeZone = tz() }
            .format(Date())
        val sp = c.getSharedPreferences("tingben_logupload_seq", Context.MODE_PRIVATE)
        val key = "seq_" + now
        val n = (sp.getInt(key, 0) + 1).coerceIn(1, 99)
        sp.edit().putInt(key, n).apply()
        return now + String.format(Locale.US, "%02d", n)
    }

    private fun dayStamp(): String =
        SimpleDateFormat("yyyy-MM-dd", Locale.US).apply { timeZone = tz() }.format(Date())

    /** 设备哈希 8 位：不可逆、跨 App 不同、同机稳定；只用于区分设备。 */
    private fun deviceHash(c: Context): String = try {
        val aid = Settings.Secure.getString(c.contentResolver, Settings.Secure.ANDROID_ID) ?: ""
        val raw = aid + "|" + PACKAGE + "|tingben-diag-v1"
        MessageDigest.getInstance("SHA-256").digest(raw.toByteArray(Charsets.UTF_8))
            .take(4).joinToString("") { String.format(Locale.US, "%02x", it) }
    } catch (_: Throwable) { "00000000" }

    private fun version(): String = BuildConfig.VERSION_NAME

    private fun dirPrefix(session: String): String =
        APP_ID + "/v" + version() + "/" + dayStamp() + "/" + session + "/"

    // ── 导出兜底（任何失败都能拿到文件自己发） ─────────────────────────
    fun exportFile(c: Context): File {
        val d = File(c.filesDir, "logupload").apply { mkdirs() }
        val f = File(d, "tingben-diag-" + sessionId(c) + ".txt")
        val clean = sanitize(EventLog.exportBundle(c)).text
        try { f.writeText(clean, Charsets.UTF_8) } catch (_: Throwable) { }
        EventLog.ui("LOG_UPLOAD_EXPORT", "bytes=${f.length()}")
        return f
    }

    // ── 首次配置校验：全绿才落盘 ────────────────────────────────────────
    internal suspend fun validate(o: String, r: String, t: String): LogUploadClient.Res =
        withContext(Dispatchers.IO) {
            val cli = LogUploadClient(o, r, "main", t)
            val p = cli.probe()
            if (p !is LogUploadClient.Res.Ok) return@withContext p
            when (val ex = cli.repoExists()) {
                false -> LogUploadClient.Res.Http(404, "repo_not_visible", null, null, false)
                null -> LogUploadClient.Res.Http(404, "repo_unknown", null, null, false)
                true -> LogUploadClient.Res.Ok(200, "", "")
            }
        }

    /** 校验前缀：拦掉把 OAuth / App 令牌粘进来的低级错误，不发请求。 */
    fun tokenLooksOk(t: String): Boolean {
        val s = t.trim()
        return s.startsWith("ghp_") || s.startsWith("github_pat_")
    }

    // ── 主流程 ──────────────────────────────────────────────────────────
    suspend fun upload(c: Context, emit: (State) -> Unit) = withContext(Dispatchers.IO) {
        if (!LogUploadPrefs.configured(c)) {
            emit(State.Failed(LogUploadClient.UiError(
                "还没填仓库地址和令牌", LogUploadClient.Action.EDIT_CONFIG, false)))
            return@withContext
        }
        val o = LogUploadPrefs.owner(c)
        val r = LogUploadPrefs.repo(c)
        val t = LogUploadPrefs.token(c)
        if (t.isBlank()) { emit(State.NeedReauth); return@withContext }

        emit(State.Uploading)
        val raw = EventLog.exportBundle(c)
        val cleaned = sanitize(raw)
        val clean = cleaned.text
        val blackHits = cleaned.blackHits
        if (blackHits > 0) {
            EventLog.ui("LOG_UPLOAD_BLOCKED", "hits=$blackHits")
            emit(State.Failed(LogUploadClient.UiError(
                "日志仍疑似含敏感信息，已取消上传（可导出后自行检查）",
                LogUploadClient.Action.EXPORT, false)))
            return@withContext
        }
        var body = clean.toByteArray(Charsets.UTF_8)
        var truncated = false
        if (body.size > MAX_BYTES) {
            val head = body.copyOfRange(0, MAX_BYTES / 5)
            val tail = body.copyOfRange(body.size - MAX_BYTES * 3 / 5, body.size)
            body = head + "\n[TRUNCATED]\n".toByteArray(Charsets.UTF_8) + tail
            truncated = true
        }

        val session = sessionId(c)
        val dir = dirPrefix(session)
        val dh = deviceHash(c)
        val mainName = session + "_" + APP_ID + "_v" + version() + "_" + dh + "_main.log"
        val cli = LogUploadClient(o, r, "main", t)

        val mainRes = cli.putFile(dir + mainName, body,
            "R419 诊断日志 " + session + " · " + APP_ID + " v" + version())
        val err = when (mainRes) {
            is LogUploadClient.Res.Ok -> null
            is LogUploadClient.Res.Http -> {
                val exists = if (mainRes.code == 404) cli.repoExists() else null
                LogUploadClient.classify(mainRes, exists)
            }
            is LogUploadClient.Res.Net -> LogUploadClient.classify(mainRes)
        }
        if (err != null) {
            EventLog.ui("LOG_UPLOAD_FAIL", "code=" + when (mainRes) {
                is LogUploadClient.Res.Http -> mainRes.code.toString()
                is LogUploadClient.Res.Net -> "net"
                else -> "?"
            } + " sanitize=ok truncated=$truncated")
            if (err.action == LogUploadClient.Action.REAUTH) {
                LogUploadPrefs.markAuthBad(c)
                emit(State.NeedReauth)
            } else emit(State.Failed(err))
            return@withContext
        }

        // _session.json 最后传，以它成功作为整次上传的判定（RULES 第 6 章）
        val sess = JSONObject().apply {
            put("schema_version", 1)
            put("app_id", APP_ID); put("package", PACKAGE)
            put("version_name", version()); put("version_code", BuildConfig.VERSION_CODE)
            put("session_id", session); put("device_hash", dh)
            put("uploaded_at", SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US)
                .apply { timeZone = tz() }.format(Date()))
            put("os", "Android " + android.os.Build.VERSION.RELEASE)
            put("device_model", android.os.Build.BRAND + " " + android.os.Build.MODEL)
            put("locale", Locale.getDefault().toString())
            put("files", JSONArray().put(JSONObject()
                .put("name", mainName).put("bytes", body.size)))
            put("totals_bytes", body.size)
            put("trigger", "user_manual")
            put("sanitize_pass", SANITIZE_PASS)
            put("truncated", truncated)
            put("note", "")
        }
        val sessRes = cli.putFile(dir + "_session.json",
            sess.toString(2).toByteArray(Charsets.UTF_8),
            "R419 会话单 " + session)
        if (sessRes !is LogUploadClient.Res.Ok) {
            EventLog.ui("LOG_UPLOAD_FAIL", "stage=session")
            emit(State.Failed(LogUploadClient.UiError(
                "日志已传上去但会话单没写完，可重试一次或导出文件",
                LogUploadClient.Action.RETRY_LATER, true)))
            return@withContext
        }

        // manifest 只在成功后覆盖写；失败不写（RULES 第 7 章）
        val man = JSONObject().apply {
            put("app_id", APP_ID)
            put("last_session_id", session)
            put("uploaded_at", sess.getString("uploaded_at"))
            put("version_name", version())
            put("repo_path", dir)
            put("files", JSONArray().put(JSONObject()
                .put("name", mainName).put("bytes", body.size)))
            put("totals_bytes", body.size)
            put("result", "ok"); put("fail_reason", "")
        }
        cli.putFile(APP_ID + "/manifest.json", man.toString(2).toByteArray(Charsets.UTF_8),
            "R419 更新最近上传清单 " + session)

        LogUploadPrefs.markOk(c)
        EventLog.ui("LOG_UPLOAD_OK",
            "session=$session bytes=${body.size} truncated=$truncated dropped=${cleaned.dropped}")
        emit(State.Done(mainName, body.size, ""))
    }

    /** 给 UI 的会话目录说明，不含任何正文。 */
    fun pathHint(c: Context): String = dirPrefix("YYYYMMDDHHMMnn")
}
