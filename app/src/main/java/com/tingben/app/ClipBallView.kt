package com.tingben.app

import android.view.animation.LinearInterpolator
import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.provider.Settings
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import com.tingben.app.diag.EventLog

/**
 * R419 · 常驻悬浮剪贴板朗读球，纯 View（Service 没有 LifecycleOwner，不挂 ComposeView）。
 *
 * 三态（用户 R418-b 拍板按研究员 C 表 5 采纳）：
 *  IDLE    红色小喇叭圆球 —— 等待，点一下读剪贴板
 *  SYNTH   不停转圈 + 弧形块进度 —— 合成中，点一下取消
 *  PLAYING 胶囊 + 暂停双竖条 + 第 N/M 块 —— 播放中，点一下暂停/停止
 *  ERROR   感叹号瞬态 2.5 秒，回来源态
 *
 * 减少动态效果时转圈改阶跃弧（进度仍可读），不形变、不旋转。
 * 忙态吞第二次 DOWN，不靠 setEnabled(false)（FLAG_NOT_FOCUSABLE 窗口里不总生效）。
 */
enum class ClipBallState { IDLE, SYNTH, PLAYING, ERROR }

class ClipBallView(c: Context) : View(c) {

    private val d = c.resources.displayMetrics.density
    private val ball = (56 * d).toInt()
    private val capsule = (104 * d).toInt()

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val white = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt(); style = Paint.Style.FILL
    }
    private val whiteStroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt(); style = Paint.Style.STROKE
        strokeWidth = 3.2f * d; strokeCap = Paint.Cap.ROUND
    }
    private val track = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0x55FFFFFF; style = Paint.Style.STROKE; strokeWidth = 4f * d
    }
    private val label = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFFFFFFF.toInt(); textAlign = Paint.Align.CENTER
        textSize = 11 * d; isFakeBoldText = true
    }

    private val idleColor = 0xFFD93B3B.toInt()
    private val synthColor = 0xFF2F3A52.toInt()
    private val playingColor = 0xFF4338CA.toInt()
    private val errorColor = 0xFFB45309.toInt()

    var state: ClipBallState = ClipBallState.IDLE
        private set
    var done = 0
        private set
    var total = 0
        private set
    var onClick: (() -> Unit)? = null
    var onDrag: ((Int, Int) -> Unit)? = null
    var onSnap: ((Int, Int) -> Unit)? = null

    private var rotation = 0f
    private var anim: ValueAnimator? = null
    private var widthAnim: ValueAnimator? = null
    private var animWidth = 0
    private var errorFrom = ClipBallState.IDLE
    private var busy = false
    private val reduceMotion: Boolean by lazy {
        try {
            Settings.Global.getFloat(c.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
        } catch (_: Throwable) { false }
    }

    private fun boxW() = if (state == ClipBallState.PLAYING) capsule else ball

    override fun onMeasure(w: Int, h: Int) =
        setMeasuredDimension(if (animWidth > 0) animWidth else boxW(), ball)

    /** R418-b · 圆球↔胶囊形变；减少动态效果时直接跳变，不牺牲可读性。 */
    private fun animateWidth() {
        val target = boxW()
        widthAnim?.cancel()
        if (animWidth <= 0 || reduceMotion) {
            animWidth = target
            requestLayout(); postInvalidate(); return
        }
        widthAnim = ValueAnimator.ofInt(animWidth, target).apply {
            duration = 220L
            interpolator = LinearInterpolator()
            addUpdateListener {
                animWidth = it.animatedValue as Int
                requestLayout(); postInvalidate()
            }
            start()
        }
    }

    fun setState(s: ClipBallState, doneNow: Int = done, totalNow: Int = total) {
        if (state == s && done == doneNow && total == totalNow) return
        state = s; done = doneNow; total = totalNow
        busy = s == ClipBallState.SYNTH
        if (s == ClipBallState.SYNTH && !reduceMotion) startSpin() else stopSpin()
        animateWidth()
        EventLog.ui("CLIP_BALL_STATE", "state=$s done=$done total=$total")
    }

    /** 错误瞬态：记下来源态，2.5 秒后回来源态而不是一律回小喇叭。 */
    fun flashError(from: ClipBallState = state) {
        errorFrom = from
        setState(ClipBallState.ERROR)
    }

    fun restoreFromError() {
        if (state == ClipBallState.ERROR) setState(errorFrom)
    }

    private fun startSpin() {
        if (anim != null) return
        anim = ValueAnimator.ofFloat(0f, 360f).apply {
            duration = 1100L
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener { rotation = it.animatedValue as Float; postInvalidate() }
            start()
        }
    }

    private fun stopSpin() {
        anim?.cancel(); anim = null; rotation = 0f
    }

    override fun onDraw(cv: Canvas) {
        super.onDraw(cv)
        val w = width.toFloat(); val h = height.toFloat()
        fill.color = when (state) {
            ClipBallState.IDLE -> idleColor
            ClipBallState.SYNTH -> synthColor
            ClipBallState.PLAYING -> playingColor
            ClipBallState.ERROR -> errorColor
        }
        cv.drawRoundRect(RectF(0f, 0f, w, h), h / 2, h / 2, fill)

        when (state) {
            ClipBallState.IDLE -> drawSpeaker(cv, w, h)
            ClipBallState.SYNTH -> drawSynth(cv, w, h)
            ClipBallState.PLAYING -> drawPlaying(cv, w, h)
            ClipBallState.ERROR -> {
                label.textSize = 22 * d
                cv.drawText("!", w / 2, h / 2 + 8 * d, label)
                label.textSize = 11 * d
            }
        }
    }

    private fun drawSpeaker(cv: Canvas, w: Float, h: Float) {
        val cx = w / 2; val cy = h / 2
        val p = Path().apply {
            moveTo(cx - 10 * d, cy - 4 * d)
            lineTo(cx - 4 * d, cy - 4 * d)
            lineTo(cx + 2 * d, cy - 10 * d)
            lineTo(cx + 2 * d, cy + 10 * d)
            lineTo(cx - 4 * d, cy + 4 * d)
            lineTo(cx - 10 * d, cy + 4 * d)
            close()
        }
        cv.drawPath(p, white)
        whiteStroke.strokeWidth = 2.4f * d
        cv.drawArc(RectF(cx + 3 * d, cy - 8 * d, cx + 15 * d, cy + 8 * d),
            -55f, 110f, false, whiteStroke)
        cv.drawArc(RectF(cx + 7 * d, cy - 12 * d, cx + 21 * d, cy + 12 * d),
            -50f, 100f, false, whiteStroke)
        whiteStroke.strokeWidth = 3.2f * d
    }

    private fun drawSynth(cv: Canvas, w: Float, h: Float) {
        val cx = w / 2; val cy = h / 2
        val r = 18 * d
        val oval = RectF(cx - r, cy - r, cx + r, cy + r)
        cv.drawArc(oval, 0f, 360f, false, track)
        val pct = if (total > 0) done.toFloat() / total else 0f
        val sweep = if (reduceMotion) 360f * pct else 90f
        val start = if (reduceMotion) -90f else -90f + rotation
        cv.drawArc(oval, start, sweep, false,
            Paint(whiteStroke).apply { strokeWidth = 4f * d })
        if (total > 0) cv.drawText("$done/$total", cx, cy + 4 * d, label)
    }

    private fun drawPlaying(cv: Canvas, w: Float, h: Float) {
        val cx = w / 2 - 6 * d
        cv.drawRoundRect(RectF(cx - 8 * d, h / 2 - 10 * d, cx - 3 * d, h / 2 + 10 * d),
            2 * d, 2 * d, white)
        cv.drawRoundRect(RectF(cx + 3 * d, h / 2 - 10 * d, cx + 8 * d, h / 2 + 10 * d),
            2 * d, 2 * d, white)
        val txt = if (total > 0) "$done/$total" else "播放中"
        cv.drawText(txt, w - 24 * d, h / 2 + 4 * d, label)
    }

    // ── 拖动 + 点击分发（手写 touchSlop，不用 GestureDetector） ──────────
    private var downX = 0f; private var downY = 0f
    private var originX = 0; private var originY = 0
    private var downAt = 0L
    private var moved = false
    private var slop = 0
    var posX = 0; var posY = 0

    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (slop == 0) slop = ViewConfiguration.get(context).scaledTouchSlop
        when (e.action) {
            MotionEvent.ACTION_DOWN -> {
                if (busy) return true   // 合成中吞第二次 DOWN
                downX = e.rawX; downY = e.rawY
                originX = posX; originY = posY
                downAt = System.currentTimeMillis(); moved = false
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                val dx = e.rawX - downX; val dy = e.rawY - downY
                if (!moved && (kotlin.math.abs(dx) > slop || kotlin.math.abs(dy) > slop)) moved = true
                if (moved) onDrag?.invoke(originX + dx.toInt(), originY + dy.toInt())
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (moved) onSnap?.invoke(posX, posY)
                else if (e.action == MotionEvent.ACTION_UP &&
                    System.currentTimeMillis() - downAt <= ViewConfiguration.getTapTimeout() + 200L) {
                    onClick?.invoke()
                }
                return true
            }
        }
        return true
    }

    override fun onDetachedFromWindow() {
        stopSpin()
        widthAnim?.cancel()
        widthAnim = null
        super.onDetachedFromWindow()
    }
}
