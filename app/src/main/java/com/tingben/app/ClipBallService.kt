package com.tingben.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import com.tingben.app.core.ClipBridge
import com.tingben.app.core.ClipLibrary
import com.tingben.app.core.ClipReadLauncher
import com.tingben.app.core.ClipTaskRunner
import com.tingben.app.core.KeepAlive
import com.tingben.app.core.PlayQueue
import com.tingben.app.core.Prefs
import com.tingben.app.core.Producer
import com.tingben.app.core.Track
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * R419 · 常驻悬浮剪贴板朗读球的前台服务（specialUse）。
 *
 * 只做四件事：让球活着、点球取词、按小说切块逻辑合成、追加到首页粘贴朗读并顺序播。
 * 不读后台剪贴板（取词走 ClipReadLauncher 的透明中转页 + L2 通知兜底）；
 * 不抢远端优先级（ClipTaskRunner 里走 OWNER_CLIP 的 awaitAndAcquire）；
 * 不打断书的断点续跑（R436/R444 起制作中两球并存，服务不退出、通知常驻）。
 *
 * 启动只来自用户在设置页点开关（前台手势）；不承诺开机自启（Android 15+
 * SAW 豁免收窄为「当前有可见叠加窗」）。销毁顺序：停动画 → removeViewImmediate
 * → stopForeground(REMOVE) → stopSelf，绝不留鬼影球。
 */
class ClipBallService : Service() {

