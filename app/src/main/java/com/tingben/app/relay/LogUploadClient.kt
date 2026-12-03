package com.tingben.app.relay

import android.util.Base64
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * R419 · 手动上传诊断日志的 HTTP 层，放在 relay 包内复用「只连 api.github.com」白名单。
 *
 * 零第三方依赖：平台 HttpURLConnection + org.json，与 RelayClient 同一套写法。
 * 只做三件事：探针（GET /rate_limit）、验仓（GET /repos）、写文件（GET sha → PUT）。
 * 令牌由 LogUploadPrefs 解密后传入，不硬编码、不落日志、不回显。
 *
 * Contents API 语义（研究员 E / R404 真机实证）：
 *   · 新建 201 不带 sha；覆盖 200 必须带当前 sha，裸 PUT 稳定 422
 *   · 409 = sha 过时，重新 GET 一次再 PUT，**只重试一次**
 *   · 422 = 请求本身不可接受，原样重发无意义，不重试
 *   · 私有仓无权访问时 404，需复验 GET /repos 才能分清「地址错」还是「令牌没授权」
 */
internal class LogUploadClient(
    private val owner: String,
    private val repo: String,
    private val branch: String = "main",
    private val token: String
) {
    sealed class Res {
        data class Ok(val code: Int, val sha: String, val htmlUrl: String) : Res()
        data class Http(val code: Int, val message: String,
                        val rateRemaining: Int?, val retryAfter: Int?,
                        val saw401: Boolean) : Res()
        data class Net(val kind: String) : Res()
    }

    /** UI 只消费这个枚举，不碰状态码、不拼服务端原文。 */
    data class UiError(val hint: String, val action: Action, val retryable: Boolean)
    enum class Action { NONE, REAUTH, EDIT_CONFIG, OPEN_TOKEN_SETTINGS, RETRY_LATER, EXPORT }

    companion object {
        private const val HOST = "api.github.com"

        fun classify(r: Res, repoExists: Boolean? = null): UiError? = when (r) {
            is Res.Ok -> null
            is Res.Net -> when (r.kind) {
                "dns" -> UiError("无法连接 GitHub，若在国内网络请切换网络后再试",
                    Action.RETRY_LATER, true)
                "timeout" -> UiError("连接 GitHub 超时，可能是网络不稳定",
                    Action.RETRY_LATER, true)
                else -> UiError("当前无网络，日志已存好，联网后可点重试",
                    Action.RETRY_LATER, true)
            }
            is Res.Http -> httpError(r, repoExists)
        }

        private fun httpError(r: Res.Http, repoExists: Boolean?): UiError = when {
            r.code == 401 && r.saw401 ->
                UiError("令牌已过期或被撤销，请重新填入新令牌", Action.REAUTH, false)
            r.code == 401 ->
                UiError("令牌无效或复制不完整，请重新粘贴个人访问令牌（注意别带空格）",
                    Action.REAUTH, false)
            (r.code == 403 || r.code == 429) &&
                (r.rateRemaining == 0 || r.retryAfter != null) ->
                UiError("请求太频繁，GitHub 稍后才可继续", Action.RETRY_LATER, true)
            r.code == 403 && r.message.contains("secondary rate limit", true) ->
                UiError("操作过快被临时限流，已自动暂停 1 分钟", Action.RETRY_LATER, true)
            r.code == 403 && r.saw401 ->
                UiError("连续验证失败，GitHub 暂时锁定约几分钟，请稍候再试",
                    Action.RETRY_LATER, true)
            r.code == 403 ->
                UiError("令牌没有该仓库的写入权限，请在 GitHub 给令牌勾选 Contents 读写",
                    Action.OPEN_TOKEN_SETTINGS, false)
            r.code == 404 && repoExists == false ->
                UiError("找不到这个仓库：检查「用户名/仓库名」，或令牌未授权该仓库",
                    Action.EDIT_CONFIG, false)
            r.code == 404 ->
                UiError("仓库里的目录或分支不存在，将按默认分支重试",
                    Action.RETRY_LATER, true)
            r.code == 409 ->
                UiError("文件已被更新，正在核对后重试", Action.RETRY_LATER, true)
            r.code == 422 ->
                UiError("请求被仓库拒绝（文件过大或分支受保护），可导出文件自行上传",
                    Action.EXPORT, false)
            r.code >= 500 ->
                UiError("GitHub 服务异常，日志已保留，稍后可重试",
                    Action.RETRY_LATER, true)
            else -> UiError("上传没成功，可导出文件自行上传", Action.EXPORT, false)
        }
    }

    @Volatile var saw401 = false
        private set

    private fun url(path: String): URL {
        val u = URL(RelayContract.API_BASE + owner + "/" + repo + path)
        if (u.host != HOST) throw IllegalArgumentException("只允许连 api.github.com")
        return u
    }

    private fun open(path: String, method: String, body: ByteArray? = null): HttpURLConnection {
        val c = url(path).openConnection() as HttpURLConnection
        c.requestMethod = method
        c.connectTimeout = 10_000
        c.readTimeout = 30_000
        c.setRequestProperty("Authorization", "Bearer " + token)
        c.setRequestProperty("Accept", "application/vnd.github+json")
        c.setRequestProperty("X-GitHub-Api-Version", "2022-11-28")
        c.setRequestProperty("User-Agent", "tingben-logupload-app")
        if (body != null) {
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(body) }
        }
        return c
    }

    /** 只读响应体，不在这里断连：响应头要留给调用方读限流字段。 */
    private fun raw(c: HttpURLConnection): Pair<Int, JSONObject> {
        val code = c.responseCode
        val s = if (code in 200..299) c.inputStream else c.errorStream
        val b = try { s?.readBytes() } catch (_: Throwable) { null }
        return code to (try { JSONObject(String(b ?: ByteArray(0), Charsets.UTF_8)) }
                       catch (_: Throwable) { JSONObject() })
    }

    private fun headers(c: HttpURLConnection): Pair<Int?, Int?> {
        val rem = try { c.getHeaderField("x-ratelimit-remaining")?.toIntOrNull() }
                  catch (_: Throwable) { null }
        val after = try { c.getHeaderField("retry-after")?.toIntOrNull() }
                    catch (_: Throwable) { null }
        return rem to after
    }

    private fun request(path: String, method: String, body: ByteArray? = null): Res {
        var conn: HttpURLConnection? = null
        return try {
            val c = open(path, method, body)
            conn = c
            val (code, o) = raw(c)
            val (rem, after) = headers(c)
            if (code == 401) saw401 = true
            if (code in 200..299) {
                Res.Ok(code, o.optString("sha", ""),
                    o.optJSONObject("content")?.optString("html_url", "").orEmpty())
            } else {
                Res.Http(code, o.optString("message", ""), rem, after, saw401)
            }
        } catch (e: java.net.UnknownHostException) {
            Res.Net("dns")
        } catch (e: java.net.SocketTimeoutException) {
            Res.Net("timeout")
        } catch (e: Throwable) {
            Res.Net("io")
        } finally {
            try { conn?.disconnect() } catch (_: Throwable) { }
        }
    }

    /** 零副作用探针：limit=5000 才说明令牌真被带上（研究员 E）。 */
    fun probe(): Res {
        var conn: HttpURLConnection? = null
        return try {
            val c = URL("https://" + HOST + "/rate_limit").openConnection() as HttpURLConnection
            conn = c
            c.requestMethod = "GET"; c.connectTimeout = 10_000; c.readTimeout = 20_000
            c.setRequestProperty("Authorization", "Bearer " + token)
            c.setRequestProperty("Accept", "application/vnd.github+json")
            c.setRequestProperty("X-GitHub-Api-Version", "2022-11-28")
            c.setRequestProperty("User-Agent", "tingben-logupload-app")
            val (code, o) = raw(c)
            if (code in 200..299) {
                val limit = o.optJSONObject("resources")?.optJSONObject("core")
                    ?.optInt("limit", 60) ?: 60
                if (limit >= 1000) Res.Ok(code, "", "")
                else Res.Http(code, "token_not_carried", null, null, false)
            } else {
                if (code == 401) saw401 = true
                Res.Http(code, o.optString("message", ""), null, null, saw401)
            }
        } catch (e: java.net.UnknownHostException) { Res.Net("dns")
        } catch (e: java.net.SocketTimeoutException) { Res.Net("timeout")
        } catch (_: Throwable) { Res.Net("io") }
        finally { try { conn?.disconnect() } catch (_: Throwable) { } }
    }

    /** 404 二义性复验：true=仓库真存在，false=地址错或令牌看不见该仓库。 */
    fun repoExists(): Boolean? = when (val r = request("", "GET")) {
        is Res.Ok -> true
        is Res.Http -> if (r.code == 404) false else null
        is Res.Net -> null
    }

    /** GET sha → PUT；409 重取一次再 PUT；422 不重试。 */
    fun putFile(path: String, bytes: ByteArray, message: String): Res {
        val encoded = Base64.encodeToString(bytes, Base64.NO_WRAP)
        fun body(sha: String?): ByteArray = JSONObject().apply {
            put("message", message)
            put("content", encoded)
            put("branch", branch)
            if (sha != null) put("sha", sha)
        }.toString().toByteArray(Charsets.UTF_8)

        fun head(): String? = when (val r = request("/contents/" + path + "?ref=" + branch, "GET")) {
            is Res.Ok -> r.sha.takeIf { it.isNotEmpty() }
            is Res.Http -> if (r.code == 404) null else throw Err(r.code)
            is Res.Net -> throw Err(-1)
        }

        return try {
            val sha = head()
            val first = request("/contents/" + path, "PUT", body(sha))
            if (first is Res.Http && first.code == 409) {
                val sha2 = head()
                request("/contents/" + path, "PUT", body(sha2))
            } else first
        } catch (e: Err) {
            request("/contents/" + path, "PUT", body(null))
        }
    }

    private class Err(val code: Int) : RuntimeException()
}
