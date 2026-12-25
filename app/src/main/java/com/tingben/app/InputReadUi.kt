package com.tingben.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import android.content.Context
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.*
import com.tingben.app.diag.EventLog
import com.tingben.app.engine.NativeEngine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File

// @ui-part: InputReadUi
/**
 * R276 · 首页是「贴一段 → 点合成 → 等几分钟 → 产物进下方留白列表」，
 * 不是「粘上就响」，也不建书。片段单独一层目录、走主播放条，
 * 可对它们勾选 / 长按菜单 / 删除 / 导出 / 按当前调音台重做。
 * asHome=false（外部分享进来的输入朗读页）仍可建书，能力不删。
 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun InputReadScreen(c: Context, onBack: () -> Unit, onAdded: (String) -> Unit,
                            asHome: Boolean = false,
                            importingBook: Boolean = false,
                            modelMissing: Int = 0,
                            onModels: () -> Unit = {},
                            // R230 · 调音/任务上移系统顶栏、悬浮开关收回设置页，
                            // 首页内容区不再单独占一排按钮。
                           ) {
    val clipboard = androidx.compose.ui.platform.LocalClipboardManager.current
    val inputScope = rememberCoroutineScope()
    var text by rememberSaveable { mutableStateOf("") }
    // R176 · 建书是异步落盘，连点会重复触发；成功后清空输入框。
    var adding by rememberSaveable { mutableStateOf(false) }
    // R276 · 在跑的合成条数；离开页面时据此取消 native，别让它闷头合成。
    var busy by rememberSaveable { mutableStateOf(0) }
    val listenScope = rememberCoroutineScope()
    val synthMutex = remember { Mutex() }
    // R301 · 连点「合成这段」时浮窗按整批进度走（0/4→1/4→…→4/4），
    // 不再每条各自 0/1→1/1 互相覆盖、也不每条都重新 addView。
    // 用 remember 而非 rememberSaveable：页面重建时队列也没了，归零最稳。
    var clipBatchDone by remember { mutableStateOf(0) }
    var clipBatchTotal by remember { mutableStateOf(0) }
    DisposableEffect(Unit) { onDispose {
        if (busy > 0) { try { NativeEngine.nativeCancel() } catch (_: Throwable) { } }
    } }

    // R276 · 首页片段列表与它的多选态
    var clips by remember { mutableStateOf(emptyList<ClipLibrary.Item>()) }
    var selected by remember { mutableStateOf(emptySet<String>()) }
    var menuFor by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { clips = ClipLibrary.list(c) }
    fun refresh() { clips = ClipLibrary.list(c) }

    // R313 · 第一类（主页 01–05）：已经有片段、又没在写新的一段时，
    // 0.26 屏高的输入卡收成一行，把空间还给片段列表；点一行或直接粘贴就展开。
    // 正在合成 / 已经打了字 / 列表还空着，一律保持完整输入卡，能力一条不删。
    var inputForceExpand by rememberSaveable { mutableStateOf(false) }
    val fullInput = !asHome || clips.isEmpty() || text.isNotEmpty() || busy > 0 || inputForceExpand

    // 单条另存：用系统保存界面自选位置；批量导出走设置里记住的目录树。
    var pendingSave by remember { mutableStateOf<ClipLibrary.Item?>(null) }
    val saveOne = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/wav")) { uri ->
        val it = pendingSave
        pendingSave = null
        if (uri != null && it != null) {
            listenScope.launch {
                val ok = withContext(Dispatchers.IO) { AudioOps.copyTo(c, it.audio, uri) }
                Toast.makeText(c, if (ok) "已另存" else "另存失败", Toast.LENGTH_SHORT).show()
            }
        }
    }

    /** 点播：片段队列就是播放器列表；进书听时 ChapterHub 会换成该书的章队列。 */
    fun playClip(item: ClipLibrary.Item) {
        val all = clips.filter { it.isDone }
        val i = all.indexOfFirst { it.id == item.id }
        if (i < 0) return
        // R419 · 悬浮朗读球的长文本是多块顺序播；老条目仍是单文件。
        // flatMap 展开后按下标重算起点，点哪条就从它的第一块起。
        val tracks = all.flatMap { it0 ->
            val fs = it0.playableFiles().ifEmpty { listOf(it0.audio) }
            fs.mapIndexed { idx, f ->
                Track(f, it0.name + if (fs.size > 1) " · " + (idx + 1) + "/" + fs.size else "",
                    id = "clip:${it0.id}:$idx")
            }
        }
        var start = 0
        for (k in 0 until i) start += all[k].playableFiles().ifEmpty { listOf(all[k].audio) }.size
        PlayQueue.setTracks(tracks, "clip")
        PlayQueue.playFrom(start)
    }

    fun dropClips(ids: Set<String>) {
        ClipLibrary.remove(c, ids)
        if (PlayQueue.state.value.queueId == "clip") PlayQueue.release()
        selected = selected - ids
        menuFor = null
        refresh()
    }

    /**
     * 合成一条：Mutex 串行，不打断正在跑的那段；redo 时先写 .redo.wav，
     * 成功再覆盖正式文件，失败保留旧音频（不把能听的弄丢）。
     */
    fun synth(item: ClipLibrary.Item, snapshot: String, redo: Boolean): Job =
        listenScope.launch {
            busy++
            clipBatchTotal++
            OverlayProgress.update(c, "", "合成中", clipBatchDone, clipBatchTotal,
                -1f, OverlaySource.CLIP)
            synthMutex.withLock {
                val tmp = if (redo) ClipLibrary.redoFile(c, item.id) else item.audio
                // R401 · 整本制作 / 远端合成一句时让路，不并发进 NativeEngine。
                // 不提前 return：busy-- 与 UI 收尾必须照走，否则计数会卡住。
                val res: Result<String> = if (
                    !SynthArbiter.awaitAndAcquire(SynthArbiter.OWNER_CLIP)) {
                    withContext(Dispatchers.Main) {
                        Toast.makeText(c, SynthArbiter.busyLabel() + "，稍后再合成",
                            Toast.LENGTH_SHORT).show()
                    }
                    Result.failure(IllegalStateException("本机正忙，稍后再合成"))
                } else try {
                    withContext(Dispatchers.IO) {
                        runCatching {
                            ClipSynth.synthesize(c, snapshot, "clip_listen.wav", "首页片段",
                                outFile = tmp)
                        }
                    }
                } finally {
                    SynthArbiter.release(SynthArbiter.OWNER_CLIP)
                }
                withContext(Dispatchers.Main) {
                    val path = res.getOrNull()
                    var ok = path != null
                    if (ok && redo) {
                        ok = try {
                            tmp.copyTo(item.audio, overwrite = true); true
                        } catch (_: Throwable) { false }
                        try { tmp.delete() } catch (_: Throwable) { }
                    }
                    val reason = if (ok) "" else ClipLibrary.reasonOf(res.exceptionOrNull())
                    if (!ok) ClipLibrary.setFailReason(c, item.id, reason)
                    ClipLibrary.finish(c, item.id, ok)
                    clipBatchDone++
                    val last = busy == 1
                    if (ok) {
                        OverlayProgress.update(c, "", if (last) "完成" else "合成中",
                            clipBatchDone, clipBatchTotal, -1f, OverlaySource.CLIP)
                        EventLog.ui("CLIP_LISTEN", "chars=${snapshot.length}")
                        if (last) listenScope.launch {
                            delay(1200)
                            // R301 · 这 1.2 秒里又点了一条就别收：新条自己会排收尾
                            if (busy == 0) {
                                OverlayProgress.hide(c, OverlaySource.CLIP)
                                clipBatchDone = 0
                                clipBatchTotal = 0
                            }
                        }
                    } else {
                        if (last) OverlayProgress.hide(c, OverlaySource.CLIP)
                        else OverlayProgress.update(c, "", "合成中",
                            clipBatchDone, clipBatchTotal, -1f, OverlaySource.CLIP)
                        EventLog.log(EventLog.Kind.ENGINE, "CLIP_LISTEN_FAIL", "id=${item.id.take(6)}")
                        Toast.makeText(c,
                            "没合成出来：${ClipLibrary.reasonText(reason)}，可以长按这条重做",
                            Toast.LENGTH_LONG).show()
                        if (last) { clipBatchDone = 0; clipBatchTotal = 0 }
                    }
                    refresh()
                    busy--
                }
            }
        }

    fun redoOne(item: ClipLibrary.Item) {
        val t = ClipLibrary.text(c, item.id)
        if (t.isBlank()) {
            Toast.makeText(c, "这条的原文不在了，没法重做", Toast.LENGTH_SHORT).show()
            return
        }
        ClipLibrary.markRunning(c, item.id)
        refresh()
        synth(item, t, true)
    }

    // 菜单 / 多选态各自单独消费返回键，菜单优先（R255 互斥口径）
    BackHandler(enabled = menuFor != null) { menuFor = null }
    BackHandler(enabled = selected.isNotEmpty() && menuFor == null) { selected = emptySet() }

    Column(Modifier.fillMaxSize().background(Bg).padding(horizontal = HiPagePad)) {
        Spacer(Modifier.height(8.dp))
        if (importingBook) {
            Text("正在后台导入一本书…", fontSize = 12.sp, color = Sub,
                modifier = Modifier.padding(bottom = 8.dp))
        }
        if (modelMissing > 0) {
            Row(verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.fillMaxWidth()
                    .clip(RoundedCornerShape(HiChipRadius))
                    .background(Warn.copy(alpha = 0.10f))
                    .clickable { onModels() }
                    .padding(horizontal = 14.dp, vertical = 12.dp)) {
                Column(Modifier.weight(1f)) {
                    Text("还差 $modelMissing 份声音模型", fontSize = 14.sp,
                        fontWeight = FontWeight.SemiBold, color = Warn)
                    Text("导入后才能合成", fontSize = HiCaptionSp, color = Sub)
                }
                Text("去导入 ›", fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
                    color = Warn)
            }
            Spacer(Modifier.height(10.dp))
        }
        if (!asHome) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(44.dp).clickable { onBack() },
                    contentAlignment = Alignment.Center) {
                    IconBack(palette.text)
                }
                Text("输入朗读", style = MaterialTheme.typography.titleLarge,
                    color = palette.text)
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onBack) { Text("关闭", fontSize = 13.sp, color = Sub) }
            }
            Spacer(Modifier.height(12.dp))
        }
        if (asHome && fullInput) {
            Text("想听点什么？", fontFamily = BrandFont, fontSize = 26.sp,
                fontWeight = FontWeight.Bold, color = palette.text,
                modifier = Modifier.padding(top = 6.dp, bottom = 14.dp))
        }
        val paste: () -> Unit = {
            val got = clipboard.getText()?.text ?: ""
            if (got.isNotBlank()) { text = got; inputForceExpand = true }
            else Toast.makeText(c, "剪贴板里没有文字", Toast.LENGTH_SHORT).show()
        }
        if (fullInput) {
            val shape = RoundedCornerShape(HiCardRadius)
            Column(Modifier.fillMaxWidth().height(230.dp).clip(shape)
                .background(palette.card).border(1.dp, Line, shape)) {
                BasicTextField(
                    value = text, onValueChange = { text = it },
                    modifier = Modifier.fillMaxWidth().weight(1f)
                        .padding(start = 18.dp, end = 18.dp, top = 16.dp),
                    textStyle = TextStyle(fontSize = 16.sp, color = palette.text,
                        lineHeight = 26.sp),
                    cursorBrush = SolidColor(palette.primary),
                    decorationBox = { inner ->
                        Box(Modifier.fillMaxSize()) {
                            if (text.isEmpty()) Text("粘贴或输入要念的文字",
                                fontSize = 16.sp, color = Sub.copy(alpha = 0.75f))
                            inner()
                        }
                    }
                )
                Row(Modifier.fillMaxWidth().padding(start = 18.dp, end = 10.dp, bottom = 8.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text("${text.length} 字", fontSize = HiCaptionSp, color = Sub)
                    Spacer(Modifier.weight(1f))
                    if (text.isNotEmpty()) SoftPill("清空") { text = "" }
                    Spacer(Modifier.width(8.dp))
                    SoftPill("粘贴", paste)
                }
            }
        } else {
            val shape = RoundedCornerShape(HiCardRadius)
            Row(Modifier.fillMaxWidth().height(64.dp)
                .clip(shape)
                .background(palette.card)
                .border(1.dp, Line, shape)
                .clickable { inputForceExpand = true }
                .padding(start = 18.dp, end = 10.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text("写点什么，念给你听", fontSize = 15.sp, color = Sub,
                    modifier = Modifier.weight(1f))
                SoftPill("粘贴", paste)
            }
        }
        Spacer(Modifier.height(12.dp))
        if (fullInput) {
            if (asHome) {
                Button(enabled = text.isNotBlank(), onClick = {
                    if (text.isBlank()) {
                        Toast.makeText(c, "先放点文字进来", Toast.LENGTH_SHORT).show()
                        return@Button
                    }
                    if (text.length > ClipSynth.MAX_CHARS) {
                        Toast.makeText(c,
                            "这段 ${text.length} 字太长，最多 ${ClipSynth.MAX_CHARS} 字，先少粘一点",
                            Toast.LENGTH_LONG).show()
                        return@Button
                    }
                    val recentSame = clips.any { old ->
                        System.currentTimeMillis() - old.createdAt < 60_000L &&
                            old.chars == text.length &&
                            ClipLibrary.text(c, old.id) == text
                    }
                    if (recentSame) {
                        Toast.makeText(c, "这段刚合成过，已在列表里",
                            Toast.LENGTH_SHORT).show()
                        return@Button
                    }
                    val snapshot = text
                    val item = ClipLibrary.create(c, snapshot)
                    refresh()
                    synth(item, snapshot, false)
                },
                    modifier = Modifier.fillMaxWidth().height(54.dp),
                    shape = RoundedCornerShape(16.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Primary, contentColor = palette.onPrimary,
                        disabledContainerColor = palette.primarySoft,
                        disabledContentColor = Sub)
                ) {
                    UiIconGlyph(UiIcon.PLAY,
                        if (text.isNotBlank()) palette.onPrimary else palette.sub, 16.dp)
                    Spacer(Modifier.width(8.dp))
                    Text(if (busy > 0) "再合成一段" else "合成朗读",
                        fontSize = 16.sp, fontWeight = FontWeight.Bold)
                }
            } else {
                Button(enabled = !adding, onClick = {
                    if (text.isBlank()) {
                        Toast.makeText(c, "先放点文字进来", Toast.LENGTH_SHORT).show()
                    } else if (!adding) {
                        adding = true
                        val snapshot = text
                        inputScope.launch {
                            val res = withContext(Dispatchers.IO) {
                                runCatching {
                                    BookStore.add(c, autoBookTitle(snapshot, "粘贴的文字"),
                                        snapshot, "input")
                                }
                            }
                            val err = res.exceptionOrNull()
                            if (err != null) {
                                Toast.makeText(c, err.message ?: "书加不进来",
                                    Toast.LENGTH_LONG).show()
                            } else {
                                text = ""   // 失败时正文原样留着，不丢用户输入
                                val added = res.getOrNull()
                                if (added != null) {
                                    onAdded(added.id)
                                    Toast.makeText(c, "书加好了", Toast.LENGTH_SHORT).show()
                                } else {
                                    Toast.makeText(c, "这段已经导入过了",
                                        Toast.LENGTH_SHORT).show()
                                }
                            }
                            adding = false
                        }
                    }
                },
                    modifier = Modifier.fillMaxWidth().height(54.dp),
                    shape = RoundedCornerShape(16.dp)
                ) { Text(if (adding) "正在加…" else "建书", fontSize = 16.sp,
                    fontWeight = FontWeight.Bold) }
            }
        }
        if (asHome) {
            Spacer(Modifier.height(22.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("最近合成", style = MaterialTheme.typography.titleMedium,
                    color = palette.text)
                Spacer(Modifier.weight(1f))
                if (busy > 0) Text("还有 $busy 段在合成", fontSize = 12.sp, color = Warn)
            }
            Spacer(Modifier.height(10.dp))
            Box(Modifier.weight(1f)) {
                if (clips.isEmpty()) {
                    Column(Modifier.fillMaxWidth().padding(top = 28.dp),
                        horizontalAlignment = Alignment.CenterHorizontally) {
                        Box(Modifier.size(64.dp).background(palette.primarySoft, CircleShape),
                            contentAlignment = Alignment.Center) {
                            UiIconGlyph(UiIcon.LISTEN, palette.primary, 28.dp)
                        }
                        Spacer(Modifier.height(12.dp))
                        Text("合成好的声音会放在这里", fontSize = 13.sp, color = Sub)
                    }
                } else {
                    LazyColumn(
                        Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        contentPadding = PaddingValues(bottom = 12.dp)
                    ) {
                        items(clips, key = { it.id }) { item ->
                            ClipRow(
                                item = item,
                                selecting = selected.isNotEmpty(),
                                checked = item.id in selected,
                                menuExpanded = menuFor == item.id,
                                onToggle = {
                                    selected = if (item.id in selected) selected - item.id
                                               else selected + item.id
                                },
                                onMenu = { menuFor = item.id },
                                onDismissMenu = { menuFor = null },
                                onPlay = { playClip(item) },
                                onExport = {
                                    menuFor = null
                                    if (item.isDone) {
                                        pendingSave = item
                                        saveOne.launch(item.exportName)
                                    } else Toast.makeText(c, "还没合成好", Toast.LENGTH_SHORT).show()
                                },
                                onRedo = { menuFor = null; redoOne(item) },
                                onDelete = { menuFor = null; dropClips(setOf(item.id)) }
                            )
                        }
                    }
                }
            }
            if (selected.isNotEmpty() && menuFor == null) {
                MultiSelectBar(
                    count = selected.size,
                    onSelectAll = { selected = clips.map { it.id }.toSet() },
                    onCancel = { selected = emptySet() }
                ) {
                    val chosen = clips.filter { it.id in selected }
                    IconChip("删除", UiIcon.DELETE, danger = true,
                        onClick = { dropClips(selected) },
                        modifier = Modifier.weight(1f))
                    IconChip("重做", UiIcon.SYNTH, modifier = Modifier.weight(1f),
                        onClick = {
                        chosen.filter { !it.isRunning }.forEach { redoOne(it) }
                        selected = emptySet()
                    })
                    IconChip("导出", UiIcon.EXPORT, modifier = Modifier.weight(1f),
                        onClick = {
                        val ready = chosen.filter { it.isDone }
                        if (ready.isEmpty()) {
                            Toast.makeText(c, "选中的都还没合成好", Toast.LENGTH_SHORT).show()
                        } else {
                            listenScope.launch {
                                val (ok, skip, why) = withContext(Dispatchers.IO) {
                                    ClipLibrary.exportTo(c, AudioExport.treeUri(c), ready)
                                }
                                Toast.makeText(c,
                                    if (why.isNotBlank()) why
                                    else "已导出 $ok 个，跳过 $skip 个",
                                    Toast.LENGTH_LONG).show()
                            }
                        }
                        selected = emptySet()
                    })
                }
            }
        }
    }
}

/** 输入框里的小胶囊按钮。 */
@Composable
private fun SoftPill(label: String, onClick: () -> Unit) {
    Box(Modifier.height(36.dp).clip(CircleShape)
        .background(palette.primarySoft)
        .clickable { onClick() }
        .padding(horizontal = 16.dp),
        contentAlignment = Alignment.Center) {
        Text(label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Primary)
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun ClipRow(
    item: ClipLibrary.Item,
    selecting: Boolean,
    checked: Boolean,
    menuExpanded: Boolean,
    onToggle: () -> Unit,
    onMenu: () -> Unit,
    onDismissMenu: () -> Unit,
    onPlay: () -> Unit,
    onExport: () -> Unit,
    onRedo: () -> Unit,
    onDelete: () -> Unit
) {
    val state = when {
        item.isRunning -> "合成中"
        item.isDone -> "${item.chars} 字 · 点一下播放"
        item.reason.isNotBlank() -> "失败 · ${ClipLibrary.reasonText(item.reason)} · 可重做"
        else -> "失败 · 可重做"
    }
    val shape = RoundedCornerShape(16.dp)
    Row(
        Modifier.fillMaxWidth().heightIn(min = 68.dp)
            .clip(shape)
            .background(if (checked) palette.primarySoft else palette.card)
            .border(1.dp, if (checked) palette.primary else Line, shape)
            .combinedClickable(onClick = {
                when {
                    selecting -> onToggle()
                    item.isDone -> onPlay()
                    !item.isRunning -> onRedo()   // 失败态点整行就重做
                }
            }, onLongClick = onMenu)
            .padding(start = 12.dp, end = 4.dp, top = 10.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(42.dp), contentAlignment = Alignment.Center) {
            when {
                selecting -> SelectBox(checked, modifier = Modifier.size(24.dp))
                item.isRunning -> CircularProgressIndicator(
                    modifier = Modifier.size(24.dp), strokeWidth = 2.dp, color = Warn)
                item.isDone -> Box(Modifier.fillMaxSize()
                    .background(palette.primarySoft, CircleShape),
                    contentAlignment = Alignment.Center) {
                    UiIconGlyph(UiIcon.PLAY, palette.primary, glyphSize = 16.dp)
                }
                else -> Box(Modifier.fillMaxSize()
                    .background(palette.warn.copy(alpha = 0.12f), CircleShape),
                    contentAlignment = Alignment.Center) {
                    Text("!", fontSize = 18.sp, fontWeight = FontWeight.Bold, color = palette.warn)
                }
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(item.name, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                color = palette.text, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(3.dp))
            Text(state, fontSize = 12.sp, maxLines = 2,
                color = if (item.isDone) palette.sub else palette.warn)
        }
        Box {
            IconButton(onClick = onMenu) {
                Canvas(Modifier.size(18.dp).semantics { contentDescription = "更多操作" }) {
                    for (i in 0..2) drawCircle(palette.sub, radius = size.width * 0.09f,
                        center = Offset(size.width / 2f, size.height * (0.2f + 0.3f * i)))
                }
            }
            DropdownMenu(expanded = menuExpanded, onDismissRequest = onDismissMenu) {
                DropdownMenuItem(text = { Text("多选", fontSize = 14.sp) },
                    onClick = { onDismissMenu(); onToggle() })
                if (item.isDone) {
                    DropdownMenuItem(text = { Text("播放", fontSize = 14.sp) },
                        onClick = { onDismissMenu(); onPlay() })
                    DropdownMenuItem(text = { Text("导出", fontSize = 14.sp) },
                        onClick = onExport)
                }
                DropdownMenuItem(text = { Text("重做", fontSize = 14.sp) }, onClick = onRedo)
                DropdownMenuItem(text = { Text("删除", fontSize = 14.sp,
                    color = palette.warn) }, onClick = onDelete)
            }
        }
    }
}
