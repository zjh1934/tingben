package com.tingben.app

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RectF
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import com.tingben.app.core.KeepAlive
import com.tingben.app.core.Prefs
import com.tingben.app.core.UiErrors
import com.tingben.app.diag.EventLog

/**
 * R161 · 可选悬浮进度控件，默认关。
 * R214 · 按用户口径重画：不写字，只留圆环 + 中间百分比数字。
 *
 * 形态：整本书合成 = 上下两球叠成 8 字（上=整本进度、下=章节进度）；
 *       首页片段合成 = 单球。两态由 chapterPct 是否 >= 0 决定。
 * 可拖动：按住浮窗任意位置移动，位置只在本会话内有效，不落盘。
 *
 * 浮窗不是保活白名单、不承担续跑；停止 / 完成 / 超时 / 服务销毁
 * 都必须立刻 removeView。停止入口仍在通知与软件内，浮窗本身不再写「停止」二字。
 *
 * 不用 Compose：Service 里没有 LifecycleOwner，挂 ComposeView 要额外造一套 owner。
 * 纯 View + 主线程 Handler，权限没给就直接不显示，不弹窗、不拖垮制作。
 */
/**
 * R267 · 一个开关只管「显不显示」，形态归当前真实任务独占。
 * 优先级：整本制作 > 首页片段合成 > 设置页 0% 预览。
 * 用户实证「一个圈 / 两个圈来回跳」不是两个浮窗：单实例被三方 update 抢着刷，
 * 预览 0%、片段合成 0/1 会把制作进度盖掉，片段合成播完的 hide 还把制作浮窗整个删了。
 */
enum class OverlaySource { PREVIEW, CLIP, PRODUCE }

object OverlayProgress {

    /** R345 · 一枚球的直径；lp() 的默认位置与 build() 的尺寸共用，别再各写一个数。 */
    private const val RING_DP = 56f

    private data class Frame(val done: Int, val total: Int,
                             val chapterPct: Float, val source: OverlaySource)
    private val lock = Any()
    @Volatile private var frame: Frame? = null
    /** R400 · 日志节流：同一帧被三方 update 连着刷时只记一行；重绘照旧每次做。 */
    @Volatile private var lastPctLog = ""

    @Volatile private var root: View? = null
    @Volatile private var lp: WindowManager.LayoutParams? = null
    @Volatile private var topRing: RingView? = null
    @Volatile private var bottomRing: RingView? = null
    private val main = Handler(Looper.getMainLooper())

    private fun enabled(c: Context): Boolean =
        Prefs.overlayProgress(c) && KeepAlive.overlayGranted(c)

