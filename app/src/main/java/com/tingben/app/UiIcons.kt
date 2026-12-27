package com.tingben.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** 全站图标：同一套 24 格线性图形，1.8 线宽、圆头圆角。 */
enum class UiIcon {
    MIXER, SETTINGS, SYNTH, MERGE, WAV, M4A, DELETE, PLAY,
    PAUSE, STOP, LISTEN, EXPORT, CANCEL, ALL, AUDIO, TASKS,
    PROGRESS, RESUME, BELL, PALETTE, SHIELD, FOLDER, BROOM, BOOK,
    BACK, FORWARD, DOWN, MORE, PREV, NEXT, QUEUE, PLUS,
    CHECK, ORDER, SHUFFLE, LOOP, TEXT, LOCATE
}

private class Glyph(val d: String, val filled: Boolean = false)

private val GLYPHS: Map<UiIcon, List<Glyph>> = mapOf(
    UiIcon.MIXER to listOf(Glyph("M4 6h8M18 6h2M4 12h2M12 12h8M4 18h9M19 18h1"), Glyph("M12.4 6a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0z"), Glyph("M6.4 12a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0z"), Glyph("M13.4 18a2.6 2.6 0 1 0 5.2 0a2.6 2.6 0 1 0 -5.2 0z")),
    UiIcon.SETTINGS to listOf(Glyph("M19.17 11.29L21.55 12.94L21.19 14.79L18.35 15.39L17.57 16.57L18.09 19.42L16.53 20.47L14.09 18.89L12.71 19.17L11.06 21.55L9.21 21.19L8.61 18.35L7.43 17.57L4.58 18.09L3.53 16.53L5.11 14.09L4.83 12.71L2.45 11.06L2.81 9.21L5.65 8.61L6.43 7.43L5.91 4.58L7.47 3.53L9.91 5.11L11.29 4.83L12.94 2.45L14.79 2.81L15.39 5.65L16.57 6.43L19.42 5.91L20.47 7.47L18.89 9.91z"), Glyph("M9.2 12a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0 -5.6 0z")),
    UiIcon.SYNTH to listOf(Glyph("M3.5 10v4M7.75 6.5v11M12 3.5v17M16.25 7.5v9M20.5 10v4")),
    UiIcon.MERGE to listOf(Glyph("M6 4v3.5c0 3 6 4 6 7.5v5M18 4v3.5c0 3-6 4-6 7.5M8.5 17l3.5 3.5l3.5-3.5")),
    UiIcon.WAV to listOf(Glyph("M13.5 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.5zM13.5 3v5.500h5.500M8.500 14v2M12 12v6M15.500 14v2")),
    UiIcon.M4A to listOf(Glyph("M13.5 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8.5zM13.500 3v5.500h5.500M13.200 16.500V11.500l2.400 1.200"), Glyph("M9.8 16.5a1.7 1.7 0 1 0 3.4 0a1.7 1.7 0 1 0 -3.4 0z")),
    UiIcon.DELETE to listOf(Glyph("M4 7h16M9 7V5.5A1.500 1.500 0 0 1 10.500 4h3A1.500 1.500 0 0 1 15 5.500V7M6 7l.9 12.100a2 2 0 0 0 2 1.900h6.200a2 2 0 0 0 2-1.900L18 7M10 11v6M14 11v6")),
    UiIcon.PLAY to listOf(Glyph("M8 6.2c0-.9 1-1.450 1.750-.950l8.800 5.800a1.130 1.130 0 0 1 0 1.900l-8.800 5.800C9 19.250 8 18.700 8 17.800z", true)),
    UiIcon.PAUSE to listOf(Glyph("M7.500 5h2a.8.8 0 0 1 .8.8v12.400a.8.8 0 0 1-.8.800h-2a.8.8 0 0 1-.800-.800V5.800a.8.8 0 0 1 .800-.800zM14.500 5h2a.8.8 0 0 1 .8.8v12.400a.8.8 0 0 1-.8.800h-2a.8.8 0 0 1-.800-.800V5.800a.8.8 0 0 1 .800-.800z", true)),
    UiIcon.STOP to listOf(Glyph("M8 6h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z", true)),
    UiIcon.LISTEN to listOf(Glyph("M4 17v-5a8 8 0 0 1 16 0v5"), Glyph("M4 14h1.500A2.500 2.500 0 0 1 8 16.500v1A2.500 2.500 0 0 1 5.500 20A1.500 1.500 0 0 1 4 18.500zM20 14h-1.500a2.500 2.500 0 0 0-2.500 2.500v1a2.500 2.500 0 0 0 2.500 2.500a1.500 1.500 0 0 0 1.500-1.500z")),
    UiIcon.EXPORT to listOf(Glyph("M12 15V4M7.500 8.500L12 4l4.500 4.500M5 13v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5")),
    UiIcon.CANCEL to listOf(Glyph("M6.500 6.500l11 11M17.500 6.500l-11 11")),
    UiIcon.ALL to listOf(Glyph("M2.500 12.500l4.500 4.500L16 8M12.500 16l1 1L22 8.500")),
    UiIcon.AUDIO to listOf(Glyph("M9 17.500V6l11-2v11.500"), Glyph("M4.0 17.5a2.5 2.5 0 1 0 5.0 0a2.5 2.5 0 1 0 -5.0 0z"), Glyph("M15.0 15.5a2.5 2.5 0 1 0 5.0 0a2.5 2.5 0 1 0 -5.0 0z")),
    UiIcon.TASKS to listOf(Glyph("M10 6h10M10 12h10M10 18h10M3.500 6l1.200 1.200L7 5M3.500 12l1.200 1.200L7 11M3.500 18l1.200 1.200L7 17")),
    UiIcon.PROGRESS to listOf(Glyph("M3.5 12a8.5 8.5 0 1 0 17.0 0a8.5 8.5 0 1 0 -17.0 0z"), Glyph("M12 7.500V12l3.200 2")),
    UiIcon.RESUME to listOf(Glyph("M5 6.300c0-.900 1-1.400 1.700-.900l8 5.700a1.100 1.100 0 0 1 0 1.800l-8 5.700c-.700.500-1.700 0-1.700-.900z", true), Glyph("M19 5.500v13")),
    UiIcon.BELL to listOf(Glyph("M6.500 10a5.500 5.500 0 0 1 11 0c0 5 2 6.500 2 6.500h-15s2-1.500 2-6.500M10 19.500a2.100 2.100 0 0 0 4 0")),
    UiIcon.PALETTE to listOf(Glyph("M12 3.500a8.500 8.500 0 1 0 0 17c1.300 0 1.900-.800 1.700-1.800c-.300-1.200.500-2.400 1.900-2.400H18a2.500 2.500 0 0 0 2.500-2.500c0-5.700-3.800-10.300-8.500-10.300z"), Glyph("M6.699999999999999 11.5a1.1 1.1 0 1 0 2.2 0a1.1 1.1 0 1 0 -2.2 0z", true), Glyph("M9.4 7.8a1.1 1.1 0 1 0 2.2 0a1.1 1.1 0 1 0 -2.2 0z", true), Glyph("M13.9 8.2a1.1 1.1 0 1 0 2.2 0a1.1 1.1 0 1 0 -2.2 0z", true)),
    UiIcon.SHIELD to listOf(Glyph("M12 3l7.500 2.800V12c0 4.500-3.200 7.600-7.500 9c-4.300-1.400-7.500-4.500-7.500-9V5.800zM8.800 12l2.200 2.200l4.200-4.400")),
    UiIcon.FOLDER to listOf(Glyph("M3.500 7.500a2 2 0 0 1 2-2h3.800l2.200 2.300h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z")),
    UiIcon.BROOM to listOf(Glyph("M19.500 4.500l-6.800 6.800M9.200 10l4.8 4.800l-2.500 4.700c-2.800.900-5.500.300-7.500-.800c1.800-.6 2.800-1.900 2.700-3.900z")),
    UiIcon.BOOK to listOf(Glyph("M12 6.500C10.200 5.100 7.500 4.600 3.500 5v13.500c4-.400 6.700.1 8.500 1.500c1.800-1.400 4.500-1.900 8.500-1.500V5c-4-.400-6.700.1-8.500 1.500zM12 6.500V20")),
    UiIcon.BACK to listOf(Glyph("M14.500 5.500L8 12l6.500 6.500")),
    UiIcon.FORWARD to listOf(Glyph("M9.500 5.500L16 12l-6.500 6.500")),
    UiIcon.DOWN to listOf(Glyph("M5.500 9.500L12 16l6.500-6.500")),
    UiIcon.MORE to listOf(Glyph("M10.4 5.5a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0 -3.2 0z", true), Glyph("M10.4 12a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0 -3.2 0z", true), Glyph("M10.4 18.5a1.6 1.6 0 1 0 3.2 0a1.6 1.6 0 1 0 -3.2 0z", true)),
    UiIcon.PREV to listOf(Glyph("M18 6.3c0-.9-1-1.4-1.7-.9l-8 5.7a1.1 1.1 0 0 0 0 1.8l8 5.7c.7.5 1.7 0 1.7-.9z", true), Glyph("M5.5 5.5v13")),
    UiIcon.NEXT to listOf(Glyph("M6 6.3c0-.9 1-1.4 1.7-.9l8 5.7a1.1 1.1 0 0 1 0 1.8l-8 5.7c-.7.5-1.7 0-1.7-.9z", true), Glyph("M18.5 5.5v13")),
    UiIcon.QUEUE to listOf(Glyph("M4 6h16M4 12h10M4 18h10M17.500 13.500v6l4-3z")),
    UiIcon.PLUS to listOf(Glyph("M12 5v14M5 12h14")),
    UiIcon.CHECK to listOf(Glyph("M5 12.500l4.500 4.500L19 7.500")),
    UiIcon.ORDER to listOf(Glyph("M4 7h11M4 12h11M4 17h7M18 6v12M15.500 15.500L18 18l2.500-2.500")),
    UiIcon.SHUFFLE to listOf(Glyph("M3.500 7h3c4 0 6.500 10 10.500 10h3.500M3.500 17h3c1.500 0 2.800-1.400 4-3.300M13.500 10.300c1.100-1.900 2.400-3.300 3.500-3.300h3.500M18 4.500L20.500 7L18 9.500M18 14.500l2.500 2.500l-2.500 2.500")),
    UiIcon.LOOP to listOf(Glyph("M17 3.500l3 3l-3 3M4 11.500v-1a4 4 0 0 1 4-4h12M7 20.500l-3-3l3-3M20 12.500v1a4 4 0 0 1-4 4H4")),
    UiIcon.LOCATE to listOf(Glyph("M5 12a7 7 0 1 0 14 0a7 7 0 1 0 -14 0z"), Glyph("M9.8 12a2.2 2.2 0 1 0 4.4 0a2.2 2.2 0 1 0 -4.4 0z", true), Glyph("M12 2v3M12 19v3M2 12h3M19 12h3")),
    UiIcon.TEXT to listOf(Glyph("M5 6h14M5 10.500h14M5 15h14M5 19.500h8")),
)

/** 按调用方给的尺寸画图标（尺寸写在 modifier 里）。 */
@Composable
internal fun UiGlyph(which: UiIcon, tint: Color, modifier: Modifier) {
    val paths = remember(which) {
        GLYPHS.getValue(which).map { PathParser().parsePathString(it.d).toPath() to it.filled }
    }
    Canvas(modifier) {
        val k = size.minDimension / 24f
        scale(k, k, pivot = Offset.Zero) {
            val line = Stroke(width = 1.8f, cap = StrokeCap.Round, join = StrokeJoin.Round)
            paths.forEach { (p, filled) ->
                if (filled) drawPath(p, tint) else drawPath(p, tint, style = line)
            }
        }
    }
}

@Composable
internal fun UiIconGlyph(which: UiIcon, tint: Color, glyphSize: Dp = 18.dp) =
    UiGlyph(which, tint, Modifier.size(glyphSize))
