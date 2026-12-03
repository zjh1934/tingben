package com.tingben.app.core

import com.tingben.app.diag.EventLog
import java.util.concurrent.atomic.AtomicLong

/**
 * R418-b · Step 2 · 剪贴板取词结果的一次性回传桥。
 *
 * 只管「一次点击 -> 一份文本」，不合成、不播、不落盘正文、不碰任何业务链路。
 * 三件防重放的事：
 *  1. 每次点击发一个单调递增 token，deliver 只认当前 token，迟到的 L1/L2
 *     结果一律丢弃（用户点通知兜底后 L1 又慢悠悠回来，不能念两遍）；
 *  2. 同一进程内 10 秒同哈希去重，防用户连点把一段话做两次；
 *  3. 结果只留在内存，consume 取走即清；进程死了自然归零，不写 SharedPreferences。
 *
 * 清洗口径（B 路 TapRead 的可借鉴点，按本 App 收紧）：
 *  trim 后 < 2 字丢、纯数字且 <= 6 位当验证码丢（不念）、超长不截断
 *  （分块交给 TextSplitter，绝不在这里切）。
 * 日志只留长度 + 短哈希，绝不写正文（R225 / EventLog.safe）。
 */
object ClipBridge {

    data class Result(val token: Long, val text: String, val via: String)

    private const val DEDUPE_MS = 10_000L

    private val seq = AtomicLong(1)
    private val lock = Any()

    @Volatile private var currentToken: Long = 0L
    @Volatile private var pending: Result? = null
    @Volatile private var deliveredToken: Long = 0L
    @Volatile private var lastHash: Int = 0
    @Volatile private var lastAtMs: Long = 0L
    @Volatile private var lastAccepted: String = ""

    /** 每次点球发一个新 token；旧 token 立即失效。 */
    fun newToken(): Long {
        val t = seq.getAndIncrement()
        synchronized(lock) {
            currentToken = t
            pending = null
            deliveredToken = 0L
        }
        return t
    }

    /** 看门狗用：这个 token 有没有真的把文本交回来。 */
    fun isDelivered(token: Long): Boolean = synchronized(lock) {
        deliveredToken == token && token > 0L
    }

    /** 取走结果，取过即清；没结果返回 null。 */
    fun consume(token: Long): Result? = synchronized(lock) {
        val r = pending
        if (r == null || r.token != token) null
        else {
            pending = null
            r
        }
    }

    /** 只给日志用：返回上次接受的文本，供 EventLog.safe 做成「len + 短哈希」。 */
    fun lastAcceptedText(): String = lastAccepted

    /**
     * 中转页回传。返回 false 表示这份文本不该建任务（空 / 验证码 / 重复 / 过期）。
     * 不抛异常：ROM 上 ClipboardManager 的三态差异已经在上游挡住。
     */
    fun deliver(token: Long, raw: String?, via: String): Boolean {
        val text = clean(raw) ?: run {
            EventLog.ui("CLIP_READ_DROP", "via=$via token=$token reason=empty_or_code")
            return false
        }
        val h = text.hashCode()
        val now = System.currentTimeMillis()
        return synchronized(lock) {
            if (token != currentToken || token <= 0L) {
                EventLog.ui("CLIP_READ_DROP", "via=$via token=$token reason=stale")
                false
            } else if (h == lastHash && now - lastAtMs < DEDUPE_MS) {
                EventLog.ui("CLIP_READ_DROP", "via=$via token=$token reason=duplicate")
                false
            } else {
                lastHash = h
                lastAtMs = now
                lastAccepted = text
                deliveredToken = token
                pending = Result(token, text, via)
                EventLog.ui("CLIP_READ_OK", "via=$via token=$token ${EventLog.safe(text)}")
                true
            }
        }
    }

    /** 只做「能不能念」的判断，不截断、不改写正文。 */
    private fun clean(raw: String?): String? {
        val t = raw?.trim() ?: return null
        if (t.length < 2) return null
        if (t.length <= 6 && t.all { it.isDigit() }) return null
        // 这里只做清洗，不截断、不给任何正文出口；日志一律走 EventLog.safe
        return t
    }
}
