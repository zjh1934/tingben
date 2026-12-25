package com.tingben.app

import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.*
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 首页的「正在制作」区：有正在做、排队或没做完的书时才出现，
 * 接着做、停下、移出都在这里完成（原来单独的任务页撤掉了）。
 */
@Composable
internal fun WorkPanel(c: Context, refresh: Int, onOpen: (String) -> Unit,
                       onResume: (TaskInfo) -> Unit) {
    val scope = rememberCoroutineScope()
    val st by Producer.state.collectAsState()
    val live by Producer.resume.collectAsState()
    var tick by remember { mutableStateOf(0) }
    var tasks by remember { mutableStateOf(emptyList<TaskInfo>()) }
    var queued by remember { mutableStateOf(emptyList<TaskInfo>()) }
    var done by remember { mutableStateOf(emptyMap<String, Int>()) }
    var paused by remember { mutableStateOf(false) }
    var expanded by rememberSaveable { mutableStateOf(false) }
    var confirmRemove by remember { mutableStateOf<TaskInfo?>(null) }
    LaunchedEffect(st.running) { while (st.running) { delay(2000); tick++ } }
    LaunchedEffect(refresh, tick, st.running) {
        withContext(Dispatchers.IO) {
            val books = BookStore.list(c).map { it.id }.toSet()
            val ts = TaskResume.list(c).filter { it.bookId in books }
            val qs = TaskResume.queue(c).filter { it.bookId in books }
            val real = if (st.running) emptyMap<String, Int>()
                       else ts.associate { it.bookId to TaskResume.realProgress(c, it) }
            val qp = Producer.queueState(c).second
            withContext(Dispatchers.Main) {
                tasks = ts; queued = qs; done = real; paused = qp
            }
        }
    }
    val running = if (!st.running) null
        else live?.let { l -> tasks.find { it.bookId == l.bookId } ?: l }
    val waiting = queued.filter { it.bookId != running?.bookId } +
        tasks.filter { t -> t.phase != "done" && t.bookId != running?.bookId &&
            queued.none { it.bookId == t.bookId } }
    if (running == null && waiting.isEmpty()) return

    val shape = RoundedCornerShape(HiCardRadius)
    Column(Modifier.fillMaxWidth().padding(bottom = 14.dp).clip(shape)
        .background(palette.card).border(1.dp, palette.line, shape)
        .padding(horizontal = 16.dp, vertical = 12.dp)) {
        if (running != null) {
            val total = maxOf(running.total, st.total, 1)
            val frac = st.done.coerceIn(0, total).toFloat() / total
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("正在制作", fontSize = 12.sp, color = palette.primary,
                    fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                Text("${(frac * 100).toInt()}%", fontSize = 12.sp, color = palette.sub)
            }
            Spacer(Modifier.height(2.dp))
            Text("《${running.title}》", fontSize = 16.sp, fontWeight = FontWeight.Bold,
                color = palette.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(8.dp))
            ProgressLine(frac, palette.primary, palette.primarySoft)
            Spacer(Modifier.height(6.dp))
            Text(st.stage.ifBlank { "正在合成" }, fontSize = 12.sp, color = palette.sub,
                maxLines = 2)
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                WorkButton("看进度", palette.primarySoft, palette.primary,
                    Modifier.weight(1f)) { onOpen(running.bookId) }
                WorkButton("停下", palette.warn.copy(alpha = 0.12f), palette.warn,
                    Modifier.weight(1f)) {
                    EventLog.ui("TASK_STOP", "id=${running.bookId.take(8)}")
                    Producer.stop()
                    Toast.makeText(c, "已停下，做好的部分都留着", Toast.LENGTH_SHORT).show()
                    tick++
                }
            }
        }
        if (waiting.isNotEmpty()) {
            if (running != null) {
                Spacer(Modifier.height(12.dp))
                Box(Modifier.fillMaxWidth().height(1.dp).background(palette.line))
                Spacer(Modifier.height(4.dp))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (paused && running == null) "队列已暂停" else "还没做完",
                    fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = palette.text,
                    modifier = Modifier.weight(1f))
                if (paused && running == null && queued.isNotEmpty()) TextButton(onClick = {
                    Producer.resumeQueue(c)?.let { why ->
                        Toast.makeText(c, why, Toast.LENGTH_LONG).show()
                    }
                    tick++
                }) { Text("全部接着做", fontSize = 13.sp) }
            }
            (if (expanded) waiting else waiting.take(2)).forEach { t ->
                val inQueue = queued.any { it.bookId == t.bookId }
                val total = maxOf(t.total, done[t.bookId] ?: 0, 1)
                val pct = (done[t.bookId] ?: 0) * 100 / total
                val why = when {
                    inQueue -> "排队中"
                    t.phase == "reconfirm" -> "需要重新确认"
                    t.phase == "blocked" -> "没能开始"
                    t.phase == "stopped" -> "已停下"
                    else -> "中断了"
                }
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f).clickable { onOpen(t.bookId) }) {
                        Text("《${t.title}》", fontSize = 14.sp, color = palette.text,
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(if (pct > 0) "$why · 做了 $pct%" else why,
                            fontSize = 12.sp, color = palette.sub)
                    }
                    if (!inQueue) TextButton(onClick = {
                        if (t.phase == "reconfirm") onOpen(t.bookId) else onResume(t)
                    }) { Text("接着做", fontSize = 13.sp, fontWeight = FontWeight.SemiBold) }
                    IconButton(onClick = {
                        if (inQueue) scope.launch(Dispatchers.IO) {
                            TaskResume.dequeue(c, t.bookId)
                            withContext(Dispatchers.Main) { tick++ }
                        } else confirmRemove = t
                    }) { UiIconGlyph(UiIcon.CANCEL, palette.sub, 16.dp) }
                }
            }
            if (waiting.size > 2) TextButton(onClick = { expanded = !expanded }) {
                Text(if (expanded) "收起" else "还有 ${waiting.size - 2} 本", fontSize = 13.sp)
            }
        }
    }
    confirmRemove?.let { t ->
        AlertDialog(
            onDismissRequest = { confirmRemove = null },
            title = { Text("不做《${t.title}》了？") },
            text = { Text("只移除这条没做完的记录。做好的音频和书都留着。") },
            confirmButton = {
                TextButton(onClick = {
                    EventLog.ui("TASK_DELETE", "id=${t.bookId.take(8)}")
                    scope.launch(Dispatchers.IO) {
                        TaskResume.remove(c, t.bookId)
                        TaskResume.dequeue(c, t.bookId)
                        withContext(Dispatchers.Main) { confirmRemove = null; tick++ }
                    }
                }) { Text("移除", color = palette.warn) }
            },
            dismissButton = { TextButton(onClick = { confirmRemove = null }) { Text("取消") } }
        )
    }
}

@Composable
private fun WorkButton(label: String, bg: Color, fg: Color, mod: Modifier, onClick: () -> Unit) {
    Box(mod.height(42.dp).clip(RoundedCornerShape(14.dp)).background(bg).clickable { onClick() },
        contentAlignment = Alignment.Center) {
        Text(label, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = fg)
    }
}
