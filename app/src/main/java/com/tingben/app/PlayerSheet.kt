package com.tingben.app

import androidx.compose.ui.draw.shadow
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.PlayQueue
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive

private fun mmss(ms: Long): String {
    val s = (ms / 1000L).coerceAtLeast(0L)
    return "%02d:%02d".format(s / 60, s % 60)
}

/** 模式按钮只写两个字，点一下切到下一态：顺序 → 随机 → 循环 → 顺序。 */
private fun modeLabel(ord: Int): String = when (ord) {
    1 -> "随机"
    2 -> "循环"
    else -> "顺序"
}

/** R319 · 队列里一条就是「一份音频」：章音频，或首页粘贴合成的一段。
 *  不再叫「第 N 段」——段是内部小块，不该露给用户。 */

private fun chromeAlpha(pull: Float): Float = (1f - pull * 1.6f).coerceIn(0f, 1f)

/**
 * R133 · 统一播放器页：点底部常驻条展开，通知栏点进来也展开。
 * 用全屏浮层实现，不新增 Screen 枚举值 —— 它不是「另一页」，是同一份播放状态的展开视图。
 * 全部播放控制共用 PlayQueue.state 这一个真值源，通知栏、常驻条、这里三处永远同步。
 *
 * R303 · 跟手：整页位移由外层按拖拽量实时给，拖动中每帧跟手，松手才补回弹/滑出动画。
 * 下滑手势挂在整页 Column 上，子控件（列表滚动 / 进度条）先消费事件，不抢它们的手势。
 * 砍掉睡眠定时与 ±15/30s 跳转；快进快退的位置换成播放模式三态按钮。
 * 列表曾从顶栏挪到右下角；R357 已归位顶栏、带真实条数，浮胶囊撤掉。
 *
 * R319 · 下滑收起时进度/倍速/控制/列表胶囊先淡出，半收起态只剩封面与标题，
 * 不再整层平移叠成一团；列表展开时控制行压成细条。
 *
 * R332 · pullFraction 只认「从展开态往下拉收起」这一路，点开 / 上扒进入时恒 0：
 * 展开过程控件全程可见，不再先漏一片透明再突然全亮。顶部补一条收起把手，
 * 与常驻条顶部那条上扒把手同款、方向各异，两态不再抢同一块位置。
 *
 * R357 · 按真机截图重设计：大封面缩成 88dp 并和标题 / 状态 / 来源收进一张卡，
 * 撤掉顶栏「正在听」废话与右下角浮胶囊（队列入口归位顶栏、带真实条数），
 * 进度条换细轨实心 thumb 且右侧写总时长，五个大圆倍速换成等宽小 chip，
 * 播放模式与倍速并成一条工具条，主控制行只留上一首 / 播放 / 下一首。
 * 全部播放能力、上扒跟手、下滑淡出、列表展开压细条、通知回跳一条没删。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun PlayerSheet(
    c: Context, bookId: String?, onClose: () -> Unit, onGoBook: (String) -> Unit,
    onPullDown: (Float) -> Unit = {},
    onPullSettle: () -> Unit = {},
    pullFraction: Float = 0f
) {
    val st by PlayQueue.state.collectAsState()
    val modeOrd by PlayQueue.modeState.collectAsState()
    BackHandler(enabled = true) { onClose() }
    LaunchedEffect(st.preview) { if (st.preview) onClose() }

    LaunchedEffect(st.isPlaying) {
        if (!st.isPlaying) return@LaunchedEffect
        while (isActive) {
            PlayQueue.tick()
            delay(300L)
        }
    }

    // R303 · 列表就是当前播放队列本身，不再按 bookId 另扫一遍整本书的成品。
    // 在首页听片段、进某本书听章，这里自动跟着切，无需要用户再选一次书。
    val list = remember(st.queueId) {
        PlayQueue.snapshot().mapIndexed { i, t -> i to t }
    }
    var showList by remember { mutableStateOf(false) }
    val dur = st.durationMs
    val frac = if (dur > 0) (st.positionMs.toFloat() / dur.toFloat()).coerceIn(0f, 1f) else 0f
    val chrome = chromeAlpha(pullFraction)
    // R332 · 下拉收起时把手一直可见，拖起来变色变长；这层不跟着 chrome 淡出。
    var dragging by remember { mutableStateOf(false) }
    // R319 · 列表展开时主控制行让位，不再占掉半屏。

    Column(Modifier.fillMaxSize().background(palette.bg)
        .tbContentInsets()
        .pointerInput(Unit) {
            var acc = 0f
            detectVerticalDragGestures(
                onDragStart = { acc = 0f; dragging = true },
                onDragEnd = { dragging = false; onPullSettle() },
                onDragCancel = { dragging = false; onPullSettle() },
                onVerticalDrag = { _, dy ->
                    acc = (acc + dy).coerceAtLeast(0f)
                    onPullDown(acc)
                }
            )
        }) {
        Box(Modifier.fillMaxWidth().height(18.dp), contentAlignment = Alignment.Center) {
            Box(Modifier.width(if (dragging) 48.dp else 36.dp).height(4.dp)
                .background(if (dragging) palette.primary else palette.line,
                    RoundedCornerShape(50)))
        }
        Row(Modifier.fillMaxWidth().alpha(chrome).padding(horizontal = 8.dp),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose) {
                IconChevronDown(palette.text, Modifier.size(24.dp))
            }
            Text(if (showList) "播放列表" else "正在播放", fontSize = 14.sp,
                fontWeight = FontWeight.SemiBold, color = palette.sub,
                textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
            TextButton(onClick = { PlayQueue.release(); onClose() }) {
                Text("停止", fontSize = 14.sp, color = palette.sub)
            }
        }

        if (showList) {
            LazyColumn(Modifier.weight(1f).fillMaxWidth().alpha(chrome),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                items(list) { (idx, t) ->
                    val on = idx == st.index
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                        .background(if (on) palette.primarySoft else palette.card)
                        .clickable {
                            EventLog.ui("PLAYER_PICK", "i=$idx")
                            val q = st.queueId
                            PlayQueue.playFrom(list.indexOfFirst { it.first == idx }, id = q)
                            showList = false
                        }
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text("${idx + 1}", fontSize = 13.sp, fontWeight = FontWeight.Bold,
                            color = if (on) palette.primary else palette.sub,
                            modifier = Modifier.width(34.dp))
                        Text(t.label, fontSize = 14.sp, maxLines = 1,
                            fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                            color = if (on) palette.primary else palette.text,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                    }
                }
            }
        } else {
            Column(Modifier.weight(1f).fillMaxWidth().alpha(chrome),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center) {
                TrackCover(st.label, 230.dp)
                Spacer(Modifier.height(30.dp))
                Text(st.label.substringAfter(" · ").ifBlank { "没有在播放" },
                    fontFamily = BrandFont, fontSize = 22.sp, fontWeight = FontWeight.Bold,
                    color = palette.text, textAlign = TextAlign.Center, maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 32.dp))
                Spacer(Modifier.height(8.dp))
                val book = st.label.substringBefore(" · ", "")
                Text(listOfNotNull(book.ifBlank { null },
                        if (st.index >= 0) "${st.index + 1} / ${list.size}" else null)
                        .joinToString("  ·  "),
                    fontSize = 14.sp, color = palette.sub)
            }
        }

        Column(Modifier.fillMaxWidth().alpha(chrome).padding(horizontal = 24.dp)) {
            Slider(
                value = frac,
                onValueChange = { if (dur > 0) PlayQueue.seekTo((it * dur).toLong()) },
                modifier = Modifier.fillMaxWidth(),
                colors = SliderDefaults.colors(
                    thumbColor = palette.primary,
                    activeTrackColor = palette.primary,
                    inactiveTrackColor = palette.line)
            )
            Row(Modifier.fillMaxWidth()) {
                Text(mmss(st.positionMs), fontSize = 12.sp, color = palette.sub)
                Spacer(Modifier.weight(1f))
                Text(mmss(dur), fontSize = 12.sp, color = palette.sub)
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween) {
                IconButton(onClick = {
                    PlayQueue.cycleMode()
                    EventLog.ui("PLAYER_MODE", "from=$modeOrd")
                }, modifier = Modifier.size(52.dp)
                    .semantics { contentDescription = modeLabel(modeOrd) }) {
                    IconMode(modeOrd, palette.text, Modifier.size(24.dp))
                }
                IconButton(onClick = { PlayQueue.previous() },
                    modifier = Modifier.size(52.dp)) {
                    IconSkip(false, palette.text, Modifier.size(28.dp))
                }
                IconButton(onClick = { PlayQueue.toggle() },
                    modifier = Modifier.size(74.dp)
                        .shadow(10.dp, RoundedCornerShape(50))
                        .background(palette.primary, RoundedCornerShape(50))) {
                    IconPlayPause(st.isPlaying, palette.onPrimary, Modifier.size(32.dp))
                }
                IconButton(onClick = { PlayQueue.next() }, modifier = Modifier.size(52.dp)) {
                    IconSkip(true, palette.text, Modifier.size(28.dp))
                }
                Box {
                    var speedOpen by remember { mutableStateOf(false) }
                    Box(Modifier.size(52.dp).clip(RoundedCornerShape(50))
                        .clickable { speedOpen = true },
                        contentAlignment = Alignment.Center) {
                        Text(PlayQueue.speedLabel(st.speed), fontSize = 14.sp,
                            fontWeight = FontWeight.Bold, color = palette.text)
                    }
                    DropdownMenu(expanded = speedOpen, onDismissRequest = { speedOpen = false }) {
                        PlayQueue.SPEED_STEPS.forEach { v ->
                            val on = kotlin.math.abs(st.speed - v) < 0.01f
                            DropdownMenuItem(
                                text = { Text(PlayQueue.speedLabel(v),
                                    fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                                    color = if (on) palette.primary else palette.text) },
                                onClick = {
                                    speedOpen = false
                                    PlayQueue.setSpeed(v)
                                    EventLog.ui("PLAYER_SPEED", "v=$v")
                                })
                        }
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
            TextButton(onClick = { showList = !showList },
                modifier = Modifier.align(Alignment.CenterHorizontally)) {
                IconQueue(palette.primary, Modifier.size(18.dp))
                Spacer(Modifier.width(6.dp))
                Text(if (showList) "收起列表" else "播放列表 ${list.size}", fontSize = 14.sp)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

/** 书里的章节用书的封面，其他声音用品牌标记。 */
@Composable
internal fun TrackCover(label: String, size: Dp) {
    val book = label.substringBefore(" · ", "")
    if (book.isNotBlank()) {
        BookCover(book, Modifier.size(width = size * 0.75f, height = size),
            (size.value * 0.3f).sp)
    } else {
        BrandMark(size * 0.8f)
    }
}
