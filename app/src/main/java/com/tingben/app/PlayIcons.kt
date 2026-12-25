package com.tingben.app

import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

// 播放器与通用控件用的图标，全部走同一套图形。
@Composable
internal fun IconPlayPause(playing: Boolean, tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(if (playing) UiIcon.PAUSE else UiIcon.PLAY, tint, modifier)

@Composable
internal fun IconSkip(forward: Boolean, tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(if (forward) UiIcon.NEXT else UiIcon.PREV, tint, modifier)

@Composable
internal fun IconBack(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.BACK, tint, modifier.size(24.dp))

@Composable
internal fun IconClose(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.CANCEL, tint, modifier)

@Composable
internal fun IconChevronDown(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.DOWN, tint, modifier)

@Composable
internal fun IconQueue(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.QUEUE, tint, modifier)

@Composable
internal fun IconResume(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.RESUME, tint, modifier)

@Composable
internal fun IconMusicNote(tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(UiIcon.AUDIO, tint, modifier)

/** 播放模式：0 顺序、1 随机、2 循环。 */
@Composable
internal fun IconMode(ord: Int, tint: Color, modifier: Modifier = Modifier) =
    UiGlyph(when (ord) { 1 -> UiIcon.SHUFFLE; 2 -> UiIcon.LOOP; else -> UiIcon.ORDER },
        tint, modifier)
