package com.tingben.app

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.text.style.TextAlign
import android.content.Context
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.tingben.app.core.*
import com.tingben.app.diag.EventLog
import com.tingben.app.engine.NativeEngine
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.Job
import java.io.File

// @ui-part: LibraryUi
/**
 * R328 · 这里只是抽屉里的一份书单，不再是「书架页」。
 * 主页早就改成输入框（Screen.LIBRARY 渲染 InputReadScreen），独立书架页
 * 以及那套 compact 开关全撤了：原来 compact 恒为 true，导入失败提示、
 * 空态槽位、当前书高亮全被 !compact 挡在死分支里，真机上根本看不到。
 */
@Composable
internal fun LibraryScreen(c: Context, refresh: Int, onOpen: (String) -> Unit,
                           onImportBook: () -> Unit,
                           onChanged: () -> Unit,
                           currentId: String? = null,
                           importError: String? = null,
                           onDismissImportError: () -> Unit = {}) {
    val books = remember(refresh) { BookStore.list(c) }
    var lastReads by remember { mutableStateOf(emptyMap<String, Int>()) }
    // H1 · 书单上的进度条：一眼看出这本书合成到哪了。
    // 用户实证「统计字数和本地离线对用户没有任何价值」→ 换成真实进度。
    // 章节表已落盘（R138 批次 B），resolve 命中后不再重扫整本；全部走 IO。
    var progress by remember { mutableStateOf(emptyMap<String, Pair<Int, Int>>()) }
    // R298 · 书名下的进度条跟着制作实时动：原来只在 refresh / books 变化时
    // 按「已做好的章数」算一次，制作中每完成一段都不重算，看着像卡住不动。
    val prodState by Producer.state.collectAsState()
    val liveTask by Producer.resume.collectAsState()
    LaunchedEffect(refresh, books) {
        val (reads, prog) = withContext(Dispatchers.IO) {
            val reads = ReadingState.allLast(c)
            // R287 · 原来每本书各调一次 playableChapters → 每本都全盘扫一遍
            // index.json + 成品目录 + 伴生 meta。改成一次 list() 按书分组统计。
            val counts = try {
                AudioLibrary.playableCountByBook(c)
            } catch (_: Throwable) { emptyMap() }
            val prog = books.associate { b ->
                val total = try {
                    ChapterPlan.resolve(c, b).first.size
                } catch (_: Throwable) { 0 }
                val done = counts[b.id] ?: 0
                b.id to Pair(done.coerceAtMost(maxOf(total, 0)), total)
            }
            reads to prog
        }
        lastReads = reads
        progress = prog
    }
    val pinned = remember(refresh) { BookStore.pinned(c) }
    val libScope = rememberCoroutineScope()
    var confirmDelete by remember { mutableStateOf<String?>(null) }
    // R230 · 置顶 / 删除不再常驻卡片右侧，长按书名才弹
    var menuBook by remember { mutableStateOf<String?>(null) }

    menuBook?.let { id ->
        val b = books.find { it.id == id } ?: return@let
        val isPinned = b.id in pinned
        // R314 · 原来标题只写书名、正文写「置顶或删除」当提示，三个按钮还把
        // 「置顶」和「取消置顶」同时摆出来。现在首行亮出书名与置顶状态，
        // 置顶按状态只留一个，删除单独警示色，并把「连音频一起删」提前说清。
        AlertDialog(
            onDismissRequest = { menuBook = null },
            title = {
                Column {
                    Text(b.title, fontSize = HiSectionSp, fontWeight = FontWeight.Bold)
                    Spacer(Modifier.height(3.dp))
                    Text(if (isPinned) "已置顶" else "未置顶",
                        fontSize = HiCaptionSp, color = Sub.copy(alpha = HiHairAlpha))
                }
            },
            text = { Text("删除会连已做好的音频一起删掉", fontSize = 12.sp, color = Sub) },
            dismissButton = {
                TextButton(onClick = {
                    val next = !isPinned
                    libScope.launch(Dispatchers.IO) {
                        BookStore.setPinned(c, b.id, next)
                        EventLog.ui("BOOK_PIN_TAP", "id=${b.id.take(8)} on=$next")
                        withContext(Dispatchers.Main) { onChanged() }
                    }
                    menuBook = null
                }) { Text(if (isPinned) "取消置顶" else "置顶",
                    fontSize = 13.sp, color = Primary) }
            },
            confirmButton = {
                TextButton(onClick = { menuBook = null; confirmDelete = b.id }) {
                    Text("删除", fontSize = 13.sp, color = Warn)
                }
            }
        )
    }

    confirmDelete?.let { id ->
        val title = books.find { it.id == id }?.title ?: ""
        AlertDialog(
            onDismissRequest = { confirmDelete = null },
            title = { Text("删除《$title》？") },
            // R314 · 书名挪进标题，框内只讲后果；重要说明不再散到蒙层外面。
            // 首句短、以「只删」起头（R158b 后果告知放行），后续把位置 / 停机 /
            // 收尾窗口说全，一条不省。
            text = { Text("只删这一本：音频、章节表、" +
                "收听与阅读位置会一起删掉；正在播放或制作会一并停止；" +
                "还在收尾上一段时会先停，稍等再删一次。") },
            confirmButton = {
                TextButton(onClick = {
                    // R193 · 返回 false = 后台还在收尾，已替用户点停止，
                    // 这次什么都不删，给明确反馈，别让书「点了还在」显得没反应。
                    val deleted = BookStore.delete(c, id)
                    confirmDelete = null
                    if (deleted) onChanged()
                    else Toast.makeText(c, "这本书还在收尾上一段，已点停止；稍等再删一次",
                        Toast.LENGTH_LONG).show()
                }) { Text("删除", color = Warn, fontWeight = FontWeight.Bold) }
            },
            dismissButton = {
                TextButton(onClick = { confirmDelete = null }) { Text("取消") }
            }
        )
    }

    if (books.isEmpty() && importError == null) {
        Column(Modifier.fillMaxSize().padding(32.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center) {
            Box(Modifier.size(84.dp).background(palette.primarySoft, RoundedCornerShape(50)),
                contentAlignment = Alignment.Center) {
                UiIconGlyph(UiIcon.BOOK, palette.primary, 36.dp)
            }
            Spacer(Modifier.height(16.dp))
            Text("书架还是空的", style = MaterialTheme.typography.titleLarge,
                color = palette.text)
            Spacer(Modifier.height(6.dp))
            Text("导入 TXT 或 EPUB，让手机念给你听", fontSize = 13.sp,
                color = palette.sub, textAlign = TextAlign.Center)
        }
        return
    }
    LazyColumn(
        Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 14.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        if (importError != null) {
            item(key = "import-error") {
                CardBox {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("上次没导进来", fontWeight = FontWeight.Bold, fontSize = 14.sp,
                            color = Warn, modifier = Modifier.weight(1f))
                        TextButton(onClick = onDismissImportError) {
                            Text("关闭", fontSize = 12.sp, color = Sub)
                        }
                    }
                    Text(importError, fontSize = 12.sp, color = Sub)
                    TextButton(onClick = onImportBook) {
                        Text("再选一次文件 ›", fontSize = 13.sp, color = Primary)
                    }
                }
            }
        }
        items(books, key = { it.id }) { b ->
            val (done, total) = progress[b.id] ?: (0 to 0)
            val live = prodState.running && liveTask?.bookId == b.id
            val pct = if (live) {
                val t = maxOf(prodState.total, 1)
                prodState.done.coerceIn(0, t).toFloat() / t.toFloat()
            } else if (total > 0) done.toFloat() / total.toFloat() else 0f
            val status = when {
                live -> "制作中 · ${(pct * 100).toInt()}%"
                total == 0 -> ""
                done >= total -> "整本做好了 · $total 章"
                done > 0 -> "做好 $done / $total 章"
                else -> "共 $total 章 · 还没开始做"
            }
            val current = b.id == currentId
            val shape = RoundedCornerShape(HiCardRadius)
            Row(
                Modifier.fillMaxWidth().clip(shape).background(palette.card)
                    .border(if (current) 1.5.dp else 1.dp,
                        if (current) palette.primary else palette.line, shape)
                    .pointerInput(b.id) {
                        detectTapGestures(
                            onTap = { onOpen(b.id) },
                            onLongPress = { menuBook = b.id })
                    }
                    .padding(12.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                BookCover(b.title, Modifier.size(width = 46.dp, height = 62.dp))
                Spacer(Modifier.width(12.dp))
                Column(Modifier.weight(1f)) {
                    Text(b.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold,
                        color = palette.text, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Spacer(Modifier.height(4.dp))
                    Text((if (b.id in pinned) "置顶  " else "") + status,
                        fontSize = HiCaptionSp, maxLines = 1,
                        color = if (live) palette.primary else palette.sub)
                    Spacer(Modifier.height(8.dp))
                    Box(Modifier.fillMaxWidth().height(4.dp)
                        .background(palette.primarySoft, RoundedCornerShape(50))) {
                        Box(Modifier.fillMaxWidth(pct).fillMaxHeight()
                            .background(
                                if (total > 0 && done >= total && !live) Good else Primary,
                                RoundedCornerShape(50)))
                    }
                }
            }
        }
    }
}

private val COVER_TONES = listOf(
    Color(0xFF5B4DF5), Color(0xFF0E9F8A), Color(0xFFF06A3A),
    Color(0xFFE0457B), Color(0xFF2F7BEA), Color(0xFF9B51E0)
)

/** 没有封面图的书：按书名固定取一种颜色，印上首字。 */
@Composable
internal fun BookCover(title: String, mod: Modifier, textSize: TextUnit = 20.sp) {
    val tone = COVER_TONES[(title.hashCode() and 0x7fffffff) % COVER_TONES.size]
    Box(mod.clip(RoundedCornerShape(topStart = 4.dp, bottomStart = 4.dp,
        topEnd = 10.dp, bottomEnd = 10.dp)).background(tone)) {
        Box(Modifier.width(5.dp).fillMaxHeight().background(Color.Black.copy(alpha = 0.18f)))
        Text((title.firstOrNull { it.isLetterOrDigit() } ?: '书').toString(),
            fontFamily = BrandFont, fontSize = textSize, fontWeight = FontWeight.Bold,
            color = Color.White, modifier = Modifier.align(Alignment.Center))
    }
}

/**
 * R176 · 粘贴 / 分享进来的文字原来一律叫「粘贴的文字」，书单里几本同名书
 * 根本分不清。取首行前 18 字当书名；空文本退回旧名。不写说明、不加 label。
 */
internal fun autoBookTitle(text: String, fallback: String): String {
    val line = text.lineSequence().map { it.trim() }
        .firstOrNull { it.isNotEmpty() } ?: return fallback
    val clean = line.replace(Regex("[\r\n\t]"), " ").trim()
    return if (clean.length <= 18) clean else clean.take(18) + "…"
}