    companion object {
        const val ACTION_STOP = "com.tingben.app.CLIP_BALL_STOP"
        private const val CHANNEL = "tingben_clip_ball"
        private const val NOTIF_ID = 20261204
        private const val POLL_MS = 120L
        private const val POLL_MAX = 45
        // R418-b · 防抖三条：合成未满 300ms 不切形态、播完留 600ms 收尾、
        // 错误瞬态回来源态。写在服务里，View 只负责画。
        private const val MIN_SYNTH_MS = 300L
        private const val PLAY_TAIL_MS = 600L
        private const val ERROR_MS = 2500L

        fun start(c: Context) {
            try { c.startForegroundService(Intent(c, ClipBallService::class.java)) }
            catch (_: Throwable) { }
        }
        fun stop(c: Context) {
            try { c.stopService(Intent(c, ClipBallService::class.java)) }
            catch (_: Throwable) { }
        }
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val main = Handler(Looper.getMainLooper())
    private var root: ClipBallView? = null
    private var lp: WindowManager.LayoutParams? = null
    @Volatile private var cancelled = false
    private var playingParts = 0
    @Volatile private var finishing = false

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
        PlayQueue.attach(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { finishAll(); return START_NOT_STICKY }
        if (!Prefs.clipBall(this)) { finishAll(); return START_NOT_STICKY }
        if (!KeepAlive.overlayGranted(this)) {
            Prefs.setClipBall(this, false)
            EventLog.ui("CLIP_BALL_SKIP", "reason=overlay_revoked")
            finishAll(); return START_NOT_STICKY
        }
        if (!startForegroundCompat()) return START_NOT_STICKY
        showView()
        scheduleYieldCheck()
        return START_STICKY
    }

    private fun notification(): Notification {
        val open = PendingIntent.getActivity(this, 1,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val close = PendingIntent.getService(this, 2,
            Intent(this, ClipBallService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
            Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        return b.setSmallIcon(com.tingben.app.R.drawable.ic_stat)
            .setContentTitle("书声 · 剪贴板朗读球")
            .setContentText("点红色小喇叭读剪贴板 · 这里可关闭")
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(
                android.R.drawable.ic_menu_close_clear_cancel, "关闭悬浮球", close).build())
            .build()
    }

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(NotificationManager::class.java) ?: return
            if (nm.getNotificationChannel(CHANNEL) == null) {
                nm.createNotificationChannel(NotificationChannel(CHANNEL,
                    "剪贴板朗读球", NotificationManager.IMPORTANCE_LOW).apply {
                    description = "常驻悬浮球，通知栏可一键关闭"
                    setShowBadge(false)
                })
            }
        }
    }

    /** 返回 false 表示 startForeground 被系统拒了，调用方立刻收尾，不再 addView。 */
    private fun startForegroundCompat(): Boolean = try {
        val n = notification()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIF_ID, n)
        }
        true
    } catch (t: Throwable) {
        EventLog.ui("CLIP_BALL_FGS_ERR", "reason=${t.javaClass.simpleName}")
        finishAll()
        false
    }

    private fun showView() {
        if (root != null) return
        val wm = getSystemService(Context.WINDOW_SERVICE) as? WindowManager ?: return
        // R436 · 两球共用同一套大小与不透明度口径，不再各写一个 56。
        val ball = OverlayLayoutPolicy.ballPx(this)
        val (dx0, dy) = OverlayLayoutPolicy.default(this, ball)
        // R444 · 用户纠正：「那个红球不是书声的，是别的悬浮球」；并指出
        // 书声的朗读球跟「跟进度的悬浮球」不能共存。R436 已去掉制作中把
        // 朗读球 alpha 设 0 的主动互斥，但初始落点仍各写各的：R443 让进度球
        // 新建时读贴边 / 半隐藏，朗读球这里还固定用 default() 的右侧安全区，
        // 两球一个贴边一个不贴边，看着就像「不能共存」。现在同一套设置口径，
        // 两球仍按 25% / 40% 高度错开，制作中并存不再互相顶掉。
        val dx = if (Prefs.overlaySnap(this))
            OverlayLayoutPolicy.edgeX(this, false, ball, Prefs.overlayEdgeHide(this))
            else dx0
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = dx; y = dy
            alpha = Prefs.overlayAlpha(this@ClipBallService)
        }
        val v = ClipBallView(this)
        v.posX = dx
        v.posY = dy
        v.onDrag = { nx, ny ->
            v.posX = nx
            v.posY = ny
            val p = lp
            if (p != null) {
                p.x = nx
                p.y = OverlayLayoutPolicy.clampY(this@ClipBallService, ny, ball)
                try { wm.updateViewLayout(v, p) } catch (_: Throwable) { }
            }
        }
        v.onSnap = { nx, ny ->
            val (sx, sy) = OverlayLayoutPolicy.snap(this@ClipBallService, nx, ny, ball)
            v.posX = sx; v.posY = sy
            val p = lp
            if (p != null) {
                p.x = sx; p.y = sy
                try { wm.updateViewLayout(v, p) } catch (_: Throwable) { }
            }
        }
        v.onClick = { onBallClick() }
        try {
            wm.addView(v, params)
            root = v; lp = params
            EventLog.ui("CLIP_BALL_SHOW", "x=$dx y=$dy")
        } catch (t: Throwable) {
            EventLog.ui("CLIP_BALL_ADD_ERR", "reason=${t.javaClass.simpleName}")
            Prefs.setClipBall(this, false)
            finishAll()
        }
    }

    private fun rootVisible(): Boolean =
        root?.visibility == View.VISIBLE && root?.isAttachedToWindow == true

    private fun onBallClick() {
        val v = root ?: return
        when (v.state) {
            ClipBallState.IDLE -> beginRead()
            ClipBallState.SYNTH -> {
                cancelled = true
                EventLog.ui("CLIP_BALL_CANCEL", "by=user")
                v.setState(ClipBallState.IDLE)
            }
            ClipBallState.PLAYING -> {
                try { PlayQueue.release() } catch (_: Throwable) { }
                v.setState(ClipBallState.IDLE)
            }
            ClipBallState.ERROR -> v.restoreFromError()
        }
    }

    private fun beginRead() {
        val token = ClipReadLauncher.launch(this, rootVisible())
        poll(token, 0)
    }

    /** L1 透明中转页或 L2 通知把文本交回来；看门狗最多等约 5.4 秒。 */
    private fun poll(token: Long, round: Int) {
        if (finishing) return
        val r = ClipBridge.consume(token)
        if (r != null) { onText(r.text); return }
        if (round >= POLL_MAX) {
            EventLog.ui("CLIP_BALL_NO_TEXT", "token=$token")
            return
        }
        main.postDelayed({ poll(token, round + 1) }, POLL_MS)
    }

    private fun onText(text: String) {
        cancelled = false
        val v = root ?: return
        v.setState(ClipBallState.SYNTH, 0, 0)
        val synthStartAt = System.currentTimeMillis()
        // R424 · 只在「点球」这一次手势里按文本哈希复用未完成任务；
        // 不扫描启动、不自动续跑、不排队重放，一次点击仍等于一次事务。
        val id = ClipTaskRunner.pickTaskKey(this, text)
        EventLog.ui("CLIP_BALL_TASK", "id=${id.take(6)} chars=${text.length} resume=1")
        scope.launch {
            val res = ClipTaskRunner.run(this@ClipBallService, text, id,
                cancelled = { cancelled },
                onProgress = { done, total ->
                    main.post {
                        if (!cancelled) root?.setState(ClipBallState.SYNTH, done, total)
                    }
                },
                policy = ClipTaskRunner.ResumePolicy.RESUME)
            main.post {
                val parts = res.getOrNull()
                if (parts == null || cancelled) {
                    root?.flashError(ClipBallState.SYNTH)
                    EventLog.ui("CLIP_BALL_FAIL", "id=${id.take(6)}")
                    main.postDelayed({ if (!finishing) root?.restoreFromError() }, ERROR_MS)
                    return@post
                }
                // 合成未满 300ms 不切形态：极短文本也看得见「转了一下」。
                val wait = (MIN_SYNTH_MS - (System.currentTimeMillis() - synthStartAt))
                    .coerceAtLeast(0L)
                if (wait > 0) main.postDelayed({ startPlaying(parts, id, text) }, wait)
                else startPlaying(parts, id, text)
            }
        }
    }

    /** 全部分块就绪才开始播（规划 §5.2：不边合成边播）。 */
    private fun startPlaying(parts: ClipTaskRunner.Parts, id: String, text: String) {
        if (finishing || cancelled) return
        // R424 · 缺块跳过但绝不假装完整：落死信埋点 + 条目 reason 短码可回看。
        if (parts.dead.isNotEmpty()) {
            EventLog.ui("CLIP_BALL_DEAD",
                "key=${id.take(6)} n=${parts.dead.size} idx=${parts.dead.joinToString(",")}")
        }
        val item = ClipLibrary.createParts(this, text, parts.files, parts.dead.size)
        playingParts = parts.files.size
        val tracks = parts.files.mapIndexed { i, f ->
            Track(f, "剪贴板朗读 · " + (i + 1) + "/" + parts.files.size,
                id = "clipball:$id:$i")
        }
        try {
            PlayQueue.attach(this)
            PlayQueue.setTracks(tracks, "clip")
            PlayQueue.playFrom(0)
            root?.setState(ClipBallState.PLAYING, 0, playingParts)
            EventLog.ui("CLIP_BALL_PLAY",
                "id=${id.take(6)} parts=${parts.files.size} failed=${parts.failed} " +
                    "clip=${item?.id?.take(6) ?: "none"}")
            watchPlayback()
        } catch (t: Throwable) {
            EventLog.ui("CLIP_BALL_PLAY_ERR", "reason=${t.javaClass.simpleName}")
            root?.flashError(ClipBallState.SYNTH)
            main.postDelayed({ if (!finishing) root?.restoreFromError() }, ERROR_MS)
        }
    }

    /** 播完留 600ms 收尾再回小喇叭；不引第三方监听库，主线程轻量轮询既有 state。 */
    private fun watchPlayback() {
        val s = PlayQueue.state.value
        if (s.ended || (!s.isPlaying && s.index < 0)) {
            main.postDelayed({ if (!finishing) root?.setState(ClipBallState.IDLE) },
                PLAY_TAIL_MS)
            return
        }
        if (s.index >= 0 && root?.state == ClipBallState.PLAYING) {
            root?.setState(ClipBallState.PLAYING,
                (s.index + 1).coerceAtMost(playingParts), playingParts)
        }
        main.postDelayed({ if (!finishing) watchPlayback() }, 800L)
    }

    /** R436/R444 · 两球并存：窗口常在，每 5 秒把设置里的不透明度应用到已显示的窗口。 */
    private fun scheduleYieldCheck() {
        if (finishing) return
        // R436 · 用户口径「进度的悬浮窗和剪贴板朗读的悬浮窗为什么不能并存」：
        // 原来这里在制作中把朗读球 alpha 设 0（完全隐形），是主动互斥。
        // 现在两球并存，只跟着设置里的不透明度走；制作中不再偷偷藏球。
        // 每 5 秒顺带把设置里改过的 alpha 应用到已显示的窗口上。
        val p = lp; val v = root
        if (p != null && v != null) {
            val want = Prefs.overlayAlpha(this)
            if (p.alpha != want) {
                p.alpha = want
                try {
                    (getSystemService(Context.WINDOW_SERVICE) as? WindowManager)
                        ?.updateViewLayout(v, p)
                } catch (_: Throwable) { }
            }
        }
        main.postDelayed({ scheduleYieldCheck() }, 5000L)
    }

    private fun finishAll() {
        if (finishing) return
        finishing = true
        cancelled = true
        main.removeCallbacksAndMessages(null)
        try {
            val v = root
            if (v != null) {
                (getSystemService(Context.WINDOW_SERVICE) as? WindowManager)
                    ?.removeViewImmediate(v)
            }
        } catch (_: Throwable) { }
        root = null; lp = null
        try { PlayQueue.release() } catch (_: Throwable) { }
        try { scope.cancel() } catch (_: Throwable) { }
        @Suppress("DEPRECATION")
        stopForeground(true)
        stopSelf()
    }

    override fun onDestroy() {
        finishAll()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
