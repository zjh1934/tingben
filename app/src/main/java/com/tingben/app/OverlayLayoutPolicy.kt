package com.tingben.app

import android.content.Context
import android.os.Build
import android.view.WindowManager
import kotlin.math.max

/**
 * R419 · 悬浮球坐标的唯一收口：状态栏、挖孔、手势条、横竖屏重算全在这里。
 * 业务代码禁止直接写 screenHeight / 硬编码 24dp、48dp（研究员 A/B 一致结论：
 * 叠加窗拿不到 Activity 的 insets，必须自己算，且 Android 15+ edge-to-edge 后
 * 视觉安全区与 displayMetrics 不再一致）。
 */
object OverlayLayoutPolicy {

    private fun dimen(c: Context, name: String, fallbackDp: Int): Int = try {
        val id = c.resources.getIdentifier(name, "dimen", "android")
        if (id > 0) c.resources.getDimensionPixelSize(id)
        else (fallbackDp * c.resources.displayMetrics.density).toInt()
    } catch (_: Throwable) { (fallbackDp * c.resources.displayMetrics.density).toInt() }

    private fun statusBar(c: Context) = dimen(c, "status_bar_height", 24)
    private fun navBar(c: Context) = dimen(c, "navigation_bar_height", 48)

    /** API 30+ 用 WindowMetrics，旧机回落 displayMetrics；每次调用重算，不缓存首次宽高。 */
    private fun screen(c: Context): Pair<Int, Int> {
        val wm = c.getSystemService(Context.WINDOW_SERVICE) as? WindowManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && wm != null) {
            val b = wm.maximumWindowMetrics.bounds
            return b.width() to b.height()
        }
        val d = c.resources.displayMetrics
        return d.widthPixels to d.heightPixels
    }

    /** 默认落右侧安全区 25% 高度，与悬浮进度球默认 40% 错开，不压顶栏/手势条。 */
    fun default(c: Context, ballPx: Int): Pair<Int, Int> {
        val (w, h) = screen(c)
        val pad = (16 * c.resources.displayMetrics.density).toInt()
        val top = statusBar(c) + pad
        val bottom = navBar(c) + pad
        val x = max(0, w - ballPx - pad)
        val y = (top + (h - top - bottom) * 0.25f).toInt()
        return x to clampY(c, y, ballPx)
    }

    fun clampY(c: Context, y: Int, ballPx: Int): Int {
        val (_, h) = screen(c)
        val pad = (16 * c.resources.displayMetrics.density).toInt()
        val top = statusBar(c) + pad
        val bottom = navBar(c) + pad
        val lo = top
        val hi = max(lo, h - bottom - ballPx)
        return y.coerceIn(lo, hi)
    }

    /** 松手贴左右边，整块留在屏内；y 过一次 clamp，旋转/折叠后不跑进挖孔。 */
    fun snap(c: Context, x: Int, y: Int, ballPx: Int): Pair<Int, Int> {
        val (w, _) = screen(c)
        val pad = (16 * c.resources.displayMetrics.density).toInt()
        val right = max(0, w - ballPx - pad)
        val left = pad
        val tx = if (x + ballPx / 2 < w / 2) left else right
        return tx to clampY(c, y, ballPx)
    }
}
