package com.tingben.app

import android.app.Activity
import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import com.tingben.app.core.ClipBridge
import com.tingben.app.diag.EventLog

/**
 * R418-b · Step 2 · 透明中转页：唯一职责是「在真正拿到窗口焦点后读一次剪贴板」。
 *
 * 为什么必须有这一页：Android 10（API 29）起，非默认输入法、非聚焦应用
 * 调 ClipboardManager.getPrimaryClip() 一律拿不到值；前台服务和
 * SYSTEM_ALERT_WINDOW 权限都不改变焦点判定。用户点悬浮球的那一下是用户手势，
 * 把这次点击合法地升级成一次前台跳转，是唯一站得住的取词路径。
 *
 * 三条红线（A 路调研 + 合规）：
 *  1. 真 Activity、真获焦、秒关，绝不用 WindowManager 加透明叠加窗冒充
 *     （那正是官方点名的轻触劫持，Android 12+ 也拿不到焦点）；
 *  2. 任何异常路径都 finish()，3 秒超时自杀，绝不留可点透明层；
 *     本页窗口直接设 FLAG_NOT_TOUCHABLE，透明层不吃任何点击；
 *  3. Android 12+ 系统弹的「已粘贴」提示不屏蔽、不裁剪，那是合规证据。
 *
 * 本页不合成、不播、不落盘正文；取到的文字只经 ClipBridge 一次性回传，
 * 日志只留长度 + 短哈希（沿用 EventLog.safe 的 R225 脱敏口径）。
 */
class ClipReadActivity : Activity() {

    companion object {
        const val EXTRA_TOKEN = "com.tingben.app.CLIP_READ_TOKEN"
        const val EXTRA_VIA = "com.tingben.app.CLIP_READ_VIA"
        const val VIA_L1 = "L1"
        const val VIA_L2 = "L2"
        private const val TIMEOUT_MS = 3000L
        // ClipDescription.EXTRA_IS_SENSITIVE 是 API 33 常量，minSdk 26 用字面量更稳
        private const val SENSITIVE_KEY = "android.content.extra.IS_SENSITIVE"
    }

    private val main = Handler(Looper.getMainLooper())
    private var once = false
    private var token = 0L
    private var via = VIA_L1
    private var timeout: Runnable? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 透明且不吃点击：用户看到的是「点了一下球」，不是被一层玻璃挡住。
        window.setFlags(
            WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
            WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
        )
        token = intent?.getLongExtra(EXTRA_TOKEN, 0L) ?: 0L
        via = intent?.getStringExtra(EXTRA_VIA) ?: VIA_L1
        if (token <= 0L) {
            EventLog.ui("CLIP_READ_BAD_TOKEN", "via=$via")
            finishQuietly()
            return
        }
        val kill = Runnable {
            EventLog.ui("CLIP_READ_TIMEOUT", "via=$via token=$token")
            finishQuietly()
        }
        timeout = kill
        main.postDelayed(kill, TIMEOUT_MS)
        EventLog.ui("CLIP_READ_OPEN", "via=$via token=$token")
    }

    /**
     * 比 onResume 可靠：旋转 / 热启动可能二次触发，用 once 闸门只读一次。
     * 焦点没到就读，正是 Android 10+ 返回 null 的典型现场。
     */
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || once || token <= 0L) return
        once = true
        try {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            if (cm == null) {
                EventLog.ui("CLIP_READ_ERR", "via=$via reason=no_clipboard_service")
                return
            }
            // hasPrimaryClip() 在部分 ROM 上会因焦点/权限抛异常，三态都防
            val has = try { cm.hasPrimaryClip() } catch (_: Throwable) { false }
            if (!has) {
                EventLog.ui("CLIP_READ_EMPTY", "via=$via token=$token")
                return
            }
            val clip = try { cm.primaryClip } catch (_: Throwable) { null }
            if (clip == null || clip.itemCount <= 0) {
                EventLog.ui("CLIP_READ_EMPTY", "via=$via token=$token")
                return
            }
            // 敏感标记（口令/验证码类）按产品策略不入库、不合成
            val sensitive = try {
                clip.description?.extras?.getBoolean(SENSITIVE_KEY, false) == true
            } catch (_: Throwable) { false }
            if (sensitive) {
                EventLog.ui("CLIP_READ_SENSITIVE", "via=$via token=$token")
                return
            }
            // coerceToText 而不是 toString：兼容 Intent ClipData 与超长文本
            val raw = try {
                clip.getItemAt(0).coerceToText(this)?.toString()
            } catch (_: Throwable) { null }
            val ok = ClipBridge.deliver(token, raw, via)
            EventLog.ui("CLIP_READ_DELIVER", "via=$via token=$token ok=$ok " +
                EventLog.safe(ClipBridge.lastAcceptedText()))
        } catch (t: Throwable) {
            EventLog.ui("CLIP_READ_ERR", "via=$via token=$token " +
                "reason=${t.javaClass.simpleName}")
        } finally {
            finishQuietly()
        }
    }

    /** 任何路径都不许把透明层留在屏幕上。 */
    private fun finishQuietly() {
        timeout?.let { main.removeCallbacks(it) }
        timeout = null
        try {
            @Suppress("DEPRECATION")
            overridePendingTransition(0, 0)
        } catch (_: Throwable) { }
        try { finish() } catch (_: Throwable) { }
    }

    override fun onDestroy() {
        timeout?.let { main.removeCallbacks(it) }
        timeout = null
        super.onDestroy()
    }
}