    private fun lp(): WindowManager.LayoutParams =
        WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            // R345 · 方形底板撤掉后，球与球之间要透出后面的页面；仍标 OPAQUE
            // 会把这些透明区涂成黑块，等于换个更丑的方形底。不透明改由每枚球
            // 自己画实心圆芯保证（见 RingView.onDraw），窗口本身得能透明。
            PixelFormat.TRANSLUCENT
        ).apply {
            // R214 · 改成 TOP|START，拖动时 x 增大就往右走，跟手指一致
            gravity = Gravity.TOP or Gravity.START
            // R313 · 默认落在内容区右下：不再压住顶栏两枚入口，也不盖住输入提示。
            // 球仍可拖动；松手只贴边、不缩进边缘，百分比数字永远看得全。
            val dm = android.content.res.Resources.getSystem().displayMetrics
            // R345 · 按真实球宽算，不再用旧方形卡片的 72dp 估算（否则右下留空档）。
            val box = (RING_DP * dm.density).toInt()
            x = (dm.widthPixels - box - (16 * dm.density).toInt()).coerceAtLeast(0)
            // R401 · 真机截图：0.58 落在右下底部播放器/三键栏区域，既压住
            // 最后一章章名，又和顶部「整本制作 14%」重复显眼。初始落点上移，
            // 用户仍可随时拖到任意位置（拖动逻辑一字没动）。
            y = (dm.heightPixels * 0.40f).toInt()
        }

    /** R217 · 0~1 比例 → 0~100 的纯数值文本；越界一律夹住，绝不露出段号。 */
    private fun pctLabel(pct: Float): String =
        (pct * 100).toInt().coerceIn(0, 100).toString()

    /** 一枚球：底环 + 按百分比走的描边弧 + 中间百分比数字，不写书名、不写解释。 */
    private class RingView(c: Context, private val sizePx: Int) : View(c) {
        var pct: Float = 0f
            set(v) { field = v.coerceIn(0f, 1f); invalidate() }

        private val stroke = sizePx * 0.11f
        // R345 · 方形底板撤掉：不透明下沉到每枚球自身，只铺到环中心线（r），
        // 不越过环外沿。两球叠成 8 字时下球的芯够不到上球的环，不削掉上球下半圈。
        private val disc = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = 0xFFF4F6FA.toInt()
        }
        // R307 · 底色改成不透明浅色，原来的白描边 / 白字会在白页上消失，
        // 换成深灰底环、主色弧、深色数字；不靠透明度换可读性。
        private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = stroke
            color = 0xFFD9DEE8.toInt()
        }
        private val arc = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = stroke
            strokeCap = Paint.Cap.ROUND
            color = 0xFF2F6FE0.toInt()
        }
        private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0xFF1D2129.toInt()
            textAlign = Paint.Align.CENTER
            textSize = sizePx * 0.40f
            isFakeBoldText = true
        }
        // R217 · 用户真机反馈：球上写「1」「2」看着像段号，不像百分比。
        // 数字主体仍是 0~100 的纯数值（0% 写 0、90% 写 90），右侧补一个小号
        // % 字符标明单位；不写书名、不写解释、不写段数。
        private val percentSign = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = 0xFF1D2129.toInt()
            textAlign = Paint.Align.CENTER
            textSize = sizePx * 0.16f
            isFakeBoldText = true
        }

        override fun onMeasure(w: Int, h: Int) = setMeasuredDimension(sizePx, sizePx)

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val cx = width / 2f
            val cy = height / 2f
            val r = sizePx / 2f - stroke
            val oval = RectF(cx - r, cy - r, cx + r, cy + r)
            // R345 · 先铺自己的不透明圆芯，球外仍透出后面的页面，不再垫方形底。
            canvas.drawCircle(cx, cy, r, disc)
            canvas.drawArc(oval, 0f, 360f, false, track)
            // 从 12 点方向顺时针描到百分比处：50% 就转到半圈
            if (pct > 0f) canvas.drawArc(oval, -90f, 360f * pct, false, arc)
            val fm = label.fontMetrics
            val baseY = cy - (fm.ascent + fm.descent) / 2f
            val num = pctLabel(pct)
            val signW = percentSign.measureText("%")
            // 数字略偏左、% 贴在右，两块合起来仍居中
            canvas.drawText(num, cx - signW / 2f - sizePx * 0.01f, baseY, label)
            canvas.drawText("%", cx + label.measureText(num) / 2f,
                baseY - sizePx * 0.11f, percentSign)
        }
    }

    private fun build(c: Context): LinearLayout {
        // R436 · 大小跟随设置；默认 56dp 仍走 R345 那颗基准球，老锚点一字不动。
        val size = (RING_DP * c.resources.displayMetrics.density).toInt()
            .takeIf { Prefs.overlaySizeDp(c) == 56 }
            ?: OverlayLayoutPolicy.ballPx(c)
        val top = RingView(c, size)
        val bottom = RingView(c, size).apply { visibility = View.GONE }
        val box = LinearLayout(c).apply {
            orientation = LinearLayout.VERTICAL
            // R345 · 不再垫方形底板（圆角卡片 + 2dp 描边），也不再留 4dp 内边距：
            // 窗口只装两枚圆球，球与球之间透出后面的页面；不透明由 RingView
            // 自己的圆芯保证，白页上数字与环照样看得清。
        }
        box.addView(top)
        // 两球略叠，视觉上成 8 字；单球时这枚 GONE，只剩上面那枚
        box.addView(bottom, LinearLayout.LayoutParams(size, size).apply {
            topMargin = -(size / 7)
        })
        // R313 · 按住可拖；松手贴到最近边缘，但整块留在屏内，不缩进去一半。
        // 默认位置由 lp() 给在内容区右下，不压顶栏也不盖输入提示。
        box.setOnTouchListener(object : View.OnTouchListener {
            private var downX = 0
            private var downY = 0
            private var originX = 0
            private var originY = 0

            private fun moveTo(v: View, x: Int, y: Int) {
                val p = lp ?: return
                p.x = x; p.y = y
                try {
                    (v.context.getSystemService(Context.WINDOW_SERVICE)
                        as? WindowManager)?.updateViewLayout(v, p)
                } catch (_: Throwable) { }
            }

            override fun onTouch(v: View, e: MotionEvent): Boolean {
                val params = lp ?: return true
                val sw = v.context.resources.displayMetrics.widthPixels
                val sh = v.context.resources.displayMetrics.heightPixels
                val w = v.width
                val h = v.height
                val maxY = (sh - h).coerceAtLeast(0)
                when (e.action) {
                    MotionEvent.ACTION_DOWN -> {
                        // R313 · 不再有「贴边缩进一半」的隐藏态，按下即可直接拖
                        downX = e.rawX.toInt(); downY = e.rawY.toInt()
                        originX = params.x; originY = params.y
                    }
                    MotionEvent.ACTION_MOVE -> {
                        moveTo(v, originX + e.rawX.toInt() - downX,
                            (originY + e.rawY.toInt() - downY).coerceIn(0, maxY))
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        // R313 · 贴到最近边缘，但整块留在屏内：缩进一半会让百分比看不全
                        val left = params.x + w / 2 < sw / 2
                        val maxX = (sw - w).coerceAtLeast(0)
                        val baseX = (if (left) 0 else maxX).coerceIn(0, maxX)
                        // R436 · 贴边吸附 / 贴边半隐藏都从设置读：默认（吸附开、
                        // 半隐藏关）与 R313 逐字一致；半隐藏时才把球推出屏外露 1/3。
                        val finalX = when {
                            !Prefs.overlaySnap(v.context) -> params.x.coerceIn(0, maxX)
                            Prefs.overlayEdgeHide(v.context) ->
                                OverlayLayoutPolicy.edgeX(v.context, left, w, true)
                            else -> baseX
                        }
                        moveTo(v, finalX, params.y.coerceIn(0, maxY))
                    }
                }
                return true
            }
        })
        topRing = top
        bottomRing = bottom
        return box
    }

    /**
     * R267 · 低优先级来源不覆盖高优先级的进度，只按当前真实帧重绘一次。
     * 好处：制作中拨开设置开关、或首页点「听这段」，立刻看到的是制作球，
     * 不用等下一段 emit；也不会再出现 0% 预览把上球刷掉的假「不更新」。
     * 双球只属于整本制作（chapterPct >= 0f）；片段合成 / 预览一律单球。
     */
    fun update(c: Context, book: String, stage: String, done: Int, total: Int,
               chapterPct: Float = -1f,
               source: OverlaySource = OverlaySource.PREVIEW) {
        val app = c.applicationContext
        if (!enabled(app)) { hide(c); return }
        val target = synchronized(lock) {
            val cur = frame
            val f = if (cur != null && source.ordinal < cur.source.ordinal) cur
                    else Frame(done, total, chapterPct, source)
            frame = f
            f
        }
        main.post {
            try {
                val wm = app.getSystemService(Context.WINDOW_SERVICE) as? WindowManager
                    ?: return@post
                // R436 · 不透明度：新建窗口带当前值，已显示的窗口每段 update
                // 校正一次（设置里拖动滑杆后不用重开浮窗就能看见变化）。
                val alphaNow = Prefs.overlayAlpha(app)
                if (root == null) {
                    val params = lp().apply {
                        alpha = alphaNow
                        // R443 · 真机截图：两枚进度球初始就压在目录页最右一列段号上。
                        // R436 把「贴边 / 贴边半隐藏 / 大小」接到了松手拖动与新建尺寸，
                        // 却漏了初始落点——用户在设置里开了半隐藏，不拖一下球也不生效。
                        // 这里让新建窗口与拖动同一套 policy：默认（吸附开、半隐藏关）
                        // 落点与 R313 逐字等价，改了大小/半隐藏当场生效。lp() 本体不动。
                        val ball = OverlayLayoutPolicy.ballPx(app)
                        if (Prefs.overlaySnap(app)) {
                            x = OverlayLayoutPolicy.edgeX(
                                app, false, ball, Prefs.overlayEdgeHide(app))
                        }
                        y = OverlayLayoutPolicy.clampY(app, y, ball)
                    }
                    val v = build(app)
                    wm.addView(v, params)
                    root = v
                    lp = params
                    EventLog.log(EventLog.Kind.UI, "OVERLAY_SHOW", "悬浮进度已显示")
                } else {
                    val p = lp
                    val v = root
                    if (p != null && v != null && p.alpha != alphaNow) {
                        p.alpha = alphaNow
                        try { wm.updateViewLayout(v, p) } catch (_: Throwable) { }
                    }
                }
                val doneNow = target.done
                val totalNow = target.total
                // R415 · -1f 是「单球 / 章进度还没算出来」的合法哨兵：
                // 下球必须 GONE，不能像 R414 的 clamp 那样把它画成 0% 双球
                // （那会让片段合成、调音台预览也凭空多一个空下球）。
                // clamp 只用于画与记日志，绝不产出 bottom=-100。
                val rawPct = target.chapterPct
                val chapterPctNow = rawPct.coerceIn(0f, 1f)
                val topPct = if (totalNow > 0) doneNow.toFloat() / totalNow else 0f
                topRing?.pct = topPct
                // R255 · 每次都强制重绘一次；不落书名，只记纯数值与来源，
                // 真机日志可定位是上游没传还是 View 没画。
                topRing?.postInvalidate()
                if (target.source == OverlaySource.PRODUCE && rawPct >= 0f) {
                    bottomRing?.visibility = View.VISIBLE
                    bottomRing?.pct = chapterPctNow
                } else {
                    bottomRing?.visibility = View.GONE
                }
                val sig = "$doneNow/$totalNow/${(topPct * 100).toInt()}/" +
                    "${(chapterPctNow * 100).toInt()}/${target.source.name}"
                // R414 · total<=0 是启动占位帧，球可以挂出来但不写诊断日志，
                // 免得「0/0」和「-100」混进 24h 日志制造假回归。
                if (totalNow > 0 && sig != lastPctLog) {
                    lastPctLog = sig
                    EventLog.log(EventLog.Kind.UI, "OVERLAY_PCT",
                        "top=${(topPct * 100).toInt()} bottom=${(chapterPctNow * 100).toInt()} " +
                            "rings=${if (rawPct >= 0f) 2 else 1} " +
                            "done=$doneNow total=$totalNow src=${target.source.name}",
                        level = EventLog.Level.TRACE)
                }
            } catch (t: Throwable) {
                // 厂商 ROM 可能拒绝 addView；浮窗是可选增强，不能拖垮制作
                UiErrors.report("悬浮进度显示不了，制作照常进行", t)
                root = null; lp = null; topRing = null; bottomRing = null
            }
        }
    }

    /** R267 · 低来源的「播完/取消」不许把高来源（制作中）的浮窗一起删掉。 */
    fun hide(c: Context, source: OverlaySource) {
        val cur = synchronized(lock) { frame }
        if (cur != null && source.ordinal < cur.source.ordinal) return
        hide(c)
    }

    /** 停止 / 完成 / 超时 / 服务销毁 / 关开关一律调它，绝不把 View 留在屏幕上。 */
    fun hide(c: Context) {
        val app = c.applicationContext
        synchronized(lock) { frame = null }
        main.post {
            val v = root ?: return@post
            root = null; lp = null; topRing = null; bottomRing = null
            try {
                val wm = app.getSystemService(Context.WINDOW_SERVICE) as? WindowManager
                wm?.removeViewImmediate(v)
            } catch (_: Throwable) { }
        }
    }
}
