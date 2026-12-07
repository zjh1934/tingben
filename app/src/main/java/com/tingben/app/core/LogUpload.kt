package com.tingben.app.core

import android.content.Context
import android.net.Uri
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
import java.util.UUID

/**
 * R419 · 「上传诊断日志」业务层：把已有 EventLog.exportBundle() 的包
 * 再过一遍脱敏复验，按 diagnostic-vault/RULES.md 的四层路径写进用户自己的私有仓。
 *
 * R423 · 按 diagnostic-vault 远端权威 v1.2 对齐：手动上传可带附图 + 逐图注释；
 * 不设固定张数，按单次会话 16 MiB 装，装不下的图留在 App 列表里再点一次；
 * 根目录固定 main.log / device.json / _session.json，schema_version = 3。
 *
 * 三条硬规矩：
 *  1. 完全手动：只有用户点「上传」才发，绝无后台/崩溃自动上报；
 *     非用户点击调用栈一律在 uploadSession 第一行被 LOG_UPLOAD_GATE 挡回；
 *  2. 脱敏复验不通过就中止，不提供静默绕过，日志原文一个字不进 EventLog；
 *     用户注释走同源凭证黑名单但不过「长中文行丢弃」，不误杀主动写的短句；
 *  3. 任何失败都不丢日志，UI 给「导出文件」兜底；图片先本地全部压好再发
 *     第一个 PUT，任一张 PUT 失败即整次中止，重试必须是一次新的用户点击。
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
        data class Done(
            val name: String,
            val bytes: Int,
            val url: String,
            val kept: List<Pair<Uri, String>> = emptyList(),
            val hint: String = "",
            // R426 · 回执展示用真值：会话目录与本次真正传上去的附图张数，
            // 都在业务层现成算好，UI 不拼、不猜、不编仓库路径。
            val dir: String = "",
            val imageCount: Int = 0,
        ) : State()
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
        // R447 · 1.1.82 真机日志实证：旧写法 Regex("1[3-9]\\d{9}") 把 APP_EXIT
        // 行 13 位毫秒时间戳 ts=1796492200316 的前 11 位当成手机号，19 处误报
        // 让 LOG_UPLOAD_BLOCKED hits=19 直接取消上传，用户只能手动导出。
        // 加数字边界：真手机号（前后都不是数字）照旧拦，后面还跟着数字的时间戳
        // 一律不命中。sanitize 仍对真命中替换为 [REDACTED]，hits>0 仍不上传。
        Regex("(?<!\\d)1[3-9]\\d{9}(?!\\d)"),
        Regex("[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}"),
        Regex("《[^》]{1,40}》"),
        Regex("/data/data/|/storage/emulated/0/")
    )

    private data class Sanitized(val text: String, val blackHits: Int, val dropped: Int)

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

    private fun deviceHash(c: Context): String = try {
        val aid = Settings.Secure.getString(c.contentResolver, Settings.Secure.ANDROID_ID) ?: ""
        val raw = aid + "|" + PACKAGE + "|tingben-diag-v1"
        MessageDigest.getInstance("SHA-256").digest(raw.toByteArray(Charsets.UTF_8))
            .take(4).joinToString("") { String.format(Locale.US, "%02x", it) }
    } catch (_: Throwable) { "00000000" }

    private fun sha12(b: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(b).take(12)
            .joinToString("") { String.format(Locale.US, "%02x", it) }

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

    fun tokenLooksOk(t: String): Boolean {
        val s = t.trim()
        return s.startsWith("ghp_") || s.startsWith("github_pat_")
    }

    private fun errOf(r: LogUploadClient.Res, cli: LogUploadClient): LogUploadClient.UiError? =
        when (r) {
            is LogUploadClient.Res.Ok -> null
            is LogUploadClient.Res.Http -> LogUploadClient.classify(
                r, if (r.code == 404) cli.repoExists() else null)
            is LogUploadClient.Res.Net -> LogUploadClient.classify(r)
        }

    /** 纯文本手动入口：保留旧调用形态，内部仍走同一条用户点击闸门。 */
    suspend fun upload(c: Context, emit: (State) -> Unit) =
        uploadSession(c, emit, emptyList(), false, true)

    /**
     * 一次用户点击 = 一个 action_id = 一次上传事务。
     * fromUserClick 非 true 直接挡回，杜绝异步链路漂成后台自动回传。
     */
    suspend fun uploadSession(
        c: Context,
        emit: (State) -> Unit,
        items: List<Pair<Uri, String>>,
        consent: Boolean,
        fromUserClick: Boolean,
    ) = withContext(Dispatchers.IO) {
        if (!fromUserClick) {
            EventLog.ui("LOG_UPLOAD_GATE", "blocked=non_user_click")
            return@withContext
        }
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
        val actionId = UUID.randomUUID().toString().replace("-", "").take(16)
        val mainName = "main.log"
        val deviceName = "device.json"
        val deviceObj = JSONObject().apply {
            put("app_id", APP_ID); put("package", PACKAGE)
            put("version_name", version()); put("version_code", BuildConfig.VERSION_CODE)
            put("device_hash", dh)
            put("os", "Android " + android.os.Build.VERSION.RELEASE)
            put("device_model", android.os.Build.BRAND + " " + android.os.Build.MODEL)
            put("locale", Locale.getDefault().toString())
        }
        val deviceBytes = deviceObj.toString(2).toByteArray(Charsets.UTF_8)

        // 16 MiB 会话预算：先扣掉根目录文本、device.json 与会话单余量，再让附图按序装。
        val budget = LogUploadImages.SESSION_LIMIT_BYTES -
            body.size - deviceBytes.size - LogUploadImages.SESSION_RESERVE_BYTES
        val prep = when (val p = LogUploadImages.prepare(c, items, budget)) {
            is LogUploadImages.Prep.Ok -> p
            is LogUploadImages.Prep.Fail -> {
                EventLog.ui("LOG_UPLOAD_ATTACH_FAIL", "stage=prepare")
                emit(State.Failed(LogUploadClient.UiError(
                    p.hint, LogUploadClient.Action.RETRY_LATER, true)))
                return@withContext
            }
        }
        if (items.isNotEmpty() && prep.parts.isEmpty()) {
            EventLog.ui("LOG_UPLOAD_ATTACH_FAIL", "stage=no_part")
            emit(State.Failed(LogUploadClient.UiError(
                prep.hint.ifEmpty { "这次会话装不下任何图，已留在列表里，请精简或裁图后再点上传" },
                LogUploadClient.Action.RETRY_LATER, true)))
            return@withContext
        }
        val imgParts = prep.parts
        val imgTotal = prep.totalBytes
        val cli = LogUploadClient(o, r, "main", t)

        val mainRes = cli.putFile(dir + mainName, body,
            "R423 诊断日志 " + session + " · " + APP_ID + " v" + version())
        val mainErr = errOf(mainRes, cli)
        if (mainErr != null) {
            EventLog.ui("LOG_UPLOAD_FAIL", "stage=main sanitize=ok truncated=$truncated")
            if (mainErr.action == LogUploadClient.Action.REAUTH) {
                LogUploadPrefs.markAuthBad(c); emit(State.NeedReauth)
            } else emit(State.Failed(mainErr))
            return@withContext
        }

        val deviceRes = cli.putFile(dir + deviceName, deviceBytes,
            "R423 设备环境 " + session)
        val deviceErr = errOf(deviceRes, cli)
        if (deviceErr != null) {
            EventLog.ui("LOG_UPLOAD_FAIL", "stage=device")
            if (deviceErr.action == LogUploadClient.Action.REAUTH) {
                LogUploadPrefs.markAuthBad(c); emit(State.NeedReauth)
            } else emit(State.Failed(deviceErr))
            return@withContext
        }

        // 图片逐张 PUT；任一张失败整次中止，_session.json 不写、不做队列重放。
        for (p in imgParts) {
            val ir = cli.putFile(dir + "attachments/" + p.fileName, p.bytes,
                "R423 附件 " + session + " · " + p.fileName)
            val ie = errOf(ir, cli)
            if (ie != null) {
                EventLog.ui("LOG_UPLOAD_FAIL", "stage=attachment idx=${p.index}")
                if (ie.action == LogUploadClient.Action.REAUTH) {
                    LogUploadPrefs.markAuthBad(c); emit(State.NeedReauth)
                } else emit(State.Failed(ie))
                return@withContext
            }
        }

        // _session.json 最后传，以它成功作为整次上传的判定（RULES 第 6 章）
        val fileArr = JSONArray()
        fileArr.put(JSONObject().put("name", mainName)
            .put("bytes", body.size).put("sha256", sha12(body)))
        fileArr.put(JSONObject().put("name", deviceName)
            .put("bytes", deviceBytes.size).put("sha256", sha12(deviceBytes)))
        val attachArr = JSONArray()
        for (p in imgParts) {
            attachArr.put(JSONObject()
                .put("file", p.fileName)
                .put("bytes", p.bytes.size)
                .put("sha8", p.sha8)
                .put("caption", p.caption)
                .put("ocr_skipped", true))
            fileArr.put(JSONObject()
                .put("name", "attachments/" + p.fileName)
                .put("bytes", p.bytes.size)
                .put("sha256", p.sha256.take(12)))
        }
        val totals = body.size + deviceBytes.size + imgTotal +
            LogUploadImages.SESSION_RESERVE_BYTES
        val uploadedAt = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US)
            .apply { timeZone = tz() }.format(Date())
        val sess = JSONObject().apply {
            put("schema_version", 3)
            put("app_id", APP_ID); put("package", PACKAGE)
            put("version_name", version()); put("version_code", BuildConfig.VERSION_CODE)
            put("session_id", session); put("device_hash", dh)
            put("action_id", actionId)
            put("uploaded_at", uploadedAt)
            put("os", "Android " + android.os.Build.VERSION.RELEASE)
            put("device_model", android.os.Build.BRAND + " " + android.os.Build.MODEL)
            put("locale", Locale.getDefault().toString())
            put("files", fileArr)
            put("attachments", attachArr)
            put("image_count", imgParts.size)
            put("images_bytes", imgTotal)
            put("attachments_total_bytes", imgTotal)
            put("totals_bytes", totals)
            put("attachment_consent", consent && items.isNotEmpty())
            put("ocr_skipped", items.isNotEmpty())
            put("trigger", "user_manual")
            put("sanitize_pass", SANITIZE_PASS)
            put("truncated", truncated)
            put("note", "")
        }
        val sessRes = cli.putFile(dir + "_session.json",
            sess.toString(2).toByteArray(Charsets.UTF_8),
            "R423 会话单 " + session)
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
            put("uploaded_at", uploadedAt)
            put("version_name", version())
            put("repo_path", dir)
            put("files", fileArr)
            put("image_count", imgParts.size)
            put("images_bytes", imgTotal)
            put("totals_bytes", totals)
            put("result", "ok"); put("fail_reason", "")
        }
        cli.putFile(APP_ID + "/manifest.json", man.toString(2).toByteArray(Charsets.UTF_8),
            "R423 更新最近上传清单 " + session)

        LogUploadPrefs.markOk(c)
        EventLog.ui("LOG_UPLOAD_OK",
            "session=$session bytes=${body.size} imgs=${imgParts.size} " +
                "imgbytes=$imgTotal kept=${prep.remaining.size} " +
                "truncated=$truncated dropped=${cleaned.dropped}")
        emit(State.Done(mainName, totals, "", prep.remaining, prep.hint,
            dir, imgParts.size))
    }

    /** 给 UI 的会话目录说明，不含任何正文。 */
    fun pathHint(c: Context): String = dirPrefix("YYYYMMDDHHMMnn")
}
