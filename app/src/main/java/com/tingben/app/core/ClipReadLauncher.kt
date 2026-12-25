package com.tingben.app.core

import android.app.ActivityOptions
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Notification
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import com.tingben.app.ClipReadActivity
import com.tingben.app.diag.EventLog

/**
 * R418-b · Step 2 · 悬浮球点击后的「启动 + 看门狗 + 兜底」层。
 *
 * 自己绝不读剪贴板（那会把后台直读的合规风险带回来），只负责把一次点击
 * 变成一次合法的前台跳转，并在系统静默拦截时给一个 100% 可用的第二入口。
 *
 * 必须做的三件事（A 路调研的硬性必做项，不是优化项）：
 *  1. Android 15+ 启动前断言「当前有可见叠加窗」——浮窗被隐藏/移除后
 *     SAW 的 BAL 豁免即失效，裸 startActivity 会被静默吞掉；
 *  2. Android 14+ 显式 setPendingIntentBackgroundActivityStartMode(ALLOWED)，
 *     targetSdk 34 起发送方默认不再带 BAL 权限；
 *  3. 200ms 看门狗：中转页没起来就判定被拦（原生 BAL 或小米「后台弹出界面」
 *     默认拒，且不抛异常、不崩溃），立刻弹 L2 通知，用户点通知即合法手势上下文。
 *
 * 权限被撤 / 通知没授权 / 弹通知失败，都只记一行日志并回落，绝不循环弹设置页。
 */
object ClipReadLauncher {

    private const val WATCHDOG_MS = 200L
    private const val CHANNEL = "tingben_clip_read"
    private const val NOTIF_ID = 20261203

    private val main = Handler(Looper.getMainLooper())

    /**
     * @param overlayVisible 调用方（ClipBallService）维护的「当前确有已 addView
     *                       且 View.VISIBLE 的叠加视图」。Step 2 由调用方传入，
     *                       Step 3 接上服务后由服务内部断言。
     * @return 本次点击的 token，供调用方 consume 结果。
     */
    fun launch(c: Context, overlayVisible: Boolean): Long {
        val app = c.applicationContext
        val token = ClipBridge.newToken()

        if (!KeepAlive.overlayGranted(app)) {
            EventLog.ui("CLIP_READ_L1_SKIP", "token=$token reason=overlay_revoked")
            fallbackNotice(app, token)
            return token
        }
        if (!overlayVisible) {
            // Android 15+ 硬前提：没有可见叠加窗就不能从后台拉 Activity
            EventLog.ui("CLIP_READ_L1_SKIP", "token=$token reason=no_visible_overlay")
            fallbackNotice(app, token)
            return token
        }

        val intent = Intent(app, ClipReadActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or
                Intent.FLAG_ACTIVITY_NO_ANIMATION or
                Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS)
            putExtra(ClipReadActivity.EXTRA_TOKEN, token)
            putExtra(ClipReadActivity.EXTRA_VIA, ClipReadActivity.VIA_L1)
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                val opts = ActivityOptions.makeBasic()
                opts.setPendingIntentBackgroundActivityStartMode(
                    ActivityOptions.MODE_BACKGROUND_ACTIVITY_START_ALLOWED)
                app.startActivity(intent, opts.toBundle())
            } else {
                app.startActivity(intent)
            }
            EventLog.ui("CLIP_READ_L1", "token=$token")
        } catch (t: Throwable) {
            EventLog.ui("CLIP_READ_L1_ERR", "token=$token " +
                "reason=${t.javaClass.simpleName}")
            fallbackNotice(app, token)
            return token
        }

        main.postDelayed({
            if (!ClipBridge.isDelivered(token)) {
                EventLog.ui("CLIP_READ_L1_BLOCKED", "token=$token")
                fallbackNotice(app, token)
            }
        }, WATCHDOG_MS)
        return token
    }

    /** L2：通知 PendingIntent 点开同一个中转页，用户点通知即合法手势上下文。 */
    private fun fallbackNotice(c: Context, token: Long) {
        try {
            val nm = c.getSystemService(Context.NOTIFICATION_SERVICE)
                    as? NotificationManager ?: return
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                if (nm.getNotificationChannel(CHANNEL) == null) {
                    nm.createNotificationChannel(
                        NotificationChannel(CHANNEL, "剪贴板朗读兜底",
                            NotificationManager.IMPORTANCE_LOW).apply {
                            description = "悬浮球取词被系统拦下时，点这条通知再读一次"
                            setShowBadge(false)
                        })
                }
            }
            val intent = Intent(c, ClipReadActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or
                    Intent.FLAG_ACTIVITY_NO_ANIMATION or
                    Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS)
                putExtra(ClipReadActivity.EXTRA_TOKEN, token)
                putExtra(ClipReadActivity.EXTRA_VIA, ClipReadActivity.VIA_L2)
            }
            val pi = PendingIntent.getActivity(c, token.toInt(), intent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val b = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
                Notification.Builder(c, CHANNEL) else Notification.Builder(c)
            val n = b
                .setSmallIcon(com.tingben.app.R.drawable.ic_stat)
                .setContentTitle("书声 · 读取剪贴板")
                .setContentText("点一下，把刚复制的文字读出来")
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setOngoing(false)
                .build()
            nm.notify(NOTIF_ID, n)
            EventLog.ui("CLIP_READ_L2", "token=$token")
        } catch (t: Throwable) {
            // 通知权限没给 / 厂商拒绝 / 任何意外：只记一行，不崩、不循环弹设置
            EventLog.ui("CLIP_READ_L2_ERR", "token=$token " +
                "reason=${t.javaClass.simpleName}")
        }
    }
}
