package com.tingben.app

import android.content.Context
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.foundation.border
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.*
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.withContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.io.File

private val HubBg: Color get() = palette.bg
private val HubCard: Color get() = palette.card
private val HubPrimary: Color get() = palette.primary
private val HubSoft: Color get() = palette.primarySoft
private val HubSub: Color get() = palette.sub
private val HubGood: Color get() = palette.good
private val HubLine: Color get() = palette.line
private val HubWarn: Color get() = palette.warn
private val HubGrey: Color get() = palette.grey


/**
 * J1 · 分段格子底色，两列共用同一口径。
 *
 * 原来「已生成 / 未生成」两态都用 alpha=0.18f：浅色下未生成格叠在白卡上
 * ≈ #F5F6F8，与卡片几乎同色 —— 按真实色值画的界面草图里，71 号以后
 * 只剩飘着的数字，完全看不出「这里还有格子」；深色下同样偏糊。
 * 这不是数据问题（R128 修过灰格消失），是对比度问题。按主题分别给可见度。
 */
private fun segCellColor(playable: Boolean, playing: Boolean,
                         multi: Boolean = false, checked: Boolean = false,
                         pendingRedo: Boolean = false): Color = when {
    multi && checked -> HubPrimary
    playing -> HubPrimary
    // R253 · 标记重做后立刻转琥珀「待重做」，不再看着还是绿的、点了没反应。
    pendingRedo -> HubWarn.copy(alpha = if (appThemeDark) 0.44f else 0.36f)
    playable -> HubGood.copy(alpha = if (appThemeDark) 0.34f else 0.26f)
    else -> HubGrey.copy(alpha = if (appThemeDark) 0.46f else 0.48f)
}

/** R164 · 一排固定 10 列。整块居中、行内左对齐，不满一行也靠左。 */
internal const val SEG_GRID_COLUMNS = 10

/**
 * R164 · 深色下格子底色偏亮，序号再用 sub / primary 只有 2.93 / 2.87:1，
 * 看着就是「字不显眼」。改取 text 后是 5.29 / 4.84:1；浅色沿用原色不动。
 */
private fun segNumberColor(playing: Boolean, playable: Boolean,
                           multi: Boolean, checked: Boolean,
                           pendingRedo: Boolean = false): Color = when {
    multi && checked -> palette.onPrimary
    playing -> palette.onPrimary
    pendingRedo -> palette.text
    appThemeDark -> palette.text
    playable -> HubPrimary
    else -> HubSub
}

private data class HubLoad(
    val book: Book,
    val chapters: List<Chapter>,
    val finished: Map<Int, AudioItem>,
    val playable: Set<Int>,
    val lastRead: Int?
)

private sealed class Pane {
    data class Reader(val i: Int) : Pane()
}

private enum class HubAction { SYNTH }

/**
 * R362 · 目录页章状态的单一真值。参考 Apple Books / Storytel 把「整本进度」
 * 与「当前位置」分开标注、Vivid 目录给已读/未读/当前章各自可分辨的做法：
 * 已做过、正在做、本次勾选待做、完全没动过，四态互斥，一处派生。
 * 章行 / 进度条 / 批量条都读它，不再各算各的（旧代码正是这样互相打架）。
 */
private enum class ChapterMark { DONE, MAKING, SCOPED, PLAIN }

private data class ChapterUi(
    val index: Int,
    val title: String,
    val synthesized: Float?,
    val audio: AudioItem?,
    val playable: Boolean,
    val stalled: Boolean = false,
    val mark: ChapterMark = ChapterMark.PLAIN,
    val chars: Int = 0
)

private fun chapterStates(
    finished: Map<Int, AudioItem>, playable: Set<Int>, chapters: List<Chapter>,
    running: Boolean, runningBook: String?, runningOnly: Set<Int>?,
    chapterProgress: Map<Int, Float>, bookId: String, stalled: Boolean
): List<ChapterUi> {
    val inScope: (Int) -> Boolean = { i -> runningBook == bookId &&
        (runningOnly == null || i in runningOnly) }
    return chapters.map { ch ->
        val a = finished[ch.index]
        val live = if (running && inScope(ch.index))
            chapterProgress[ch.index] else null
        ChapterUi(
            index = ch.index,
            title = ch.title,
            chars = (ch.end - ch.start).coerceAtLeast(0),
            synthesized = if (a != null) 1f else live,
            audio = a,
            playable = ch.index in playable,
            stalled = stalled,
            // MAKING 不在这里判：只有「当前制作章」一个，渲染时按 liveChapter
            // 覆盖。旧写法把所有范围内 <1f 的章都标成制作中，勾 4 章就 4 章
            // 一起亮，等于没区分。这里只分「已固化 / 本次范围内待做 / 没动过」。
            mark = when {
                a != null || ch.index in playable -> ChapterMark.DONE
                inScope(ch.index) && (running || stalled) -> ChapterMark.SCOPED
                else -> ChapterMark.PLAIN
            }
        )
    }
}


/**
 * R163 · 目录页合成一列。
 *
 * 用户实证：17:18 一分钟内「章节 / 合成 / 可播」三列来回切十几次，
 * 「像在不同卡片里切来切去，不像在看一本有声书」。三列本质上是同一份
 * 章节数据的三种视图，硬拆成三页只会逼用户来回找。现在：
 *   · 右侧两枚图标：看原文 / 听成品（R171 撤掉三点「更多」，选中一律长按）
 *   · R264 · 章名不再管展开/收起，制作中的那一章恒定展开小段区
 *   · 长按章行 = 进多选；R219 起章名左边常驻一排勾，点一下即选中。
 *     「只在多选态出现」是 R163 的旧口径，早被 R219 替掉，不再两句话并存
 *     R171：勾选态里按返回键 / 点「取消」都退出勾选并留在目录页，
 *     不会一按返回就离开这本书；选空了底部条也还在，取消入口不消失
 *   · 制作章就地铺小片格子，点一下播再点一下停，长按可批量删/试听
 *   · 整本与章进度、停止/继续、可播汇总、按顺序播放、任务队列全在顶部
 *   · 原第三列的「拼整章 / 另存 WAV / 转 M4A / 删章音频」搬进章级多选条，
 *     能力搬干净了才删列，不随列一起丢
 *
 * 沙盒无 Android SDK，真编译由 CI 负责；静态绿 ≠ 编译过。
 */
@Composable
internal fun ChapterHubScreen(
    c: Context, id: String?, refresh: Int,
    onBack: () -> Unit,
    onResumeTask: () -> Unit = {},
    onPlayBook: (String) -> Unit,
    onMixer: () -> Unit,
    // R197 · 制作设置页的唯一入口。之前导航壳重排只留了「一键按默认配置
    // 合成」，把档位/语速/情绪/缓存摘要/从头重做那套能力变成了够不着的孤儿。
    onStarted: (String, Set<Int>) -> Unit,
    onOpenBook: (String) -> Unit = {},
    // R180 · 模型没齐时「去导入模型 ›」的出口
    onOpenModels: () -> Unit = {},
    // R218 · 制作设置页点「重新分章」回本页时唤起弹窗
    resplitRequest: Int = 0,
    onResplitHandled: () -> Unit = {},
    onReading: (Boolean) -> Unit = {},
    focusRequest: Boolean = false,
    onFocused: () -> Unit = {},
    // R352 · 进度卡下面「去任务页 ›」的真出口（右上角不再挂任务浮窗）
    onOpenTasks: () -> Unit = {}
) {
    var localTick by remember { mutableStateOf(0) }
    var planTick by remember { mutableStateOf(0) }
    // R433 · 交互态跨配置变更存活：旋屏 / 深色 / 字体缩放不该把弹窗与勾选态全清掉。
    // 磁盘派生快照（load / disk / hubByChapter / liveSegs / redoKeys / mergeReady）
    // 仍用 remember —— 它们是重建即对的派生值，存进 savedState 反而会读到旧书旧章。
    var showResplit by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(resplitRequest) {
        if (resplitRequest > 0) {
            showResplit = true
            EventLog.ui("RESPLIT_OPEN", "from=book_menu")
            onResplitHandled()
        }
    }
    var resplitBusy by rememberSaveable { mutableStateOf(false) }
    var resplitPreview by remember { mutableStateOf<Pair<String, Pair<Int, List<String>>>?>(null) }
    val resplitScope = rememberCoroutineScope()
    var loadDone by remember(id, refresh, planTick) { mutableStateOf(false) }
    var load by remember(id, refresh, planTick) { mutableStateOf<HubLoad?>(null) }
    var loadError by remember(id, refresh, planTick) { mutableStateOf<String?>(null) }
    var front by remember(id, refresh, planTick) {
        mutableStateOf<ChapterPlan.FrontInfo?>(null)
    }
    LaunchedEffect(id, refresh, planTick) {
        val r = withContext(Dispatchers.IO) {
            try {
                val b = id?.let { BookStore.list(c).find { it.id == id } }
                if (b == null) Triple(null, null, null) else {
                    val text = BookStore.read(c, b)
                    val s = ChapterPlan.resolve(c, b, text)
                    // R287 · 一次扫描出章级成品与可播章集合，不再各扫一遍全盘。
                    val snap = AudioLibrary.chapterSnapshot(c, b.id)
                    Triple(
                        HubLoad(b, s.first, snap.first, snap.second,
                            ReadingState.last(c, b.id)),
                        null,
                        ChapterPlan.frontMatter(text, s.first))
                }
            } catch (t: Throwable) {
                Triple(null, t.message ?: "读这本书时出错", null)
            }
        }
        load = r.first
        loadError = r.second
        front = r.third
        loadDone = true
    }
    if (!loadDone) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        }
        return
    }
    val snapshot = load
    if (snapshot == null) {
        Column(Modifier.padding(16.dp)) {
            Text(loadError ?: "这本书不在了")
            TextButton(onClick = onBack) { Text("返回") }
        }
        return
    }
    val book = snapshot.book
    val chapters = snapshot.chapters
    val st by Producer.state.collectAsState()
    val task by Producer.resume.collectAsState()
    // R308 · 章级「拼接中 / 转码中」的实时阶段，章名蒙层与格子转圈都读它。
    val mergeBusy by AudioOps.mergeBusy.collectAsState()

    // R437 · stage 只是给通知/按钮看的文案，制作中它会频繁变（「正在生成声音」
    // →「第 N 章已拼好」→「正在按章整理」…）。旧口径把它塞进 diskKey，等于
    // 每次文案变化都重跑一次 AudioLibrary.chapterSnapshot 全盘扫，再级联重算
    // ui / chapterSegs / segBusyIndex。磁盘真值只在「运行↔停止」翻转或显式
    // localTick（拼章、删段、手动刷新）时才需要重读，这里只认运行态翻转。
    // R448 · 磁盘真值按「数据变没变」失效，不再只认「用户停/启」这个交互事件。
    // 制作中拼好一章、chapter_done.json 一变就重读，章成品图标当场亮，
    // 不必等下一次停/续才刷（真机 13:03 d0 → 13:24 同一批文件 d1 的根因）。
    // 秒级取整，避免每帧 stat 造成无谓重组。
    val doneStamp = File(
        Workbench.workDir(c, task) ?: File(c.filesDir, "work/${book.id}"),
        "chapter_done.json").lastModified() / 1000L
    val diskKey = "${!st.running}|$doneStamp"
    var disk by remember(book.id, refresh) {
        mutableStateOf<Pair<Map<Int, AudioItem>, Set<Int>>?>(null)
    }
    LaunchedEffect(book.id, refresh, diskKey, localTick) {
        if (disk != null) delay(350)
        // R287 · 原来两个查询各做一次全盘扫描（index.json + 所有成品目录 +
        // 逐文件伴生 meta），制作中 stage 一变就双份 IO。合并成一次。
        disk = withContext(Dispatchers.IO) {
            AudioLibrary.chapterSnapshot(c, book.id)
        }
    }
    val ui by remember(chapters, disk, task) {
        derivedStateOf {
            val d = disk
            // R434 · 与下方 stalledTask 同一口径：断点真值是档案 phase，不是
            // 内存 stage。R403 当年只修了主按钮那一半，章行的 stalled 仍只认
            // 「没完成 / 已停止 / 出错了」——冷启 restore 把 stage 写成
            // 「上次中断」时按钮已是「继续制作」、章行却还显示「等待中」，
            // 两处各说各话。补 phase 真值与「空间用完」，旧集合保留作热启兜底。
            // 实参直接读 st / task，derivedStateOf 的 State 跟踪不丢（R112）。
            val stalled = !st.running && task?.bookId == book.id &&
                (task?.phase in listOf("stopped", "interrupted", "blocked", "reconfirm") ||
                    st.stage in listOf("没完成", "已停止", "出错了") ||
                    st.stage == "空间用完")
            chapterStates(d?.first ?: emptyMap(), d?.second ?: emptySet(), chapters,
                st.running, task?.bookId, task?.only, st.chapterProgress, book.id, stalled)
        }
    }

    // R219 · 勾选框常驻章名左侧，点一下即选中；长按仍进就地菜单。
    var selected by rememberSaveable(book.id) { mutableStateOf<Set<Int>>(emptySet()) }
    var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }
    // R264 · 制作中的那一章恒定展开：没有「展开/收起」状态、没有切换按钮、
    // 也不再靠点章名开关。liveChapter 是派生值，收工即无展开体。
    val bookRunning = st.running && task?.bookId == book.id
    // R362 · 正在做的那一章 = 本次范围内「最靠前的未完成章」。
    // 旧写法取 v<1f 的最大章号、空表时兜底 only.maxOrNull()：勾 2/3/4/5 就先
    // 跳到第 5 章，主循环却按段号从第 2 章顺序开跑，看着像「先找第五章、发现
    // 不对又回第二章」；点顶部进度条也被带到最后一章。改成最小未完成章 +
    // 兜底最靠前的勾选章，与 Producer 的推进顺序对齐；范围外的章不参与。
    val makingChapter = remember(st.chapterProgress, task, chapters.size, book.id, ui) {
        val scope = task?.takeIf { it.bookId == book.id }?.only
        // R413 · 磁盘真值优先：已经拼成章音频的章一律算完成，不许因为冷启动 /
        // 续跑开局 chapterProgress 还是空表就被兜底成第 0 章，转圈钉在第一章
        // 第一个灰格子上（真机实证：那时其实已经在第二章做了一半）。
        // 内存态用来分辨「没成章音频的章里谁做了多少」，磁盘态用来排除已固化章。
        val merged = LinkedHashMap<Int, Float>()
        for (r in ui) {
            if (scope != null && r.index !in scope) continue
            val diskDone = r.audio != null || r.playable
            val live = st.chapterProgress[r.index]
            merged[r.index] = when {
                diskDone -> 1f
                live != null -> live.coerceIn(0f, 1f)
                else -> 0f
            }
        }
        var idx = Int.MAX_VALUE
        for ((k, v) in merged) if (v < 1f && k < idx) idx = k
        if (idx == Int.MAX_VALUE) {
            // 表里全满或为空：取最靠前还没成章音频的章，再兜底范围首章。
            idx = ui.firstOrNull { (scope == null || it.index in scope) &&
                it.audio == null && !it.playable }?.index
                ?: scope?.minOrNull() ?: 0
        }
        idx.coerceIn(0, (chapters.size - 1).coerceAtLeast(0))
    }
    // R454 · liveChapter 需要 hubByChapter 反查真值段号，定义下移到
    // hubByChapter 声明之后（见 shownChapter 上方），此处不再提前引用。
    // R443 · 两张真机截图实证「第 5 章 61/82 没做完，却在第 6 章 0/33 转圈」。
    // makingChapter 取「最靠前 v<1f 的章」，v 来自磁盘固化态与内存逐章表；
    // 哪一章被判 1f 会让圈圈整章跳过去。这里只把判定依据写成只读日志，
    // 下一份真机日志就能钉死是磁盘态还是内存态把那章标满——判定链一字不动，
    // 不拿截图猜着改 covered / chapterSealed / restoredDone。
    LaunchedEffect(book.id, bookRunning, makingChapter) {
        if (!bookRunning) return@LaunchedEffect
        val snap = st.chapterProgress
        // 与上面 makingChapter 的 scope 完全同口径，别自己造第二份范围判定
        val scope = task?.takeIf { it.bookId == book.id }?.only
        val firstUnmerged = ui.firstOrNull {
            (scope == null || it.index in scope) &&
                it.audio == null && !it.playable
        }?.index
        val near = ui.take(8).joinToString(" ") { r ->
            val disk = if (r.audio != null || r.playable) 1 else 0
            val live = snap[r.index]?.let { "${(it * 100).toInt()}%" } ?: "-"
            "ch${r.index + 1}:d$disk/l$live"
        }
        // 先算成普通字符串，别在模板表达式里再嵌一层双引号
        val firstLabel = firstUnmerged?.let { (it + 1).toString() } ?: "-"
        EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_MAKING_TRACE",
            "选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near",
            level = EventLog.Level.TRACE, fields = mapOf("src" to "ui"))
    }
    // R253 · 长按章行弹就地菜单（像桌面右键），与「勾选后进底部批量条」是两组操作。
    var menuChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }
    var segMulti by rememberSaveable(book.id) { mutableStateOf(false) }
    // Set<Int> 走 rememberSaveable 的 autoSaver：同页 selected 已用同一形态上线多版，
    // LinkedHashSet / EmptySet 都是 Serializable，Bundle 存得住，不另造自定义 Saver。
    var segChecked by rememberSaveable(book.id) { mutableStateOf(setOf<Int>()) }
    // R315 · 勾选后菜单的「导出与另存」二级菜单开关；旧的 showQueue（目录页
    // 就地任务浮窗）随浮窗一起撤掉，队列统一进全局任务页。
    var exportMenu by rememberSaveable(book.id) { mutableStateOf(false) }
    // R178 · 真机日志里 17:59:40 STOP → 17:59:41 RESUME 只隔 0.3 秒，
    // R219 · 点进度条滚到正在制作的那一章，不用一章章翻
    val chapterListState = rememberLazyListState()
    val locateRef = remember { mutableStateOf<(() -> Unit)?>(null) }

    // 一次读盘、书内共用同一份真值：按制作章过滤的小段与整本分段计划同源。
    // R287 · 整本计划（2 万+ 段）只在切书 / 任务切换 / 显式刷新时读一次，并在
    // IO 线程直接建好「按章索引」。原来这个 effect 把 st.done 当 key，制作中每
    // 完成一段就重读 segmap、对 26678 个 wav 逐个 stat，组合层再全量 filter，
    // 这是目录页乃至整个软件发卡的硬根因。
    var hubByChapter by remember(book.id) {
        mutableStateOf<Map<Int, List<SegRow>>>(emptyMap())
    }
    // R287 · 当前制作章的小段：每秒只 stat 几百个文件，有变化才写回，不空转重组。
    var liveSegs by remember(book.id) { mutableStateOf(emptyList<SegRow>()) }
    // 这份快照属于哪一章；切章时还没刷新到就先回退到按章索引，不串上一章的格子。
    var liveSegsFor by remember(book.id) { mutableStateOf<Int?>(null) }
    // R266 · 重做标记单独轻量观察：只秒读 redo.json（几 KB），不重扫 2 万段。
    // 标记后转黄、Producer 清标记后转绿，都不必等整本做完或 stage 合并。
    var redoKeys by remember(book.id) { mutableStateOf(emptySet<String>()) }
    // R330 · 哪些章还有可拼的音频小块（磁盘实存份数）：「拼接并转码」状态行
    // 的显示与段数都读它。一次 AudioTree.load 扫完，不逐章 stat 2 万段。
    var mergeReady by remember(book.id) { mutableStateOf<Map<Int, Int>>(emptyMap()) }
    // R333 · 回看章：关掉自动开关后小块留着、制作已走到下一章，点章行上的
    // 「待拼」标签把这一章的小块区摊开；仍最多只展开一章，不会整本铺格子。
    var peekChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }
    // R333 · 手动拼章进行中：点下去当场锁这一章，不等 mergeBusy 回流，
    // 防止连点把同一章重复拼 / 转码、重复删内部 WAV。
    var mergingChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }
    // R342 · 没拼成章音频的「中间态」章必须一直能摊开：制作走到下一章时，
    // 上一章的小块、重做、收尾条、导出入口都不许被锁死。默认仍显示正在
    // 做的那一章（实时进度不丢），用户点开的章优先；「制作中 · 返回」回默认。
    // 仍最多只展开一章，不会整本几百章一起铺格子。
    // R343 · 「中间态」＝还没拼成 / 没转码成章音频，但这一章已经动过：有实存
    // 小块、有没消化完的重做标记，或逐章进度已经起来。只认 mergeReady 会漏掉
    // 「重做中的段旧 WAV 已删、新 WAV 还没落」那一瞬——那时段数为 0，章行不给
    // 展开入口，用户就会以为这一章点不开、里面的导出合成也找不到。
    fun redoOf(i: Int): Int = hubByChapter[i].orEmpty()
        .count { "seg:${it.index}" in redoKeys }
    val unmergedChapters by remember(book.id) {
        derivedStateOf {
            ui.mapNotNull { r ->
                val hasDone = r.audio != null || r.playable
                val started = (r.synthesized ?: 0f) > 0f
                if (!hasDone && (started || (mergeReady[r.index] ?: 0) > 0 || redoOf(r.index) > 0))
                    r.index else null
            }.toSet()
        }
    }
    // R454 · 主循环真动手的段优先于「最靠前 v<1f 的章」。12-20 14:56 日志：
    // 补 97~100 段（第 151 章）时 151/152 已被章音频判满，makingChapter
    // 算到 153，顶部 / 网格头 / 转圈全钉在 153 章 0/52，用户对着错误格子
    // 干等十多分钟。按段号反查所属章，查不到才回原兜底，判定链不复制。
    val liveChapter: Int? = if (bookRunning) {
        val bs = st.busySeg
        val fromBusy = if (bs >= 0) hubByChapter.entries.firstOrNull { (_, rows) ->
            rows.any { it.index == bs }
        }?.key else null
        fromBusy ?: makingChapter
    } else null
    val shownChapter: Int? = peekChapter ?: liveChapter
    // R455 · 只读对账点：把「主循环真动手段」「界面当前制作章」「旧判定章」
    // 摆在同一行。R454 之前要靠人眼拼 TTS_INPUT 与 CHAPTER_MAKING_TRACE
    // 两份日志，12-20 那份日志才对出「章号与段号脱节」。这里只加日志，
    // liveChapter / segBusyIndex / makingChapter 判定链一字不动。
    LaunchedEffect(book.id, bookRunning, st.busySeg, liveChapter) {
        if (!bookRunning) return@LaunchedEffect
        val bs = st.busySeg
        EventLog.log(EventLog.Kind.PIPELINE, "SEG_ANCHOR_TRACE",
            "真值段=${if (bs >= 0) (bs + 1).toString() else "-"} · " +
                "界面制作第 ${(liveChapter ?: 0) + 1} 章 · " +
                "旧判定第 ${makingChapter + 1} 章",
            level = EventLog.Level.TRACE, fields = mapOf("src" to "ui"))
    }
    // R433 · 单一计算点：当前摊开的这一章是否已固化成章音频。
    // 旧写法 chapterSegs / segBusyIndex 各判一遍「audio != null || playable」，
    // SegGridHead 又按小段 WAV 数一遍 hasAudio —— 章行写「已完成 · 章音频」，
    // 格子头却写「已生成 54/55 段」，用户以为还有一段没做（删段 / 拼章后
    // 清空中间小块时长期并存）。三处改读这一份真值，口径不再分家。
    // 普通 val 而非 remember：组合期按 ui + shownChapter 现算，不新增一份状态，
    // 下游两个 remember 的 key 里本来就含 ui / shownChapter，捕获的一定是最新值。
    val shownChapterDone = shownChapter?.let { ch ->
        ui.firstOrNull { it.index == ch }?.let { it.audio != null || it.playable } == true
    } ?: false
    // R343 · 这一章一旦固化成章音频，回看态自动收起，不摊着一片空格子。
    val diskNow = disk
    LaunchedEffect(peekChapter, localTick, diskNow) {
        val ch = peekChapter ?: return@LaunchedEffect
        if (ui.getOrNull(ch)?.let { it.audio != null || it.playable } == true)
            peekChapter = null
    }
    // R297 · 批量标记放 IO，主线程只管界面反馈，勾几十段也不卡。
    val redoScope = rememberCoroutineScope()
    val pqSeg by PlayQueue.previewState.collectAsState()
    // R437 · AudioTree.load 会扫全部成品目录与逐章小块，旧 key 带 localTick，
    // 每次删段 / 拼章 / 手动刷新都全量来一遍，和下面那份整本计划扫叠加就是
    // 「目录页非常卡」的主要 IO 来源。小块份数只在运行状态翻转、切书、显式
    // 刷新时才变，制作中的当前章格子由心跳单独刷新，不需要它跟着每秒跑。
    LaunchedEffect(book.id, st.running, refresh, task?.bookId) {
        mergeReady = withContext(Dispatchers.IO) {
            AudioTree.load(c).firstOrNull { it.bookId == book.id }
                ?.chapters?.associate { it.chapter to it.segments.size } ?: emptyMap()
        }
    }
    // R437 · 整本计划（2 万+ 段逐文件 stat）只在切书 / 重分章 / 运行状态翻转
    // / 任务切换时重读。旧 key 里的 liveChapter 让每切一章全扫一次，
    // localTick 让每删一段也全扫一次；两者都不是计划变化的信号。
    // 计算体本身不读 liveChapter，去掉它不会让格子串章（liveSegsFor 守着）。
    // 补上 planTick：重新分章后计划已变，旧 key 反而不会重读，是个真 bug。
    LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {
        hubByChapter = withContext(Dispatchers.IO) {
            val t = task?.takeIf { it.bookId == book.id } ?: TaskResume.byBook(c, book.id)
            val all = Workbench.segments(c, t)
            val m = Workbench.segChapters(c, t)
            if (m == null) emptyMap()
            else all.groupBy { m[it.index] ?: -1 }.filterKeys { it >= 0 }
        }
    }
    // R257 · 回溯补齐从 st.done 驱动里拆出来。1.1.30 真机日志：
    // CHAPTER_MERGE_ENSURE 共 50 次、全是「补拼 0 章 / 跳过 338 章」，且每段
    // 合成完都跟一条——制作每完成一段就全量扫 26678 段 + 338 章，白烧 IO，
    // 还把诊断日志刷满、看起来像拼接坏了。制作中必然缺块，没必要扫；
    // 只在「切书 / 任务跑与不跑切换、且当前没在跑」时补一次。收尾 Producer
    // 自己也调 ensureChapterAudios，两处幂等（audioFor 去重）。
    LaunchedEffect(book.id, st.running) {
        if (st.running) return@LaunchedEffect
        // R368 · 停止后 running 已 false、busy 仍 true 的收尾窗口别回溯补拼：
        // 真机日志点停止 0.3 秒后就「补拼 0 章 / 跳过 10 章」，此时章边界转码
        // 可能还在跑，扫盘与抢拼会把刚停下的章固化、删掉可重做的小块。
        if (Producer.isBusyForBook(book.id)) return@LaunchedEffect
        val made = withContext(Dispatchers.IO) {
            val t = task?.takeIf { it.bookId == book.id } ?: TaskResume.byBook(c, book.id)
            // R301 · 正常跑完的书每章成品已在章边界拼好、中间小块已清（R300），
            // 再每次进目录页全量读 segmap 只是空转：1.1.32 真机日志 7 次
            // 「补拼 0 章 / 跳过 3 章」全是这类白烧 IO。只有中断 / 停止 /
            // 待确认的任务，或一个章成品都还没有的旧书，才值得回溯补拼。
            val hasAudio = AudioLibrary.chapterSnapshot(c, book.id).second.isNotEmpty()
            val pendingPhase = t != null && (t.phase == "interrupted" ||
                t.phase == "stopped" || t.phase == "blocked" || t.phase == "reconfirm")
            if (hasAudio && !pendingPhase) return@withContext 0
            val (all, map) = Workbench.segments(c, t) to Workbench.segChapters(c, t)
            // R329 · 只做选中章时工作目录是带 only 分桶的子目录，硬拼
            // work/{bookId} 会指到别的桶甚至认错同名文件。
            val w = Workbench.workDir(c, t)
            val drops = SegDrops.snapshot(c, book.id)
            val byCh = LinkedHashMap<Int, MutableList<File>>()
            for (sg in all) {
                val ch = map?.get(sg.index) ?: continue
                if (ch < 0) continue
                if (SegDrops.matches(drops, sg.wavName, sg.text.take(200))) continue
                byCh.getOrPut(ch) { mutableListOf() }
                    .add(sg.wav ?: File(w ?: File(c.filesDir, "work/${book.id}"), sg.wavName))
            }
            AudioOps.ensureChapterAudios(c, book.id, book.title, byCh,
                gapMs = Prefs.defaultPerf(c).gapMs,
                declickMs = Prefs.mergeDeclickMs(c)).first
        }
        // 拼出成品才刷一次磁盘快照，让小耳机当页就亮；无成品不空转。
        if (made > 0) localTick++
    }
    // R287 · 组合层只处理当前章几百行，不再每次重组都 filter 26678 段。
    val chapterSegs = remember(shownChapter, liveSegs, liveSegsFor, hubByChapter, redoKeys, ui) {
        val ch = shownChapter
        // R413 · 已固化成章音频的章，残留重做标记不许再画转圈（真机：第一章
        // 拼好转码完，第一个灰格子还在转）。这些格子只作为留档显示。
        // R433 · 与 segBusyIndex / SegGridHead 共用 shownChapterDone，不再各判一遍。
        val chapterDone = shownChapterDone
        if (ch == null) emptyList()
        else (liveSegs.takeIf { liveSegsFor == ch } ?: hubByChapter[ch] ?: emptyList())
            .map { sg ->
                sg.copy(pendingRedo = !chapterDone && "seg:${sg.index}" in redoKeys)
            }
    }
    // R220 · 小段编号每章从 1 重新开始，不再接着前一章的一堆大数字。
    // 文件里的段号仍是整本连续的（续跑/拼接都靠它），只改显示。
    val chapterBase = remember(chapterSegs) {
        chapterSegs.minOfOrNull { it.index } ?: 0
    }
    // R308 · 制作中这一章，第一个还没生成的小块就是「正在合成」的那一格；
    // 重做中的格子由 pendingRedo 单独认。两者都在格子内转圈，不再让用户
    // 对着一片灰格子猜进度走到哪了。
    // R437 · st.done 每完成一段就变，把它当 key 等于每段都重算这份派生；
    // 真正决定「转圈落在哪格」的 chapterSegs / shownChapter / chapterDone
    // 都已在 key 里，st.done 不参与判定，去掉不丢语义。
    val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg) {
        // R433 · 与 chapterSegs / SegGridHead 共用 shownChapterDone，单一真值。
        val chapterDone = shownChapterDone
        // R333 · 回看的是上一章待固化小块时，不该把「正在合成」套在它头上。
        // R413 · 已固化章更不许套：真机上第一章拼好转码完还在第一个灰格子转。
        if (!st.running || chapterSegs.isEmpty() || shownChapter != liveChapter || chapterDone) null
        // R454 · 真值段在本章就落在它头上，不再猜「第一个没音频的格」——
        // 补历史散段时那个格子可能远在下一章，看着就是十多分钟不推进。
        else if (st.busySeg >= 0 && chapterSegs.any { it.index == st.busySeg }) st.busySeg
        else chapterSegs.firstOrNull { !it.hasAudio }?.index
    }
    var beatTick by remember { mutableStateOf(0) }
    // R287 · 每秒除读 redo.json，只 stat 当前制作章的小段（几百个文件）。
    // 整本 segmap 不重读、26678 次 stat 不再发生；只有格子转绿/切章才写回状态。
    // R437 · localTick 变化本不该重启心跳协程（重启会丢 lastFlags/lastCh，
    // 下一次必然整章重写状态，多一次无谓重组）。liveChapter 必须留：它是普通
    // val 而非 State，协程捕获的是启动那一刻的值，切章不重启就会一直 stat 旧章。
    // 频率 1s → 2s：格子转绿最多晚 1 秒，换来每秒少一轮 redo.json 读盘、
    // 少一轮当前章几百次 File.exists()，制作时主线程明显松一档。
    LaunchedEffect(book.id, st.running, liveChapter, hubByChapter) {
        if (!st.running) return@LaunchedEffect
        var lastFlags = emptyList<Boolean>()
        var lastCh: Int? = null
        while (true) {
            delay(2000); beatTick++
            val t = withContext(Dispatchers.IO) { TaskResume.byBook(c, book.id) }
            val w = Workbench.workDir(c, t)
            redoKeys = if (w == null) emptySet()
            else withContext(Dispatchers.IO) { SegPlan.pending(w) }
            val ch = liveChapter
            val rows = if (ch == null) emptyList() else hubByChapter[ch] ?: emptyList()
            val fresh = if (w == null || rows.isEmpty()) emptyList()
            else withContext(Dispatchers.IO) {
                rows.map { sg ->
                    val f = File(w, sg.wavName)
                    sg.copy(wav = f.takeIf { it.exists() && it.length() > 44 })
                }
            }
            if (ch != null) {
                val flags = fresh.map { it.wav != null }
                if (flags != lastFlags || ch != lastCh) {
                    liveSegs = fresh
                    liveSegsFor = ch
                    lastFlags = flags
                    lastCh = ch
                }
            }
        }
    }
    // 非制作时标记/清标记也要立刻反映（重做一轮走的就是这条路径）
    LaunchedEffect(book.id, st.running, localTick) {
        if (st.running) return@LaunchedEffect
        val t = TaskResume.byBook(c, book.id)
        val w = Workbench.workDir(c, t)
        redoKeys = if (w == null) emptySet()
        else withContext(Dispatchers.IO) { SegPlan.pending(w) }
    }
    val heartbeat = remember(beatTick, st.done) {
        // R407 · 审查 A：让路期间引擎最多 10 分钟没有新事件，旧文案会把
        // age 一路涨到 600 秒，用户视角就是卡死。按真实调度态给固定说明。
        if (Producer.isYielding())
            return@remember "远端请求优先 · 书在段边界等着，做完自动接着来"
        val (act, _) = EventLog.lastEngine()
        val age = (EventLog.lastEngineAgeMs() / 1000).coerceAtLeast(0)
        val what = when {
            act.contains("PREFILL") -> "正在把这一段读进模型"
            act.contains("DECODE") -> "正在逐字生成这一块的朗读分段"
            act.contains("TOKENIZE") || act.contains("ENTER") -> "正在准备文字"
            act.contains("TTS") -> "正在把文字读成声音"
            else -> "正在准备"
        }
        what + if (st.running && age > 100) " · 已 ${age} 秒没新动作" else ""
    }

    // 章级导出 / 转格式 / 删除：从原第三列整段搬来，删列不丢能力。
    // R252 · 两个 CreateDocument 回调都在主线程，原来 copyTo / toM4a 同步跑：
    // 转 M4A 是 MediaCodec 把整章 PCM 编成 AAC，长章节几十秒，必卡 UI 甚至 ANR。
    // 统一切 IO，转码前给个即时反馈；临时文件与 pending 状态在协程末尾清。
    val exportScope = rememberCoroutineScope()
    var pendingSrc by remember { mutableStateOf<File?>(null) }
    var tmpCopy by remember { mutableStateOf<File?>(null) }
    val saveWav = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/wav")) { uri ->
        val src = pendingSrc ?: tmpCopy
        if (uri != null && src != null) {
            exportScope.launch {
                val ok = withContext(Dispatchers.IO) { AudioOps.copyTo(c, src, uri) }
                Toast.makeText(c, if (ok) "已复制" else "复制失败",
                    Toast.LENGTH_SHORT).show()
                tmpCopy?.delete(); tmpCopy = null; pendingSrc = null
            }
        } else { tmpCopy?.delete(); tmpCopy = null; pendingSrc = null }
    }
    val saveM4a = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/mp4")) { uri ->
        val src = pendingSrc ?: tmpCopy
        if (uri != null && src != null) {
            // R308 · 章成品已经是 M4A 时这是「手动另存兜底」：直接写出去，
            // 不再把压缩音频当 WAV 重新编一遍；只有 WAV 成品才走转码。
            val alreadyM4a = src.name.endsWith(".m4a", ignoreCase = true)
            if (!alreadyM4a) Toast.makeText(c, "正在转 M4A…", Toast.LENGTH_SHORT).show()
            exportScope.launch {
                val tmp = if (alreadyM4a) src
                    else File(c.cacheDir, "conv_${System.currentTimeMillis()}.m4a")
                val r = if (alreadyM4a) null
                    else withContext(Dispatchers.IO) { AudioOps.toM4a(c, src, tmp) }
                if (r == null || r.ok) {
                    val ok = withContext(Dispatchers.IO) { AudioOps.copyTo(c, tmp, uri) }
                    Toast.makeText(c, if (ok) "已另存 M4A" else "写出失败",
                        Toast.LENGTH_SHORT).show()
                } else Toast.makeText(c, r.reason, Toast.LENGTH_LONG).show()
                if (!alreadyM4a) tmp.delete()
                tmpCopy?.delete(); tmpCopy = null; pendingSrc = null
            }
        } else { tmpCopy?.delete(); tmpCopy = null; pendingSrc = null }
    }
    fun filesOf(i: Int): Pair<List<File>, File?> {
        val ch = AudioTree.load(c).firstOrNull { it.bookId == book.id }
            ?.chapters?.firstOrNull { it.chapter == i }
        // R329 · 整本做过又单独重做过某章时，work 下会并存多个 only 分桶，
        // AudioTree.load 会把各桶同章的小块全扫进来，手动「拼成整章」就
        // 把两套声音拼一起。优先用当前任务的按章索引（只来自本次任务的
        // segmap + seg_chapters），并现 stat 一遍，不拿到已删的旧块。
        val cur = hubByChapter[i]?.mapNotNull {
            it.wav?.takeIf { f -> f.isFile && f.length() > 44 }
        }
        // R368 · 旧写法整章成品只判 isFile、回退分支连 stat 都不做：小块按
        // R361 开关清掉后，这里会拿到 0 字节或已删文件，mergedTemp 又用空
        // 列表去拼，播放器直接报 -38。两份来源都按「存在且大于 WAV 头」认。
        // R369 · 回退不再按全桶扫：AudioTree.load 会把 work/<bookId> 下所有
        // only 分桶的同一章小块一起收进来，段计划读不到时就会把两套声音
        // 拼进一章。优先认当前任务分桶；连任务记录都没有的旧书，按文件
        // 所在目录取最集中的一组，仍然只用一个桶，绝不混音。
        val t = task?.takeIf { it.bookId == book.id } ?: TaskResume.byBook(c, book.id)
        val ownDir = Workbench.workDir(c, t)
        val candidates = ch?.segments.orEmpty().map { it.file }
            .filter { f -> f.isFile && f.length() > 44L }
        val oneKey = ownDir?.absolutePath
            ?: candidates.groupBy { it.parentFile?.absolutePath ?: "" }
                .maxByOrNull { (_, fs) -> fs.size }?.key
        val segs = if (!cur.isNullOrEmpty()) cur
            else candidates.filter { f -> oneKey != null && f.parentFile?.absolutePath == oneKey }
        return segs to ch?.merged?.takeIf { it.isFile && it.length() > 44L }
    }
    fun srcOf(i: Int): File? {
        val (segs, merged) = filesOf(i)
        if (merged != null) return merged
        if (segs.isEmpty()) return null
        return if (segs.size == 1) segs.firstOrNull()
        else AudioOps.mergedTemp(c, segs).let { rr ->
            if (rr.ok) { tmpCopy = rr.file; rr.file } else null
        }
    }

    var confirmSegDel by remember { mutableStateOf<List<File>?>(null) }
    var confirmChDel by remember { mutableStateOf<Map<Int, Pair<List<File>, File?>>?>(null) }
    var pane by remember(book) { mutableStateOf<Pane?>(null) }
    // 打开原文时让外层收起顶栏，只留阅读页自己的一行标题
    val reading = pane is Pane.Reader
    LaunchedEffect(reading) { onReading(reading) }
    DisposableEffect(Unit) { onDispose { onReading(false) } }
    fun openReader(i: Int) {
        EventLog.ui("OPEN_READER", "ch=$i", mapOf("book" to book.id))
        if (i in chapters.indices) {
            ReadingState.save(c, book.id, i)
            pane = Pane.Reader(i)
        }
    }
    // R253 · 「上次读到」细条已从目录页撤掉，阅读位置仍由 openReader 落盘。
    fun playChapter(i: Int, single: Boolean) {
        val q = "chapter:${book.id}"
        if (single) {
            // R368 · 真机 HUB_LISTEN 后 PLAY_OPEN_ERR what=-38：登记里还留着
            // 已被整章重做撤销 / 清掉的成品路径。先验完整头，坏条目在这里
            // 给明确提示，不再塞进队列让播放器报错后静默跳段。
            val a = ui.getOrNull(i)?.audio
                ?.takeIf { it.file.isFile && it.file.length() > 44L }
            if (a == null) {
                Toast.makeText(c, "这一章还没合成好",
                    Toast.LENGTH_SHORT).show()
                return
            }
            // R283 · 旧版整本成品兜底时没有伴生偏移表，起点只能从 0 起；标签明示，不假装精确
            PlayQueue.setTracks(listOf(Track(a.file, "${book.title} · 第 ${i + 1} 章" +
                (if (AudioLibrary.isWholeBook(a) && a.chapters.size > 1) "（从整本开头播）" else ""),
                AudioLibrary.chapterStartMs(c, a, i),
                id = "chapter:${a.file.absolutePath}")), q)
            PlayQueue.playFrom(0, id = q)
        } else {
            val list = AudioLibrary.playableItems(c, book.id)
            if (list.isEmpty()) return
            PlayQueue.setTracks(list.map { (idx, a) ->
                Track(a.file, "${book.title} · 第 ${idx + 1} 章" +
                    (if (AudioLibrary.isWholeBook(a) && a.chapters.size > 1) "（从整本开头播）" else ""),
                    AudioLibrary.chapterStartMs(c, a, idx),
                    id = "chapter:${a.file.absolutePath}")
            }, q)
            PlayQueue.playFrom(list.indexOfFirst { it.first == i }.coerceAtLeast(0), id = q)
        }
        onPlayBook(book.id)
    }
    fun startAction(a: HubAction) {
        if (selected.isEmpty()) return
        val n = selected.size
        // R235 · 目录页启动也读全局默认制作设置，不再用写死默认值
        val hint = Producer.enqueueOrStart(c, book, selected, null, Prefs.defaultPerf(c))
        Toast.makeText(c, hint, Toast.LENGTH_LONG).show()
        onStarted(book.id, selected)
        selected = emptySet()
        multiMode = false
        EventLog.log(EventLog.Kind.PIPELINE, "HUB_ACTION",
            "书=${EventLog.safe(book.title)} 章数=$n 档=直接朗读")
    }
    fun enterMulti(i: Int) {
        multiMode = true
        selected = setOf(i)
        EventLog.ui("HUB_MULTI", "ch=$i")
    }
    fun exitMulti() { multiMode = false; selected = emptySet() }
    // 多选时一次导出所有选中章节到导出文件夹（整本合并文件只导一份）
    fun exportMany() {
        val tree = AudioExport.treeUri(c)
        if (tree == null) {
            Toast.makeText(c, "先到「设置 → 音频文件」里挑一个导出位置", Toast.LENGTH_LONG).show()
            return
        }
        val dir = AudioLibrary.safeName(book.title)
        val files = selected.sorted()
            .mapNotNull { i -> ui.firstOrNull { it.index == i }?.audio?.file }
            .distinctBy { it.absolutePath }
            .map { AudioExport.Item(dir, it.name, it) }
        if (files.isEmpty()) {
            Toast.makeText(c, "选中的章节还没有做好的音频", Toast.LENGTH_SHORT).show()
            return
        }
        EventLog.ui("CHAPTERS_EXPORT", "n=${files.size}")
        exportScope.launch {
            val res = withContext(Dispatchers.IO) { AudioExport.exportPicked(c, tree, files) }
            Toast.makeText(c, res.reason.ifBlank { "导出了 ${res.ok} 个文件" },
                Toast.LENGTH_LONG).show()
            exitMulti()
        }
    }
    fun exitSegMulti() { segMulti = false; segChecked = emptySet() }
    // R171 · 勾选态 / 分段勾选态都自己消费返回键：
    // 先关掉当前这层并留在目录页，不再让全局 goBack 直接把人送回书架。
    // 注册在 pane 的 BackHandler 之后（Compose 后注册优先），弹层优先收起。
    BackHandler(enabled = pane != null) { pane = null }
    BackHandler(enabled = multiMode) { exitMulti() }
    // R255 · 长按小菜单优先消费返回键：原来菜单弹着按返回会直接退勾选态
    // 甚至离开这本书，和左勾 / 底部条抢操作。菜单与底部条也互斥显示。
    BackHandler(enabled = menuChapter != null) { menuChapter = null }
    BackHandler(enabled = segMulti) { exitSegMulti() }
    // R315 · 目录页不再有就地任务浮窗，返回键不再需要为它单独兜一层。
    BackHandler(enabled = showResplit) { showResplit = false }
    fun tapSeg(sg: SegRow) {
        val segId = sg.wav?.let { "seg:" + it.absolutePath } ?: ""
        val playable = sg.hasAudio && segId.isNotEmpty()
        val onThis = playable && pqSeg.trackId == segId
        val playing = onThis && pqSeg.isPlaying
        EventLog.ui("SEG_TAP", "seg=${sg.index} play=$playing")
        when {
            playing -> PlayQueue.pausePreview()
            onThis -> PlayQueue.resumePreview()
            else -> sg.wav?.let { wav ->
                PlayQueue.setTracks(
                    // R448 · 格子显示的是本章序号，试听标题原来只写全书段号，
                    // 同一个段两个数字（真机「续跑后错了一节」的直观来源）。
                    // 一律双显，点开就能和格子对上；段文件与段号一字不动。
                    listOf(Track(wav,
                        "全书第 ${sg.index + 1} 段 · 本章第 ${sg.index - chapterBase + 1} 段",
                        id = segId)), "seg")
                PlayQueue.playFrom(0, id = "seg")
            }
        }
    }

    LaunchedEffect(showResplit, book.id, planTick) {
        if (!showResplit) return@LaunchedEffect
        resplitBusy = true
        resplitPreview = withContext(Dispatchers.IO) {
            try { ChapterPlan.preview(c, book, null) } catch (_: Throwable) { null }
        }
        resplitBusy = false
    }

    val curRule = remember(book.id, planTick) { ChapterPlan.currentRuleId(c, book.id) }
    // R403 · 真机实证（1.1.57 覆盖安装后冷启动）：restore 把 stage 写成
    // 「上次中断」，旧判定只认「没完成/已停止/出错了」→ 断点恒判 false →
    // 主按钮变成「开始制作」，用户点下去用 only=null 把 10 章 656 段档案
    // 覆盖成整本 224 万字 26678 段，已做好的 89 段一份都认领不上。
    // 断点真值是档案 phase，不是内存态 stage；旧集合保留作热启动兜底。
    // R407 · 空间用完是可辨识态：三处文案与拼章入口共用它，不再各说各话。
    val spaceFull = st.stage == "空间用完" || task?.stage == "空间用完"
    val archiveNow = remember(book.id, refresh, localTick, st.running) {
        TaskResume.byBook(c, book.id)
    }
    val unfinished = (task?.takeIf { it.bookId == book.id } ?: archiveNow)
        ?.takeIf { it.phase != "done" && it.total > 0 && it.done < it.total }
    val stalledTask = !(st.running && task?.bookId == book.id) && unfinished != null
    // R362 · 这本书的制作档案就是 TaskInfo（task_active.json / tasks.json），
    // 已存 only / done / total / phase。不另建一套索引：暂停、队列暂停、重开
    // 软件后它都还在。目录页进度只认「档案 + 磁盘章成品 + 实时 state」，
    // 不再单靠一停就被清空的内存量，也不让三处各算各的。
    val archive = remember(book.id, refresh, localTick, st.running) {
        TaskResume.byBook(c, book.id)
    }
    val totalNow = maxOf(st.total, task?.total ?: 0, archive?.total ?: 0)
    val doneNow = maxOf(st.done, task?.done ?: 0)
        .coerceIn(0, maxOf(totalNow, 1))
    val bookPct = if (totalNow > 0) doneNow.toFloat() / totalNow.toFloat() else 0f
    // R401 · 真机截图实证：旧写法运行中取「当前制作章进度」、停止后取
    // 「已固化章数」，同一个「已出章音频」标签下两个数跳变（96% ↔ 14%），
    // 用户完全分不清。现在这根条恒定只表示「已拼好章音频的章 / 本次范围章数」；
    // 当前制作章的进度归位到章行内的细进度条与段网格，不在这里冒充。
    // R362 · 两条进度停下来都不许归零：旧写法一停把 chapterProgress 抹成空表
    //（Producer.stop 曾重建 Progress），整本进度又只认 task 里旧的 done=0。
    // 现在运行中取实时章进度；停下来用保留的逐章进度，再用磁盘上
    //「已固化章数 / 本次范围章数」兜底，只给大概做到哪、不假装精确。
    val scopeOnly = task?.takeIf { it.bookId == book.id }?.only ?: archive?.only
    val scopeSize = (scopeOnly?.size ?: ui.size).coerceAtLeast(1)
    val finishedInScope = ui.count { r ->
        (r.audio != null || r.playable) &&
            (scopeOnly == null || r.index in scopeOnly)
    }
    val chapterPctNow =
        (finishedInScope.toFloat() / scopeSize.toFloat()).coerceIn(0f, 1f)
    val showHead = bookRunning || stalledTask ||
        (task?.bookId == book.id && st.stage == "完成")
    /**
     * R270 · 只给「整章重做」用：已拼好的章只有整章成品、小块早被清掉，
     * 撤掉旧成品与 done 记录，主循环才会重新生成这一章的全部段。
     * 不连文件一起删的话 `AudioLibrary.list()` 的兜底恢复扫描会把它重新登记回来，
     * 补拼依旧跳过、小耳机仍播旧声音。整本成品 scope=整本，`chapterOnlyFor` 不会误删。
     * 制作中的章没有章级成品，不走这里。
     */
    fun invalidateChapterAudio(ch: Int) {
        AudioLibrary.chapterOnlyFor(c, book.id, ch)?.let { AudioLibrary.removeFile(c, it.file) }
        AudioTree.clearDone(c, book.id, ch)
        EventLog.ui("CH_AUDIO_INVALIDATE", "ch=$ch")
    }

    // R253 · 长按菜单「整章重做」：该章所有段标记重做、撤掉旧整章成品，再启动只做这章。
    // R270 · 旧注释「小块 WAV 不删、失败可手动拼回」是 R255 之前的口径；
    // 拼成整章后中间小块已清掉，重做就是重新生成全章，不存在留着的小块。
    fun redoWholeChapter(ch: Int) {
        val t = task?.takeIf { it.bookId == book.id } ?: TaskResume.byBook(c, book.id)
        val work = Workbench.workDir(c, t)
        // R287 · 按章索引直接取，不再在主线程 filter 整本 26678 段。
        val segsHere = hubByChapter[ch] ?: emptyList()
        if (work == null || segsHere.isEmpty()) {
            Toast.makeText(c, "没找到这一章的制作记录", Toast.LENGTH_SHORT).show()
            return
        }
        // R270 · 只撤「已拼好的章」的旧成品；制作中的章没有成品，不走这条。
        val busyHere = Producer.isBusy()
        // R368 · 真机日志 CH_REDO ch=8 n=55 running=true：任务正合成段 62，
        // 却把刚固化的章成品删掉、又给全章 55 段标重做。删成品会和章边界
        // 转码抢同一文件，55 个标记还让主循环每段收尾都插队重做、进度钉住。
        // 制作中只放行「还没出章成品」的章就地标记；已固化的先停稳再重做。
        if (busyHere && AudioLibrary.hasChapterAudio(c, book.id, ch)) {
            Toast.makeText(c, "这一章已出成品，先点停止、停稳后再整章重做",
                Toast.LENGTH_LONG).show()
            return
        }
        invalidateChapterAudio(ch)
        // R266 · 制作中同样只标记，让主循环逐段回头重做；排整章任务进队列会等整本跑完。
        // R329 · 空闲时新任务按 only={ch} 落在另一个工作分桶，旧目录没有
        // 小块可复用、本来就会整章重合成；往旧分桶写标记只会留下无人消费的
        // 孤儿，目录页还会把它当成「永远在重做」。制作中才需要就地标记。
        if (busyHere) segsHere.forEach { SegPlan.markSeg(work, it.index) }
        else {
            Producer.enqueueOrStart(c, book, setOf(ch), null, Prefs.defaultPerf(c))
            // R412 · 低电被拦时别再弹「已排重做」这种假成功提示。
            Producer.lastStartError?.let { why ->
                Toast.makeText(c, why, Toast.LENGTH_LONG).show()
                return
            }
        }
        EventLog.ui("CH_REDO", "ch=$ch n=${segsHere.size} running=$busyHere")
        localTick++
        Toast.makeText(c, if (busyHere)
            "第 ${ch + 1} 章已标记重做：当前这段做完就逐段接上"
        else "第 ${ch + 1} 章已排重做，按当前调音台重新合成",
            Toast.LENGTH_LONG).show()
    }
    val finishedChapters = ui.count { it.playable || it.audio != null }
    val totalBytes = ui.sumOf { it.audio?.bytes ?: 0L }
    val queued = remember(refresh, localTick, st.running) { TaskResume.queue(c) }
    // R180 · 这本书上次听到哪。只在有成品时读一次盘，不随高频进度重算。
    // 必须放在 finishedChapters 之后，否则前向引用编译不过。
    val resumePos = remember(refresh, finishedChapters) {
        if (finishedChapters > 0) ListenState.get(c, "chapter:${book.id}") else null
    }
    // R180 · 模型没齐时别只给一句「没开始」，给一个能按的出口。
    // R291 · 用「当前模式能不能合成」判，不用「4 份是否全装」判：
    // 只装够当前模式就能开跑，不该一直挂「去导入」。
    val needModels = remember(refresh) { ModelStore.synthesisBlockReason(c) != null }
    // R352 · 主按钮防连点：原来防连点在 App 层的顶栏图标里，按钮下移后一并收进来。
    var lastHubActionMs by remember(book.id) { mutableStateOf(0L) }
    /** R352 · 一排三枚等大按钮里的第一枚：按同一份真值在停止/继续/开始间切换。 */
    fun hubPrimaryAction() {
        val now = System.currentTimeMillis()
        if (now - lastHubActionMs < 800L) return
        lastHubActionMs = now
        when {
            bookRunning -> {
                EventLog.ui("HUB_STOP", "id=${book.id.take(8)}")
                Producer.stop()
                Toast.makeText(c, "已停止，队列也暂停；可再点「接着做」",
                    Toast.LENGTH_SHORT).show()
            }
            stalledTask -> {
                if (spaceFull) {
                    EventLog.ui("HUB_RESUME_BLOCKED", "id=${book.id.take(8)} reason=空间不足")
                    Toast.makeText(c, "空间不足，先清出约 16MB 再点继续；已做好的段都留着",
                        Toast.LENGTH_LONG).show()
                    return
                }
                if (Producer.isBusyForBook(book.id)) {
                    EventLog.ui("HUB_RESUME_BLOCKED", "id=${book.id.take(8)} reason=收尾中")
                    Toast.makeText(c, "已点停止，正在收尾这一段，稍等再继续",
                        Toast.LENGTH_SHORT).show()
                } else {
                    EventLog.ui("HUB_RESUME", "id=${book.id.take(8)}")
                    onResumeTask()
                }
            }
            needModels -> onOpenModels()
            else -> {
                val only = selected.ifEmpty { null }
                // R403 · 第二道闸：即便断点判定漏了，也不许「没勾章 + 有未完成档案」
                // 静默整本重开并覆盖档案。给明确出路，不让用户对着 0/26678 发懵。
                val pending = task?.takeIf { it.bookId == book.id && it.phase != "done" }
                if (only == null && pending != null) {
                    EventLog.ui("HUB_START_GUARD",
                        "id=${book.id.take(8)} real=${pending.done}/${pending.total}")
                    Toast.makeText(c,
                        "这本书还有上次没做完的 ${pending.done}/${pending.total} 段，点「接着做」就行；要整本重做请先勾选章",
                        Toast.LENGTH_LONG).show()
                    return
                }
                val hint = Producer.enqueueOrStart(c, book, only, null, Prefs.defaultPerf(c))
                Toast.makeText(c, hint, Toast.LENGTH_LONG).show()
                onStarted(book.id, selected)
                selected = emptySet()
                multiMode = false
                EventLog.ui("HUB_START", "ch=${only?.size ?: 0}")
            }
        }
    }

    Box(Modifier.fillMaxSize().background(HubBg)) {
        Column(Modifier.fillMaxSize()) {
            // R226 · 三枚操作已上移到系统顶栏，与书名同一排右侧；这里不再单独占一行。
            fun playBook(atId: String?, fromMs: Long?) {
                val list = AudioLibrary.playableItems(c, book.id)
                if (list.isEmpty()) return
                val q = "chapter:${book.id}"
                val ts = list.map { (idx, a) ->
                    Track(a.file, "${book.title} · 第 ${idx + 1} 章",
                        AudioLibrary.chapterStartMs(c, a, idx),
                        id = "chapter:${a.file.absolutePath}")
                }
                val at = if (atId == null) 0
                else ts.indexOfFirst { it.id == atId }.coerceAtLeast(0)
                PlayQueue.setTracks(ts, q)
                PlayQueue.playFrom(at, fromMs, id = q)
                onPlayBook(book.id)
            }
            val canListen = finishedChapters > 0
            val hasResume = resumePos != null && resumePos.positionMs > 5000L
            val queuedHere = !bookRunning && queued.any { it.bookId == book.id }
            val allDone = chapters.isNotEmpty() && finishedChapters >= chapters.size
            val toggle: HubToggle? = when {
                bookRunning -> HubToggle("停下", UiIcon.STOP, HubWarn, HubWarn.copy(alpha = 0.12f))
                queuedHere -> HubToggle("排队中", UiIcon.PROGRESS, HubSub, HubSoft, enabled = false)
                needModels -> HubToggle("导入模型", UiIcon.EXPORT, palette.onPrimary, HubPrimary)
                stalledTask -> HubToggle("接着做", UiIcon.PLAY, palette.onPrimary, HubPrimary)
                allDone -> null
                else -> HubToggle("开始制作", UiIcon.SYNTH, palette.onPrimary, HubPrimary)
            }
            val statusLine: String? = when {
                bookRunning -> "正在做第 ${(liveChapter ?: makingChapter) + 1} 章 · " +
                    "${(bookPct * 100).toInt()}%"
                spaceFull -> "空间不够了，清出一些再接着做"
                stalledTask -> unfinished?.let { "做到 ${it.done * 100 / it.total}%，停下了" }
                else -> null
            }
            // 列表里每一章的下标：展开的那章后面多出网格头、网格行和合成条
            fun itemIndexOf(target: Int): Int {
                var idx = 1
                for (r in ui) {
                    if (r.index == target) return idx
                    idx++
                    if (r.index == shownChapter) {
                        if (chapterSegs.isNotEmpty()) {
                            idx += 1 + chapterSegs.chunked(SEG_GRID_COLUMNS).size
                        }
                        if ((mergeReady[r.index] ?: 0) > 0 || r.audio != null || r.playable ||
                            r.index in unmergedChapters ||
                            (bookRunning && r.index == liveChapter)) idx++
                    }
                }
                return 0
            }
            fun locate(animate: Boolean) {
                val target = liveChapter ?: makingChapter
                EventLog.ui("HUB_LOCATE", "ch=${target + 1} animate=$animate")
                peekChapter = if (bookRunning) null else target
                resplitScope.launch {
                    delay(120)
                    val idx = itemIndexOf(target)
                    if (animate) chapterListState.animateScrollToItem(idx)
                    else chapterListState.scrollToItem(idx)
                }
            }
            // 正在做时进页面，或从首页点进没做完的书，直接停在那一章上
            locateRef.value = { locate(animate = true) }
            var focused by rememberSaveable(book.id) { mutableStateOf(false) }
            LaunchedEffect(book.id, bookRunning, stalledTask, focusRequest, ui.size) {
                if (ui.isEmpty()) return@LaunchedEffect
                if (focusRequest || (!focused && bookRunning)) {
                    focused = true
                    if (bookRunning || stalledTask) locate(animate = false)
                    onFocused()
                }
            }
            LaunchedEffect(bookRunning, stalledTask, liveChapter, finishedChapters) {
                EventLog.ui("HUB_STATE", "running=$bookRunning stalled=$stalledTask " +
                    "live=${liveChapter?.plus(1)} done=$finishedChapters/${chapters.size} " +
                    "phase=${task?.phase} stage=${st.stage} queued=$queuedHere")
            }
            LazyColumn(Modifier.fillMaxSize(), state = chapterListState,
                contentPadding = PaddingValues(bottom = 208.dp)) {
                item(key = "hub_head") {
                    HubHeader(
                        total = chapters.size,
                        finished = finishedChapters,
                        progress = if (bookRunning) bookPct
                                   else if (stalledTask) unfinished!!.done.toFloat() / unfinished.total
                                   else if (chapters.isNotEmpty())
                                       finishedChapters.toFloat() / chapters.size else 0f,
                        statusLine = statusLine,
                        action = toggle,
                        onAction = {
                            EventLog.ui("HUB_PRIMARY", toggle?.label ?: "")
                            hubPrimaryAction()
                        },
                        listenLabel = when {
                            !canListen -> null
                            hasResume -> "接着听 %d:%02d".format(resumePos!!.positionMs / 60000,
                                (resumePos.positionMs / 1000) % 60)
                            else -> "从头听"
                        },
                        onListen = {
                            if (hasResume) playBook(resumePos!!.trackId, resumePos.positionMs)
                            else playBook(null, null)
                        },
                        onRestart = if (hasResume && canListen) ({ playBook(null, null) }) else null,
                        queuedOthers = queued.count { it.bookId != book.id },
                        onQueue = { onOpenTasks() },
                        multi = multiMode,
                        onMulti = { if (multiMode) exitMulti() else multiMode = true }
                    )
                }
                ui.forEach { r ->
                    item(key = "ch_${r.index}") {
                        // R342 · 回看中间态章时，制作章仍要有一键回默认的入口，
                        // 不然实时进度被顶掉就找不回来了。
                        val backToLive = bookRunning && r.index == liveChapter &&
                            shownChapter != liveChapter
                        ChapterRow(
                            // R362 · 四态互斥：只有 liveChapter 是「制作中」，
                            // 其余由 chapterStates 从磁盘 / 任务档案派生。
                            r = if (bookRunning && r.index == liveChapter)
                                r.copy(mark = ChapterMark.MAKING) else r,
                            multi = multiMode, checked = r.index in selected,
                            // R264 · 章名不再承担展开/收起：制作中的那一章自动展开，
                            // 看书交给右侧小眼睛，章行只保留长按菜单。
                            // R304 · 长按就地菜单只在「没进勾选态」时弹：进了勾选态
                            // 就该由底部那张菜单管，长按不再跟它抢操作。
                            onLong = { if (!multiMode) menuChapter = r.index },
                            onToggle = { i ->
                                val on = i !in selected
                                val next = if (on) selected + i else selected - i
                                selected = next
                                multiMode = next.isNotEmpty()
                                EventLog.ui("CH_TOGGLE", "ch=$i on=$on n=${next.size}")
                            },
                            onRead = { openReader(r.index) },
                            onListen = {
                                EventLog.ui("HUB_LISTEN", "ch=${r.index}")
                                playChapter(r.index, single = true)
                            },
                            menuExpanded = menuChapter == r.index,
                            onDismissMenu = { menuChapter = null },
                            onMenuSelect = { enterMulti(r.index) },
                            onMake = {
                                if (r.audio != null || r.playable) redoWholeChapter(r.index)
                                else { selected = setOf(r.index); startAction(HubAction.SYNTH) }
                            },
                            canRedo = r.audio != null || r.playable,
                            busyLabel = mergeBusy
                                ?.takeIf { it.bookId == book.id && it.chapter == r.index }
                                ?.phase,
                            // R342 · 中间态章给「待拼 N 段」回看入口；制作章在回看态
                            // 给「制作中 · 返回」。两枚都只切换展开的那一章。
                            peekHint = when {
                                backToLive -> "回到正在做"
                                // R343 · 判定换成「没固化成章音频且这一章已经动过」，
                                // 不再只看 mergeReady：重做中 / 没重做完时旧 WAV 已删、
                                // 新 WAV 还没落，段数为 0 也必须能展开。
                                r.index in unmergedChapters && r.index != shownChapter ->
                                    when {
                                        redoOf(r.index) > 0 -> "重做 ${redoOf(r.index)} 段"
                                        (mergeReady[r.index] ?: 0) > 0 ->
                                            "${mergeReady[r.index]} 段待合成"
                                        else -> "看分段"
                                    }
                                else -> null
                            },
                            onPeek = {
                                // R342 · 制作中也允许回看中间态章，不再把点击吞掉。
                                exitSegMulti()
                                peekChapter = if (backToLive) null else r.index
                            })
                    }
                    // R333 · 旧形态作废：章名下一行那条整行实心大蓝条，对已完成的章
                    // 也常驻，下面却常常没有小块格子，看着不知道在管哪一章的哪堆声音。
                    // 收尾条改到「这一章的小块区」末尾，跟它要处理的格子同一个视觉块。
                    // R264 · 只给制作中的那一章生成小段区，恒定展开、无收起入口；
                    // R333 · 回看章（关掉自动开关后留着小块、制作已走下一章）也摊开，
                    // 但 shownChapter 仍只取一个，绝不会整本几百章一起铺格子。
                    if (r.index == shownChapter) {
                    if (chapterSegs.isNotEmpty()) item(key = "seg_head_${r.index}") {
                        Box(Modifier.fillMaxWidth().background(HubSoft)) {
                                SegGridHead(chapterSegs, segMulti, segChecked.size,
                                    chapterNo = r.index + 1, running = bookRunning,
                                    spaceFull = spaceFull,
                                    // R443 · 与收尾条 busyHere 同源：只有当前制作章
                                    // 才写「正在往下做」，回看章写「这章待续做」。
                                    isLive = bookRunning && r.index == liveChapter,
                                    // R433 · 章行「已完成」与格子头「已生成 N/M」同源。
                                    chapterDone = shownChapterDone,
                                    onRedo = {
                                        val rows = chapterSegs.filter {
                                            it.index in segChecked && it.hasAudio
                                        }
                                        val t = task?.takeIf { it.bookId == book.id }
                                            ?: TaskResume.byBook(c, book.id)
                                        val work = Workbench.workDir(c, t)
                                        // R333 · 回看章的小块也能勾坏块重做，修完再点收尾条固化。
                                        val ch = shownChapter
                                        when {
                                            rows.isEmpty() -> Toast.makeText(c,
                                                "先勾几个已生成的分段",
                                                Toast.LENGTH_SHORT).show()
                                            work == null -> Toast.makeText(c,
                                                "没找到这本书的制作记录",
                                                Toast.LENGTH_SHORT).show()
                                            else -> {
                                                // R266 · 制作中绝不再排「整章新任务」进队列：
                                                // 那样得等整本跑完才轮到，当前任务一停队列
                                                // 还会永久暂停，看着就像这一章不做了。只标记，
                                                // 由 Producer 主循环在当前段收尾后就地回头重做。
                                                // R297 · 旧做法逐段 markSeg（每段一次 fsync +
                                                // 备份 + rename），勾几十段就把主线程卡死；还会和
                                                // Producer 的 clearRedo 并发覆盖。改成一次批量写、
                                                // 放 IO，界面反馈仍回主线程。
                                                val busyHere = Producer.isBusy()
                                                // R270 · 小块只存在于制作中这一章，此时还没有章级成品，
                                                // 没有任何「旧成品」要撤。拼章后小块会被清掉，
                                                // 已合成的章根本没有小块可操作（要动走整章重做）。
                                                val w = work
                                                val idxs = rows.map { it.index }
                                                val n = rows.size
                                                redoScope.launch {
                                                    withContext(Dispatchers.IO) {
                                                        SegPlan.markSegs(w, idxs)
                                                    }
                                                    EventLog.ui("SEG_REDO",
                                                        "n=$n running=$busyHere")
                                                    exitSegMulti()
                                                    if (!busyHere && ch != null) {
                                                        Producer.enqueueOrStart(c, book, setOf(ch),
                                                            null, Prefs.defaultPerf(c))
                                                        // R412 · 低电被拦时给出原因并跳过成功文案。
                                                        Producer.lastStartError?.let { why ->
                                                            Toast.makeText(c, why,
                                                                Toast.LENGTH_LONG).show()
                                                            return@launch
                                                        }
                                                    }
                                                    localTick++   // 立刻重读 redo.json，格子转琥珀
                                                    // R459 · 制作侧现在只把「当前制作章内」的
                                                    // 标记在当前段收尾后插队重做；回看别的章
                                                    // 勾的块要等主循环做到那一章。旧提示一律
                                                    // 承诺「当前这段做完马上重做」，是误导。
                                                    val sameChapter = ch != null && ch == liveChapter
                                                    Toast.makeText(c,
                                                        if (busyHere && sameChapter)
                                                            "已标记 $n 段（格子转黄）：当前这段做完马上重做，做完变回绿色"
                                                        else if (busyHere)
                                                            "已标记 $n 段（格子转黄）：做到这一章时重做"
                                                        else
                                                            "已标记 $n 段，按当前调音台重新合成",
                                                        Toast.LENGTH_LONG).show()
                                                }
                                            }
                                        }
                                    },
                                    onAll = {
                                        segChecked = chapterSegs.filter { it.hasAudio }
                                            .map { it.index }.toSet()
                                        EventLog.ui("SEG_ALL", "n=${segChecked.size}")
                                    },
                                    onTrial = {
                                        val picked = segChecked.sorted().mapNotNull { i ->
                                            chapterSegs.firstOrNull { it.index == i }?.wav?.let { w ->
                                                // R448 · 与单段试听同口径：全书号 + 本章号双显
                                                Track(w,
                                                    "全书第 ${i + 1} 段 · 本章第 ${i - chapterBase + 1} 段",
                                                    id = "seg:${w.absolutePath}")
                                            }
                                        }
                                        if (picked.isEmpty()) {
                                            Toast.makeText(c, "先勾几个已生成的分段",
                                                Toast.LENGTH_SHORT).show()
                                        } else {
                                            PlayQueue.setTracks(picked, "seg")
                                            PlayQueue.playFrom(0, id = "seg")
                                            EventLog.ui("SEG_TRIAL_PICKED", "n=${picked.size}")
                                            exitSegMulti()
                                        }
                                    },
                                    onDelete = {
                                        val files = segChecked.sorted()
                                            .mapNotNull { i ->
                                                chapterSegs.firstOrNull { it.index == i }?.wav
                                            }
                                        if (files.isEmpty()) {
                                            Toast.makeText(c, "先勾几个已生成的分段",
                                                Toast.LENGTH_SHORT).show()
                                        } else {
                                            EventLog.ui("SEG_DELETE_ASK", "n=${files.size}")
                                            confirmSegDel = files
                                            exitSegMulti()
                                        }
                                    })
                        }
                    }
                    // R287 · 恢复 R155「按行拆成父列表独立 item」：R264 曾把几百行
                    // 格子塞进一个 item 全量组合，长章滚动/每次刷新都必卡。
                    items(chapterSegs.chunked(SEG_GRID_COLUMNS),
                        key = { row -> "seg_row_${r.index}_${row.first().index}" }) { row ->
                        Box(Modifier.fillMaxWidth().background(HubSoft)) {
                            ChapterSegGrid(
                                row = row, pq = pqSeg, base = chapterBase,
                                multi = segMulti, checked = segChecked,
                                busyIndex = segBusyIndex,
                                onLong = { i -> segMulti = true; segChecked = setOf(i) },
                                onToggle = { i ->
                                    segChecked = if (i in segChecked) segChecked - i
                                                else segChecked + i
                                },
                                onTap = { sg -> tapSeg(sg) })
                        }
                    }
                    // R333 · 收尾条跟上面那一堆小块同一个视觉块（HubSoft 连续），
                    // 不再是章名下一行孤零零一整条实心主按钮；只在真有小块 / 正在拼时出。
                    // R361 · 这枚开关只影响「小块删不删」，不改章已完成的事实。
                    val keepSegs = !Prefs.autoDeleteSegsAfterMerge(c)
                    val readyHere = mergeReady[r.index] ?: 0
                    val hasDone = r.audio != null || r.playable
                    val redoHere = hubByChapter[r.index].orEmpty()
                        .count { "seg:${it.index}" in redoKeys }
                    val phaseHere = mergeBusy
                        ?.takeIf { it.bookId == book.id && it.chapter == r.index }
                        ?.phase
                    // R401 · 主按钮已是「继续制作 / 断点续做」＝已暂停时，
                    // 不能再写「这一章还在制作中」。只有真在跑或在拼才算 busy。
                    val busyHere = (bookRunning && r.index == liveChapter)
                        || mergingChapter == r.index || phaseHere != null
                    val unmergedHere = r.index in unmergedChapters
                    val canMerge = readyHere > 0 && redoHere == 0 && !busyHere && !spaceFull
                    // R361 · 章已固化、按设置留着小块时，这些小块只是留档不是「待拼」：
                    // 别说成「把上面这些小块做成一个章音频」，免得以为还没拼过。
                    val keepSegsHere = keepSegs && hasDone && readyHere > 0 && !busyHere
                    val status = when {
                        spaceFull -> "空间不够了，清出一些再合成整章"
                        keepSegsHere -> "整章做好了，分段按设置保留着"
                        phaseHere != null -> phaseHere
                        mergingChapter == r.index -> "正在合成整章…"
                        // R456 · 12-20 16:22 截图：151 章章音频 06:11 已 M4A_OK 并清过 47 块，
                        // 16:21 主循环按 R444 半成品章认领在补 31~47 留档小块（seed=100 差=0），
                        // 网格头按 R433 已写「章音频已拼好，缺的是留档小块」，收尾条却因
                        // busyHere（真在跑）落进「做完再拼」——章音频明明好了，还让用户等拼章。
                        // 只把「已固化 + 仍在补散块」这一态从 busyHere 里分出来，
                        // busyHere 定义 / keepSegsHere / canMerge / 判定链一律不动。
                        hasDone && busyHere -> "整章已经能听，分段还在补齐"
                        busyHere -> "这一章还在做，做完再合成"
                        redoHere > 0 -> "有 $redoHere 段要重做，做完再合成"
                        // R343 · 重做中的段旧 WAV 已删、新 WAV 还没落时 readyHere 为 0，
                        // 收尾条不能跟着消失：按钮置灰但写明在等什么，小块原样摊开。
                        readyHere == 0 && unmergedHere ->
                            "分段还在重做，补齐后再合成"
                        readyHere == 0 -> "这一章还没有分段"
                        else -> "$readyHere 段做好了，可以合成整章"
                    }
                    if (readyHere > 0 || hasDone || busyHere || unmergedHere) {
                        item(key = "merge_footer_${r.index}") {
                            MergeChapterFooter(
                                label = if (hasDone) "重新合成" else "合成整章",
                                status = status, enabled = canMerge, busy = busyHere,
                                onClick = {
                                    // R333 · 点下去当场锁这一章，不等状态回流，防连点
                                    // 把同一章重复拼 / 转码、重复删内部 WAV。
                                    if (mergingChapter == null) {
                                        mergingChapter = r.index
                                        redoScope.launch {
                                            // R335 · 磁盘 / 转码抛异常时也必须解锁，否则这一章
                                            // 永久转圈，连别章的拼章入口都被这把锁挡住。
                                            try {
                                                val parts = withContext(Dispatchers.IO) {
                                                    filesOf(r.index).first
                                                }
                                                val rr = if (parts.isEmpty()) null
                                                else withContext(Dispatchers.IO) {
                                                    AudioOps.mergeChapter(c, book.id, book.title,
                                                        r.index, parts,
                                                        gapMs = Prefs.defaultPerf(c).gapMs,
                                                        declickMs = Prefs.mergeDeclickMs(c))
                                                }
                                                Toast.makeText(c,
                                                    if (rr == null) "这一章还没有做好的分段"
                                                    else if (rr.ok) rr.reason.ifBlank { "整章合成好了" }
                                                    else rr.reason, Toast.LENGTH_LONG).show()
                                            } catch (t: Throwable) {
                                                EventLog.log(EventLog.Kind.MODEL, "MERGE_MANUAL_FAIL",
                                                    "ch=${r.index} msg=${EventLog.safe(t.message ?: "")}")
                                                Toast.makeText(c, "没合成成功，分段都还在，可以再试一次",
                                                    Toast.LENGTH_LONG).show()
                                            } finally {
                                                mergingChapter = null
                                                localTick++
                                            }
                                        }
                                    }
                                })
                        }
                    }
                    }
                }
            }
        }

        // 章节多选：合成 + 调音 + 单章成品操作，全在这一条胶囊里。
        // R171 · 条件从「有勾选」放宽到「在勾选态」：全取消勾选后条子不再凭空
        // 消失，用户始终看得见「取消」，按返回也能退（BackHandler 已接）。
        // R255 · 长按小菜单弹出时收起底部批量条，两者不同时出现，不抢操作。
        // 已勾选的章不丢（selected 不清），菜单一关条子回来。
        // 正在做的那章滚出屏幕时，给一个一键回去的定位键
        val makingTarget = liveChapter ?: makingChapter
        val offscreen by remember(makingTarget) {
            derivedStateOf {
                chapterListState.layoutInfo.visibleItemsInfo.none { it.key == "ch_$makingTarget" }
            }
        }
        if (!multiMode && offscreen && ((st.running && task?.bookId == book.id) || stalledTask)) {
            LocateButton(Modifier.align(Alignment.BottomEnd)
                .padding(end = 16.dp, bottom = 20.dp)) { locateRef.value?.invoke() }
        }
        if (multiMode && menuChapter == null) {
            MultiSelectBar(
                count = selected.size,
                onSelectAll = {
                    // R304 · 点一下全选、再点一下反选取消打勾。
                    // 原来永远是全选，勾满了想一次清掉只能逐章点回去。
                    selected = if (ui.isNotEmpty() && selected.size == ui.size)
                        emptySet() else ui.indices.toSet()
                    EventLog.ui("MULTI_ALL", "n=${selected.size}")
                },
                onCancel = { exitMulti() },
                allLabel = if (ui.isNotEmpty() && selected.size == ui.size)
                    "取消全选" else "全选章节",
                showCount = false,
                // R365 · 一排纯图标：主按钮恒在，没勾选时只置灰，不换排。
                // R304 · 这张菜单不带「已选多少章」，也不重复摆调音台 / 制作设置
                //（右上角已有），只管选中的这几章本身。
                primaryLabel = if (selected.isEmpty()) "制作" else "制作 ${selected.size} 章",
                primaryEnabled = selected.isNotEmpty(),
                onPrimary = { startAction(HubAction.SYNTH) },
                primaryIcon = UiIcon.SYNTH,
                modifier = Modifier.align(Alignment.BottomCenter)
            ) {
                if (selected.isNotEmpty()) {
                    // R315 · 主按钮之外只留两枚（导出 / 删除），拼章、
                    // 转码、另存收进「导出与另存」二级菜单，四个能力一条没丢。
                    // R365 · 两枚都换成纯图标、与主按钮同一排；下拉菜单的锚点
                    // 仍挂在带 weight 的 Box 上，窄屏不会再挤掉任何一枚。
                    Box(Modifier.weight(1f)) {
                        IconChip("导出", UiIcon.EXPORT,
                            onClick = {
                                if (selected.size > 1) exportMany() else exportMenu = true
                            },
                            modifier = Modifier.fillMaxWidth())
                        DropdownMenu(expanded = exportMenu,
                            onDismissRequest = { exportMenu = false }) {
                            val i = selected.firstOrNull()
                            val has = i?.let { idx ->
                                ui.getOrNull(idx)?.let { it.audio != null || it.playable }
                            } ?: false
                            if (i != null && has) {
                                DropdownMenuItem(leadingIcon = { UiIconGlyph(UiIcon.MERGE, HubPrimary, glyphSize = 18.dp) },
                                    text = { Text("合成整章", fontSize = 13.sp) },
                                    onClick = {
                                        exportMenu = false
                                        // R334 · 和收尾条同一个闸：待重做的坏块没消化、
                                        // 正在制作 / 正在拼、刚点过，都不许再固化；
                                        // 拼接 + 转码是重活，一律进 IO，别卡住界面线程。
                                        val pendingHere = hubByChapter[i].orEmpty()
                                            .count { "seg:${it.index}" in redoKeys }
                                        val busyHere = (st.running && i == liveChapter)
                                            || mergingChapter == i
                                            || mergeBusy?.takeIf {
                                                it.bookId == book.id && it.chapter == i
                                            } != null
                                        when {
                                            // R456 · 此分支本就只在 has（章音频已生成）时进来，
                                            // 旧 toast 却写「做完再拼」，与收尾条同一处口径矛盾，一并收掉。
                                            busyHere -> Toast.makeText(c,
                                                "整章已经能听，分段还在补齐",
                                                Toast.LENGTH_SHORT).show()
                                            pendingHere > 0 -> Toast.makeText(c,
                                                "有 $pendingHere 段要重做，做完再合成",
                                                Toast.LENGTH_SHORT).show()
                                            mergingChapter == null -> {
                                                mergingChapter = i
                                                redoScope.launch {
                                                    // R335 · 与收尾条同一条兜底：异常也要解锁并退出多选，
                                                    // 不能让一章的失败把整本拼章入口锁死。
                                                    try {
                                                        val parts = withContext(Dispatchers.IO) {
                                                            filesOf(i).first
                                                        }
                                                        val rr = if (parts.isEmpty()) null
                                                        else withContext(Dispatchers.IO) {
                                                            AudioOps.mergeChapter(c, book.id,
                                                                book.title, i, parts,
                                                                gapMs = Prefs.defaultPerf(c).gapMs,
                                                                declickMs = Prefs.mergeDeclickMs(c))
                                                        }
                                                        Toast.makeText(c,
                                                            if (rr == null) "这一章还没有做好的分段"
                                                            else if (rr.ok) rr.reason.ifBlank { "整章合成好了" }
                                                            else rr.reason, Toast.LENGTH_LONG).show()
                                                    } catch (t: Throwable) {
                                                        EventLog.log(EventLog.Kind.MODEL,
                                                            "MERGE_MENU_FAIL",
                                                            "ch=$i msg=${EventLog.safe(t.message ?: "")}")
                                                        Toast.makeText(c,
                                                            "没合成成功，分段都还在，可以再试一次",
                                                            Toast.LENGTH_LONG).show()
                                                    } finally {
                                                        mergingChapter = null
                                                        exitMulti(); localTick++
                                                    }
                                                }
                                            }
                                        }
                                    })
                                // R308 · 成品形态按真实文件来：M4A 只给「另存 M4A」，
                                // 转码失败回落的 WAV 仍保留「另存 WAV / 转 M4A」手动兜底。
                                val isM4a = ui.firstOrNull { it.index == i }?.audio?.file
                                    ?.name?.endsWith(".m4a", ignoreCase = true) == true
                                if (isM4a) {
                                    DropdownMenuItem(leadingIcon = { UiIconGlyph(UiIcon.M4A, HubPrimary, glyphSize = 18.dp) },
                                    text = { Text("另存 M4A", fontSize = 13.sp) },
                                        onClick = {
                                            exportMenu = false
                                            resplitScope.launch { val src = withContext(Dispatchers.IO) { srcOf(i) }
                                            if (src != null) {
                                                pendingSrc = src; saveM4a.launch("chapter.m4a")
                                            } else Toast.makeText(c, "这一章还没有可导出的音频",
                                                Toast.LENGTH_SHORT).show()
                                            exitMulti() }
                                        })
                                } else {
                                    DropdownMenuItem(leadingIcon = { UiIconGlyph(UiIcon.WAV, HubPrimary, glyphSize = 18.dp) },
                                    text = { Text("另存 WAV", fontSize = 13.sp) },
                                        onClick = {
                                            exportMenu = false
                                            resplitScope.launch { val src = withContext(Dispatchers.IO) { srcOf(i) }
                                            if (src != null) { pendingSrc = src; saveWav.launch("chapter.wav") }
                                            else Toast.makeText(c, "这一章还没有可导出的音频",
                                                Toast.LENGTH_SHORT).show()
                                            exitMulti() }
                                        })
                                    DropdownMenuItem(leadingIcon = { UiIconGlyph(UiIcon.M4A, HubPrimary, glyphSize = 18.dp) },
                                    text = { Text("转 M4A", fontSize = 13.sp) },
                                        onClick = {
                                            exportMenu = false
                                            resplitScope.launch { val src = withContext(Dispatchers.IO) { srcOf(i) }
                                            if (src != null) { pendingSrc = src; saveM4a.launch("chapter.m4a") }
                                            else Toast.makeText(c, "这一章还没有可转的音频",
                                                Toast.LENGTH_SHORT).show()
                                            exitMulti() }
                                        })
                                }
                            } else {
                                // R342 · 中间态章（小块还在、没拼没转码）不该只给一句死话：
                                // 点一下摊开这一章的小块区，收尾条「拼接并转码」与
                                // 小块重做 / 导出入口就都在了，不用满页找。
                                val pending = i?.let { mergeReady[it] ?: 0 } ?: 0
                                // R343 · 只看 pending 会在「重做中 / 没重做完」时把这一项
                                // 变成一句点不动的死话；中间态章一律能展开去处理。
                                val unmergedHere = i != null && i in unmergedChapters
                                DropdownMenuItem(
                                    enabled = pending > 0 || unmergedHere,
                                    text = {
                                        Text(if (pending > 0)
                                            "有 $pending 段分段，点开合成整章"
                                        else if (unmergedHere)
                                            "分段还在重做，点开看看"
                                        else "这一章还没有可导出的音频",
                                            fontSize = 12.sp, color = HubSub)
                                    },
                                    onClick = {
                                        exportMenu = false
                                        if (i != null) {
                                            exitMulti()
                                            exitSegMulti()
                                            peekChapter = i
                                        }
                                    })
                            }
                        }
                    }
                    IconChip("删除选中音频", UiIcon.DELETE, caption = "删除", danger = true, onClick = {
                        confirmChDel = selected.associateWith { filesOf(it) }
                    }, modifier = Modifier.weight(1f))
                }
            }
        }

        // R315 · 目录页就地任务浮窗整段撤掉（R298 口径到这轮才真正落干净）：
        // 队列的查看 / 移除统一从主页右上角进全局任务页，目录页不再弹、
        // 不再摆第二枚任务按钮；顶部只留一行不可点的排队状态。

        // R298 · 目录页就地任务看板撤掉：任务统一从主页右上角那枚进全局任务页，
        // 不再在书里弹浮层、也不再挂第二枚任务按钮。

        // 删小段：二次确认 → IO 删除 → 索引记账 → 重读，分段计划保留。
        confirmSegDel?.let { files ->
            AlertDialog(
                onDismissRequest = { confirmSegDel = null },
                title = { Text("删除这 ${files.size} 个分段？", fontSize = 15.sp,
                    fontWeight = FontWeight.Bold) },
                text = {
                    // R233 · 旧文案「下次续跑会按原顺序重新生成」与用户意图相反：
                    // 删掉的段就是不要了，从此不参与合成，也不参与拼接。
                    Text("删掉的分段以后不再参与合成，已经合成好的整章不受影响。",
                        fontSize = 13.sp, color = HubSub)
                },
                confirmButton = {
                    TextButton(onClick = {
                        EventLog.ui("SEG_DELETE", "n=${files.size}")
                        resplitScope.launch(Dispatchers.IO) {
                            val killedPaths = files.map { it.absolutePath }
                            val failed = AudioOps.deleteAll(files)
                            AudioTree.forget(c, killedPaths)
                            // R233 · 单独记一笔：合成循环与自动拼章都靠它排除这些段
                            val dropped = SegDrops.mark(c, book.id, files)
                            EventLog.log(EventLog.Kind.PIPELINE, "SEG_DROPPED",
                                "n=${files.size} · booked=$dropped")
                            withContext(Dispatchers.Main) {
                                PlayQueue.release()
                                confirmSegDel = null
                                localTick++
                                Toast.makeText(c,
                                    if (failed > 0) "有 $failed 个没删干净"
                                    else "已删除 ${files.size} 个分段",
                                    Toast.LENGTH_SHORT).show()
                            }
                        }
                    }) { Text("删除", fontSize = 13.sp, color = HubWarn) }
                },
                dismissButton = {
                    TextButton(onClick = { confirmSegDel = null }) {
                        Text("取消", fontSize = 13.sp)
                    }
                }
            )
        }

        // 删除章级成品：一次确认，逐章清文件与索引（从原第三列搬来）。
        confirmChDel?.let { all ->
            AlertDialog(
                onDismissRequest = { confirmChDel = null },
                title = { Text("删除选中的 ${all.size} 章音频？", fontSize = 15.sp,
                    fontWeight = FontWeight.Bold) },
                text = { Text("共 ${all.values.sumOf {
                        it.first.size + (if (it.second != null) 1 else 0) }} 个文件，不能恢复；" +
                    "没拼过的章，下次续跑会重新生成这些段。", fontSize = 13.sp) },
                confirmButton = {
                    TextButton(onClick = {
                        var failed = 0
                        all.forEach { (i, files) ->
                            val (segs, merged) = files
                            val killedPaths = segs.map { it.absolutePath }
                            failed += AudioOps.deleteAll(segs)
                            merged?.let { if (!AudioOps.deleteMerged(c, it)) failed++ }
                            AudioTree.forget(c, killedPaths)
                            AudioTree.clearDone(c, book.id, i)
                        }
                        PlayQueue.release()
                        Toast.makeText(c, if (failed > 0) "有 $failed 个没删干净"
                            else "已删除 ${all.size} 章的音频", Toast.LENGTH_SHORT).show()
                        confirmChDel = null
                        exitMulti(); localTick++
                    }) { Text("删除", color = HubWarn) }
                },
                dismissButton = {
                    TextButton(onClick = { confirmChDel = null }) { Text("取消") }
                }
            )
        }

        val p = pane
        if (p != null) {
            when (p) {
                is Pane.Reader -> ReaderPane(c, book, chapters, p.i, { pane = null },
                    { next -> openReader(next) })
            }
        }

        // 重新分章：先预览章数与头尾标题，确认才应用（成熟阅读器的闭环）。
        // R340 · 图 18 重新设计。看一眼旧形态：标题「重新分章」+ 一行
        // 「当前 3 章 → 识别 338 章」+ 三行灰点 + 一整块橙色长句 + 实心
        // 「应用」主按钮 —— 章号重排、分段作废这么重的事，视觉权重跟
        // 「保存」没区别；预览只列 3 条不说这是头尾样例；按钮禁用时没有
        // 任何解释；识别阶段一行字加一大片空白。只重排呈现，逻辑一字没动。
        if (showResplit) {
            val pv = resplitPreview
            val bookBusy = (st.running && task?.bookId == book.id) ||
                Producer.isBusyForBook(book.id)
            AlertDialog(
                onDismissRequest = { showResplit = false },
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        // R340 · 警示三角画出来，不是把一个汉字放大当图标
                        Canvas(Modifier.size(20.dp)) {
                            val tri = Path().apply {
                                moveTo(size.width / 2, 1.dp.toPx())
                                lineTo(size.width - 1.dp.toPx(), size.height - 1.dp.toPx())
                                lineTo(1.dp.toPx(), size.height - 1.dp.toPx())
                                close()
                            }
                            drawPath(tri, color = HubWarn,
                                style = Stroke(width = 2.dp.toPx(),
                                    cap = StrokeCap.Round, join = StrokeJoin.Round))
                            drawLine(HubWarn,
                                Offset(size.width / 2, size.height * 0.38f),
                                Offset(size.width / 2, size.height * 0.66f),
                                2.dp.toPx(), StrokeCap.Round)
                            drawCircle(HubWarn, 1.2f.dp.toPx(),
                                Offset(size.width / 2, size.height * 0.80f))
                        }
                        Spacer(Modifier.width(10.dp))
                        Column {
                            Text("重新分章", fontSize = 16.sp, fontWeight = FontWeight.Bold)
                            Text("章号会重排，已做好的分段要重来",
                                fontSize = 12.sp, color = HubWarn)
                        }
                    }
                },
                text = {
                    Column {
                        if (resplitBusy || pv == null) {
                            // R340 · 识别阶段不再「一行字 + 一大片空白」
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                CircularProgressIndicator(Modifier.size(16.dp),
                                    strokeWidth = 2.dp, color = HubPrimary)
                                Spacer(Modifier.width(8.dp))
                                Text("正在按这本书的格式找章节…",
                                    fontSize = 12.sp, color = HubSub)
                            }
                            Spacer(Modifier.height(10.dp))
                            listOf(0.92f, 0.72f, 0.84f).forEach { w ->
                                Box(Modifier.padding(vertical = 4.dp)
                                    .fillMaxWidth(w).height(12.dp)
                                    .background(HubGrey.copy(alpha = 0.20f),
                                        RoundedCornerShape(6.dp)))
                            }
                        } else {
                            val newCount = pv.second.first
                            // R340 ① 规则来源：R339 之后预览与确认是同一份章表
                            Box(Modifier.fillMaxWidth()
                                .background(HubSoft.copy(alpha = 0.50f), RoundedCornerShape(12.dp))
                                .padding(10.dp)) {
                                Column {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text("识别依据", fontSize = 12.sp, color = HubSub,
                                            modifier = Modifier.weight(1f))
                                        Text(ChapterPlan.ruleName(pv.first), fontSize = 12.sp,
                                            fontWeight = FontWeight.Bold, color = HubPrimary)
                                    }
                                    Spacer(Modifier.height(4.dp))
                                    Text("预览与确认用的是同一份章表",
                                        fontSize = 12.sp, color = HubSub)
                                }
                            }
                            Spacer(Modifier.height(8.dp))
                            // R340 ② 章数对比：现在几章 → 将变成几章，变化就明说
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("现在 ${chapters.size} 章", fontSize = 13.sp, color = HubSub)
                                Text("  →  ", fontSize = 13.sp, color = HubSub)
                                Text("将变成 $newCount 章", fontSize = 14.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = if (newCount != chapters.size) HubWarn else palette.text)
                            }
                            Spacer(Modifier.height(8.dp))
                            // R340 ③ 章表预览：说清只列头尾，行数跟真实章表走
                            Box(Modifier.fillMaxWidth()
                                .background(HubGrey.copy(alpha = 0.12f), RoundedCornerShape(12.dp))
                                .padding(10.dp)) {
                                Column {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text("按这份章表排下来", fontSize = 12.sp,
                                            fontWeight = FontWeight.Bold, color = palette.text,
                                            modifier = Modifier.weight(1f))
                                        Text("只列开头和结尾", fontSize = 12.sp, color = HubSub)
                                    }
                                    Spacer(Modifier.height(6.dp))
                                    pv.second.second.forEach {
                                        Text("· $it", fontSize = 12.sp,
                                            color = palette.text, maxLines = 1)
                                    }
                                }
                            }
                        }
                        Spacer(Modifier.height(10.dp))
                        // R340 ④ 后果拆成三行短句，原文一句没丢：
                        // 章号会变 / 分段作废 / 成品仍可听 / 原书文字不动。
                        Box(Modifier.fillMaxWidth()
                            .background(HubWarn.copy(alpha = 0.08f), RoundedCornerShape(12.dp))
                            .padding(10.dp)) {
                            Column {
                                Text("分段音频作废，要重新做", fontSize = 12.sp, color = HubWarn)
                                Text("旧任务需重新选章", fontSize = 12.sp, color = HubWarn)
                                Text("已拼好的章音频、原书文字不动",
                                    fontSize = 12.sp, color = HubGood)
                            }
                        }
                        // R340 ⑤ 按钮禁用时说清为什么，不再是一枚点不动的死按钮
                        if (bookBusy) {
                            Spacer(Modifier.height(8.dp))
                            Text("这本书正在制作或收尾时先等它停稳；别的书在制作不影响。",
                                fontSize = 12.sp, color = HubSub)
                            Text("先停稳才能重新分章", fontSize = 12.sp, color = HubWarn)
                        }
                    }
                },
                confirmButton = {
                    TextButton(enabled = pv != null && !bookBusy, onClick = {
                        showResplit = false
                        resplitScope.launch {
                            val rr = withContext(Dispatchers.IO) {
                                runCatching { ChapterPlan.refresh(c, book) }
                            }
                            val err = rr.exceptionOrNull()
                            if (err != null) {
                                Toast.makeText(c, err.message ?: "重新分章失败",
                                    Toast.LENGTH_LONG).show()
                            } else {
                                val (rid, n) = rr.getOrThrow()
                                planTick++
                                Toast.makeText(c,
                                    "已按${ChapterPlan.ruleName(rid)}重新分为 $n 章 · 旧任务请重新选章",
                                    Toast.LENGTH_LONG).show()
                                EventLog.log(EventLog.Kind.MODEL, "CHAPTER_RESPLIT",
                                    "书=${EventLog.safe(book.title)} 规则=$rid 章数=$n")
                            }
                        }
                    }) {
                        Text("确认重新分章", fontSize = 13.sp,
                            fontWeight = FontWeight.Bold, color = HubWarn)
                    }
                },
                dismissButton = {
                    TextButton(onClick = { showResplit = false }) {
                        Text("取消", fontSize = 13.sp, color = HubSub)
                    }
                }
            )
        }
    }
}

/** 顶部卡片：进度、当前状态、一枚开停按钮；能听时给一枚大的收听键。 */
@Composable
private fun HubHeader(
    total: Int, finished: Int, progress: Float, statusLine: String?,
    action: HubToggle?, onAction: () -> Unit,
    listenLabel: String?, onListen: () -> Unit, onRestart: (() -> Unit)?,
    queuedOthers: Int, onQueue: () -> Unit,
    multi: Boolean, onMulti: () -> Unit
) {
    val shape = RoundedCornerShape(HiCardRadius)
    Column(Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 4.dp)
            .clip(shape).background(HubCard)
            .border(1.dp, HubLine, shape)
            .padding(horizontal = 16.dp, vertical = 14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(if (total > 0 && finished >= total) "整本做好了"
                         else "做好 $finished / $total 章",
                        fontSize = 18.sp, fontWeight = FontWeight.Bold, color = palette.text)
                    if (statusLine != null) {
                        Spacer(Modifier.height(2.dp))
                        Text(statusLine, fontSize = 13.sp, color = HubSub, maxLines = 2)
                    }
                }
                if (action != null) {
                    Spacer(Modifier.width(10.dp))
                    Row(Modifier.height(38.dp).clip(RoundedCornerShape(50))
                        .background(action.background)
                        .clickable(enabled = action.enabled) { onAction() }
                        .padding(horizontal = 14.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        UiIconGlyph(action.icon, action.foreground, 16.dp)
                        Spacer(Modifier.width(6.dp))
                        Text(action.label, fontSize = 14.sp, fontWeight = FontWeight.Bold,
                            color = action.foreground, maxLines = 1)
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
            ProgressLine(progress, HubPrimary, HubSoft)
            if (listenLabel != null) {
                Spacer(Modifier.height(12.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    HubButton(listenLabel, UiIcon.LISTEN, palette.onPrimary, HubPrimary,
                        true, Modifier.weight(1f), onListen)
                    if (onRestart != null) {
                        Spacer(Modifier.width(6.dp))
                        TextButton(onClick = onRestart) { Text("从头听", fontSize = 14.sp) }
                    }
                }
            }
        }
        if (queuedOthers > 0) {
            Text("另有 $queuedOthers 本在排队 ›", fontSize = 13.sp, color = HubPrimary,
                modifier = Modifier.fillMaxWidth().clickable { onQueue() }
                    .padding(horizontal = 30.dp, vertical = 6.dp))
        }
        Row(Modifier.fillMaxWidth().padding(start = 22.dp, end = 10.dp, top = 2.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("目录", style = MaterialTheme.typography.titleMedium, color = palette.text,
                modifier = Modifier.weight(1f))
            TextButton(onClick = onMulti) {
                Text(if (multi) "完成" else "选择章节", fontSize = 13.sp)
            }
        }
    }
}

/** 开始 / 停下 / 接着做 是同一枚按钮的几种状态。 */
private class HubToggle(val label: String, val icon: UiIcon, val foreground: Color,
                        val background: Color, val enabled: Boolean = true)

@Composable
private fun HubButton(label: String, icon: UiIcon, fg: Color, bg: Color, enabled: Boolean,
                      mod: Modifier, onClick: () -> Unit) {
    Row(mod.height(46.dp).clip(RoundedCornerShape(14.dp))
        .background(if (enabled) bg else HubLine)
        .clickable(enabled = enabled) { onClick() },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center) {
        UiIconGlyph(icon, if (enabled) fg else HubSub, 18.dp)
        Spacer(Modifier.width(8.dp))
        Text(label, fontSize = 15.sp, fontWeight = FontWeight.Bold,
            color = if (enabled) fg else HubSub, maxLines = 1)
    }
}

@Composable
private fun ChapterRow(
    r: ChapterUi, multi: Boolean, checked: Boolean,
    onLong: () -> Unit, onToggle: (Int) -> Unit,
    onRead: () -> Unit, onListen: () -> Unit,
    menuExpanded: Boolean, onDismissMenu: () -> Unit, onMenuSelect: () -> Unit,
    onMake: () -> Unit, canRedo: Boolean,
    busyLabel: String? = null,
    peekHint: String? = null, onPeek: () -> Unit = {}
) {
    val p = r.synthesized?.coerceIn(0f, 1f)
    val ready = r.audio != null || r.playable
    val making = r.mark == ChapterMark.MAKING
    Box(Modifier.fillMaxWidth()) {
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 68.dp)
                .background(if (making || checked) HubSoft else Color.Transparent)
                .pointerInput(r.index, multi, checked) {
                    detectTapGestures(
                        onLongPress = { onLong() },
                        onTap = { if (multi) onToggle(r.index) else onRead() }
                    )
                }
                .padding(start = 14.dp, end = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            // 章号圆块兼勾选框：点一下就勾上
            Box(Modifier.size(42.dp).clickable { onToggle(r.index) },
                contentAlignment = Alignment.Center) {
                if (multi) {
                    SelectBox(checked = checked, tint = HubPrimary,
                        boxColor = HubCard, modifier = Modifier.size(24.dp))
                } else {
                    Box(Modifier.size(36.dp).background(
                        when {
                            ready -> HubGood.copy(alpha = 0.14f)
                            making -> HubPrimary.copy(alpha = 0.16f)
                            else -> HubLine.copy(alpha = 0.7f)
                        }, RoundedCornerShape(12.dp)),
                        contentAlignment = Alignment.Center) {
                        Text("${r.index + 1}", fontSize = 13.sp, fontWeight = FontWeight.Bold,
                            color = when {
                                ready -> HubGood
                                making -> HubPrimary
                                else -> HubSub
                            })
                    }
                }
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                Text(r.title, fontSize = 15.sp, maxLines = 1,
                    overflow = TextOverflow.Ellipsis, color = palette.text,
                    fontWeight = if (making) FontWeight.Bold else FontWeight.Medium)
                Spacer(Modifier.height(3.dp))
                Text(
                    when {
                        making -> "正在做" + (p?.takeIf { it > 0f }
                            ?.let { " · ${(it * 100).toInt()}%" } ?: "")
                        ready -> "可以听了 · ${r.chars} 字"
                        r.mark == ChapterMark.SCOPED ->
                            (if (r.stalled) "还没做完 · " else "排队中 · ") + "${r.chars} 字"
                        else -> "${r.chars} 字"
                    },
                    fontSize = 12.sp, maxLines = 1,
                    color = when { making -> HubPrimary; ready -> HubGood; else -> HubSub })
            }
            if (peekHint != null) {
                Box(Modifier.height(32.dp).clip(RoundedCornerShape(50))
                    .background(HubSoft)
                    .clickable { onPeek() }
                    .padding(horizontal = 12.dp),
                    contentAlignment = Alignment.Center) {
                    Text(peekHint, fontSize = 12.sp, maxLines = 1, color = HubPrimary)
                }
                Spacer(Modifier.width(4.dp))
            }
            if (ready) {
                IconButton(onClick = onListen) {
                    Box(Modifier.size(36.dp).background(HubSoft, RoundedCornerShape(50)),
                        contentAlignment = Alignment.Center) {
                        UiIconGlyph(UiIcon.PLAY, HubPrimary, 16.dp)
                    }
                }
            } else if (making) {
                Box(Modifier.size(48.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp,
                        color = HubPrimary)
                }
            }
        }
        if (p != null && p > 0f && p < 1f) {
            Box(Modifier.padding(start = 66.dp, end = 16.dp, bottom = 6.dp)) {
                ProgressLine(p, HubPrimary, HubLine, 3.dp)
            }
        }
        Box(Modifier.padding(start = 66.dp)) { HubDivider() }
    }
    if (busyLabel != null) {
        Box(Modifier.matchParentSize()
            .background(HubCard.copy(alpha = 0.85f))
            .clickable(enabled = false) { },
            contentAlignment = Alignment.Center) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp,
                    color = HubPrimary)
                Spacer(Modifier.width(8.dp))
                Text(busyLabel, fontSize = 13.sp, fontWeight = FontWeight.Bold,
                    color = HubPrimary)
            }
        }
    }
    DropdownMenu(expanded = menuExpanded, onDismissRequest = onDismissMenu) {
        @Composable
        fun item(label: String, icon: UiIcon, action: () -> Unit) {
            DropdownMenuItem(
                leadingIcon = { UiIconGlyph(icon, HubPrimary, 18.dp) },
                text = { Text(label, fontSize = 14.sp) },
                onClick = { onDismissMenu(); action() })
        }
        if (ready) item("听这一章", UiIcon.LISTEN, onListen)
        item("看原文", UiIcon.TEXT, onRead)
        item(if (canRedo) "重做这一章" else "做这一章", UiIcon.SYNTH, onMake)
        if (peekHint != null) item("看分段", UiIcon.QUEUE, onPeek)
        item("多选", UiIcon.ALL, onMenuSelect)
    }
    }
}

@Composable
private fun MergeChapterFooter(label: String, status: String,
                               enabled: Boolean, busy: Boolean,
                               onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(HubCard)
        .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            // R370 · 状态是注释级、按钮是分区级，收尾条不再两块字一样大。
            Text(status, fontSize = HiCaptionSp, maxLines = 2,
                color = if (busy) HubPrimary
                        else if (enabled) palette.text else HubWarn)
        }
        Spacer(Modifier.width(10.dp))
        if (busy) {
            CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp,
                color = HubPrimary)
        } else {
            Box(Modifier.height(40.dp)
                .background(if (enabled) HubPrimary else HubGrey.copy(alpha = 0.35f),
                    RoundedCornerShape(50))
                .clickable(enabled = enabled) { onClick() }
                .padding(horizontal = 14.dp),
                contentAlignment = Alignment.Center) {
                Text(label, fontSize = HiSectionSp, fontWeight = FontWeight.Bold,
                    color = if (enabled) palette.onPrimary else HubSub)
            }
        }
    }
}

@Composable
private fun SegGridHead(
    segs: List<SegRow>, multi: Boolean, picked: Int,
    chapterNo: Int, running: Boolean, spaceFull: Boolean,
    // R443 · 两张 1.1.80 后真机截图实证：制作中回看「第 5 章」，网格头仍写
    //「正在往下做」，顶部却写「正在制作第 6 章」。旧实现只接全局 bookRunning，
    // 不区分这一章是不是当前制作章，用户会以为回看的那章还在做。
    // 与收尾条 busyHere（r.index == liveChapter）同一口径，判定链不动。
    isLive: Boolean,
    // R433 · 章音频已固化时，网格头不再把「留档小块少几段」写成还差一段没做。
    chapterDone: Boolean,
    onAll: () -> Unit, onTrial: () -> Unit, onRedo: () -> Unit, onDelete: () -> Unit
) {
    val done = segs.count { it.hasAudio }
    val redoing = segs.count { it.pendingRedo }
    Column(Modifier.fillMaxWidth().background(HubSoft)
        .padding(horizontal = 16.dp, vertical = 4.dp)) {
        // 图 15：一片色块没有任何说明，用户不知道哪种颜色是做完了、
        // 哪种在重做、哪种被删了。这里给一行真实进度 + 一行极简图例。
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            // R401 · 55 段 / 45 段是两章不同，不写章号会被读成同一章跳变。
            Text("第 $chapterNo 章 · 做好 $done / ${segs.size} 段" +
                 // R433 · 章音频已拼好、中间小块按设置删过或清空时，格子里的
                 // hasAudio 数必然小于段数；不补这句就会被读成「还有一段没做」，
                 // 与章行「已完成 · 章音频」长期打架（删段后真机可见）。
                 if (chapterDone && done < segs.size)
                     " · 整章已能听" else "", fontSize = 12.sp,
                fontWeight = FontWeight.Bold, color = palette.text)
            Spacer(Modifier.weight(1f))
            // R401 · 暂停态（主按钮「继续制作」）不能再说「正在往下做」。
            // R443 · 制作中回看别的章：那一章没在跑，写「这章待续做」，
            // 不再和顶部「正在制作第 N 章」打架。
            Text(if (spaceFull) "空间不足"
                 else if (!running) "已暂停"
                 else if (!isLive) "还没轮到"
                 else if (redoing > 0) "重做 $redoing 段" else "正在做",
                fontSize = 12.sp, color = HubSub)
        }
        Spacer(Modifier.height(4.dp))
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            // R401 · 旧图例是假的：写「已生成=紫」，实际 segCellColor 里
            // 已生成是 HubGood 绿、待生成是 HubGrey 灰。按真实色值改准，
            // 并去掉网格里根本不存在的「已删」态，不列没有的图例。
            listOf("做好" to HubGood, "正在做" to HubPrimary,
                   "要重做" to HubWarn, "还没做" to HubGrey).forEach { (label, tint) ->
                Box(Modifier.size(9.dp).background(tint, RoundedCornerShape(2.dp)))
                Text(label, fontSize = 11.sp, color = HubSub,
                    modifier = Modifier.padding(start = 3.dp, end = 10.dp))
            }
        }
        // 图 16：四个动作全是同样大小的文字按钮，主次不分。重做做实心主按钮，
        // 删除警示色，其余仍是可点文字；计数跟着真实勾选数走，不再对不上。
        if (multi) {
            Spacer(Modifier.height(4.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("已选 $picked", fontSize = 12.sp, fontWeight = FontWeight.Bold,
                    color = HubPrimary)
                Spacer(Modifier.weight(1f))
                TextButton(onClick = onAll, modifier = Modifier.height(40.dp),
                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp)) {
                    Text("全选做好的", fontSize = 12.sp, color = HubPrimary)
                }
                TextButton(onClick = onTrial, modifier = Modifier.height(40.dp),
                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp)) {
                    Text("试听", fontSize = 12.sp, color = HubPrimary)
                }
                ActionChip("重做", onClick = onRedo, primary = true,
                    modifier = Modifier.height(40.dp))
                TextButton(onClick = onDelete, modifier = Modifier.height(40.dp),
                    contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp)) {
                    Text("删除", fontSize = 12.sp, color = HubWarn)
                }
            }
        }
    }
}

/**
 * 固定 10 列的小片网格。
 *
 * R158 曾把「居中」做成每行各自居中，实测最后一行不满时会像文字一样飘在中间、
 * 和上一行错开；R164 按真实使用感受纠正：网格宽度恒为 10 列 → 整块在屏幕里
 * 居中，行内一律从第 1 列往右排，不满 10 个的行也靠左，右侧留空。
 * 列数固定、格子边长随可用宽度自适应，360dp 窄屏也不会溢出。
 * R155 起按行拆成父列表的独立 item，长章只组合看得见的行；
 * R163 起长按进分段多选，格子显示勾选框。
 */
@Composable
private fun ChapterSegGrid(
    row: List<SegRow>, pq: PlaybackState, base: Int = 0,
    multi: Boolean, checked: Set<Int>,
    onLong: (Int) -> Unit, onToggle: (Int) -> Unit, onTap: (SegRow) -> Unit,
    busyIndex: Int? = null
) {
    BoxWithConstraints(
        Modifier.fillMaxWidth()
            .padding(start = 16.dp, end = 16.dp, top = 0.dp, bottom = 2.dp),
        contentAlignment = Alignment.Center
    ) {
        val gap = 4.dp
        val cell = ((maxWidth - gap * (SEG_GRID_COLUMNS - 1)) / SEG_GRID_COLUMNS)
            .coerceAtMost(30.dp).coerceAtLeast(20.dp)
        val gridWidth = cell * SEG_GRID_COLUMNS + gap * (SEG_GRID_COLUMNS - 1)
        Row(Modifier.width(gridWidth),
            horizontalArrangement = Arrangement.spacedBy(gap)) {
            repeat(SEG_GRID_COLUMNS) { col ->
                val sg = row.getOrNull(col)
                if (sg == null) {
                    Spacer(Modifier.size(cell))
                } else {
                    val segId = sg.wav?.let { "seg:" + it.absolutePath } ?: ""
                    val playable = sg.hasAudio && segId.isNotEmpty()
                    val onThis = playable && pq.trackId == segId
                    val playing = onThis && pq.isPlaying
                    val isChecked = sg.index in checked
                    Box(
                        Modifier.size(cell)
                            .background(segCellColor(playable, playing, multi, isChecked,
                                    sg.pendingRedo), RoundedCornerShape(8.dp))
                            .pointerInput(sg.index, multi, isChecked, playable, playing,
                                    onThis, sg.pendingRedo) {
                                detectTapGestures(
                                    onLongPress = { if (playable) onLong(sg.index) },
                                    onTap = {
                                        if (multi) { if (playable) onToggle(sg.index) }
                                        else onTap(sg)
                                    }
                                )
                            },
                        contentAlignment = Alignment.Center
                    ) {
                        if (multi) {
                            SelectBox(checked = isChecked, tint = HubPrimary,
                                boxColor = HubCard, modifier = Modifier.size(16.dp))
                        } else if (sg.index == busyIndex) {
                            // R308 · 正在合成这一格：就地转圈，用户一眼看得出
                            // 进度停在哪，不必对着一片灰格子猜。
                            // R460 · 变黄只表示「已标记待重做」，不等于正在做。
                            // 旧条件 sg.pendingRedo || sg.index == busyIndex 让多选
                            // 重做时整片琥珀格一起转圈，看着像 N 个段同时在推理，
                            // 实际后台一段一段按序做。转圈只给真值锚点那一格：
                            // R459 起批内每段 markBusy 会把锚点移到正在重做的段，
                            // 颜色仍按这一格是不是待重做标记决定；其余黄格显数字。
                            CircularProgressIndicator(
                                modifier = Modifier.size((cell.value * 0.5f).dp),
                                strokeWidth = 2.dp,
                                color = if (sg.pendingRedo) HubWarn else HubPrimary)
                        } else {
                            Text("${sg.index - base + 1}", fontSize = 12.sp,
                                color = segNumberColor(playing, playable, multi, isChecked,
                                    sg.pendingRedo))
                        }
                    }
                }
            }
        }
    }
}

// 代码绘制的三点操作图标（R132 引入，R171 起不再使用）：
// 章行选中一律长按，右侧只留看原文 / 听成品两枚图标；这行留作格子行的分段标记。

@Composable
private fun LocateButton(mod: Modifier, onClick: () -> Unit) {
    Row(mod.shadow(8.dp, RoundedCornerShape(50)).clip(RoundedCornerShape(50))
        .background(HubCard).border(1.dp, HubLine, RoundedCornerShape(50))
        .clickable { onClick() }.padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically) {
        UiIconGlyph(UiIcon.LOCATE, HubPrimary, 18.dp)
        Spacer(Modifier.width(6.dp))
        Text("定位", fontSize = 13.sp, fontWeight = FontWeight.Bold, color = HubPrimary)
    }
}

@Composable
private fun HubDivider() {
    Box(Modifier.fillMaxWidth().height(1.dp).background(HubLine))
}

@Composable
private fun ReaderPane(
    c: Context, book: Book, chapters: List<Chapter>, i: Int,
    onClose: () -> Unit, onJump: (Int) -> Unit
) {
    var text by remember(book) { mutableStateOf<String?>(null) }
    LaunchedEffect(book) {
        text = withContext(Dispatchers.IO) { BookStore.read(c, book) }
    }
    val ch = chapters.getOrNull(i) ?: return
    val t = text
    if (t == null) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        }
        return
    }
    val body = remember(i, t) {
        val s = ch.start.coerceIn(0, t.length)
        val e = ch.end.coerceIn(s, t.length)
        t.substring(s, e).split("\n").map { it.trim() }.filter { it.isNotEmpty() }
    }
    var size by remember { mutableStateOf(Prefs.readerFontScale(c)) }
    val saved = remember(book, i) { ReadingState.pos(c, book.id)?.takeIf { it.chapter == i } }
    val listState = rememberLazyListState(
        initialFirstVisibleItemIndex = saved?.para ?: 0,
        initialFirstVisibleItemScrollOffset = saved?.offset ?: 0
    )
    LaunchedEffect(book.id, i, listState) {
        snapshotFlow {
            listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset
        }.distinctUntilChanged().collect { (p, off) ->
            ReadingState.save(c, book.id, i, p, off)
        }
    }
    // R315 · 图 19 把阅读正文和章卡画叠在一起了：代码里 ReaderPane 本来
    // 就是独立全屏 Pane，这层 fillMaxSize + 实底就是不许底下列表透上来。
    // 顺手补章进度与当前字号，翻页按钮给底色，正文区仍填满。
    Column(Modifier.fillMaxSize().background(HubCard)) {
        Row(Modifier.padding(start = 6.dp, end = 12.dp, top = 6.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose) { IconBack(palette.text) }
            Column(Modifier.weight(1f)) {
                Text("${i + 1} / ${chapters.size}", fontSize = 13.sp, color = HubSub)
            }
            listOf("A−" to -1f, "A+" to 1f).forEach { (label, step) ->
                Box(Modifier.padding(start = 6.dp).size(36.dp)
                    .background(HubSoft, RoundedCornerShape(50))
                    .clickable {
                        size = (size + step).coerceIn(12f, 24f)
                        Prefs.setReaderFontScale(c, size)
                    },
                    contentAlignment = Alignment.Center) {
                    Text(label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold,
                        color = HubPrimary)
                }
            }
        }
        LazyColumn(state = listState,
            modifier = Modifier.weight(1f).padding(horizontal = 22.dp)) {
            items(body) { p ->
                // 正文第一行就是章名时排成章节标题，读起来像翻到新的一章
                val heading = p == ch.title.trim()
                SelectionContainer {
                    Text(p, fontFamily = BrandFont,
                        fontSize = if (heading) (size + 5f).sp else size.sp,
                        fontWeight = if (heading) FontWeight.Bold else FontWeight.Normal,
                        lineHeight = (size * if (heading) 2.0f else 1.8f).sp,
                        color = palette.text,
                        modifier = Modifier.padding(
                            top = if (heading) 10.dp else 0.dp,
                            bottom = if (heading) 18.dp else 12.dp))
                }
            }
        }
        Row(Modifier.fillMaxWidth().padding(8.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Box(Modifier.weight(1f).height(44.dp)
                .background(if (i > 0) HubSoft else HubLine, RoundedCornerShape(12.dp))
                .clickable(enabled = i > 0) { onJump(i - 1) },
                contentAlignment = Alignment.Center) {
                Text("‹ 上一章", fontSize = 13.sp,
                    color = if (i > 0) HubPrimary else HubSub)
            }
            Box(Modifier.weight(1f).height(44.dp)
                .background(if (i < chapters.lastIndex) HubPrimary else HubLine,
                    RoundedCornerShape(12.dp))
                .clickable(enabled = i < chapters.lastIndex) { onJump(i + 1) },
                contentAlignment = Alignment.Center) {
                Text("下一章 ›", fontSize = 13.sp,
                    color = if (i < chapters.lastIndex) palette.onPrimary else HubSub)
            }
        }
    }
}

@Suppress("UNUSED_PARAMETER")
@Composable
internal fun MiniPlayBar(
    c: Context, bookId: String?, onGoBook: (String) -> Unit, onExpand: () -> Unit,
    onPullUp: (Float) -> Unit = {},
    onPullEnd: () -> Unit = {}
) {
    val st by PlayQueue.state.collectAsState()
    // 两态隔离（R133）：制作中的小段 WAV / 调音台试听只在原格子就地播，
    // 不占这条常驻栏，也不会被误当成「一次收听」塞进播放器页和通知栏。
    if (st.preview) return
    if (st.index < 0 && st.label.isEmpty()) return
    LaunchedEffect(st.isPlaying) {
        if (!st.isPlaying) return@LaunchedEffect
        while (isActive) {
            PlayQueue.tick()
            delay(500L)
        }
    }
    val frac = if (st.durationMs > 0)
        (st.positionMs.toFloat() / st.durationMs.toFloat()).coerceIn(0f, 1f) else 0f

    // R262 · 与全屏播放器同款视觉：小封面 + 状态时间 + 倍速胶囊 + 三枚图标，
    // 进度条落到卡片底边而不是压在顶上；整条仍可点开全屏页。
    val timeText = "%02d:%02d / %02d:%02d".format(
        st.positionMs / 60000, st.positionMs / 1000 % 60,
        st.durationMs / 60000, st.durationMs / 1000 % 60)
    // R319 · 副标题给真实播放状态，不再写「上滑展开 · 下滑收起」这类操作指引。
    val statusText = (if (st.isPlaying) "正在播放" else "已暂停") + " · " + timeText
    // R332 · 点击与拖拽分到不同节点：轻扒不再被 clickable 吞成「点了直接跳」，
    // 上扒也只在把手那一带给反馈，不再出现「扒的位置和小横条打架」。
    var dragging by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)
        .shadow(8.dp, RoundedCornerShape(HiCardRadius))
        .background(HubCard, RoundedCornerShape(HiCardRadius))
        // R272 / R332 · 上扒只挂这条小栏本身，不铺到外层页面免得抢列表滚动。
        // 净位移双向累计：往上扒加、往回带减，跟手不再只增不减。
        .pointerInput(Unit) {
            var acc = 0f
            detectVerticalDragGestures(
                onDragStart = { acc = 0f; dragging = true },
                onDragEnd = { dragging = false; onPullEnd(); acc = 0f },
                onDragCancel = { dragging = false; onPullEnd(); acc = 0f },
                onVerticalDrag = { _, dy ->
                    acc = (acc - dy).coerceAtLeast(0f)
                    onPullUp(acc)
                }
            )
        }
        .padding(start = 12.dp, end = 10.dp, top = 4.dp, bottom = 12.dp)) {
        // R319 / R332 · 顶部把手不再是纯装饰：按住这一带往上扒就是展开，
        // 拖起来变色变长，和全屏页顶部那条收起把手上下呼应。
        Box(Modifier.fillMaxWidth().height(14.dp),
            contentAlignment = Alignment.Center) {
            Box(Modifier.width(if (dragging) 48.dp else 36.dp).height(4.dp)
                .background(if (dragging) HubPrimary else HubLine, RoundedCornerShape(50)))
        }
        Row(Modifier.fillMaxWidth().clickable { onExpand() },
            verticalAlignment = Alignment.CenterVertically) {
            PlayerCover(HubPrimary, 46.dp, st.isPlaying)
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(st.label.ifBlank { "未在播放" }, fontSize = 13.sp, maxLines = 1,
                    fontWeight = FontWeight.Bold, color = palette.text)
                Spacer(Modifier.height(3.dp))
                Text(statusText, fontSize = 12.sp, color = HubSub)
            }
            // K1 · 用户实证「播放整章应该能调倍速」。原来倍速只藏在全屏
            // 播放器页里，听整章时看到的是这条常驻条，根本找不到入口。
            // 这里给一枚常驻胶囊：点一下循环切档，播放器页仍留五档直选。
            Box(Modifier.height(28.dp)
                    .background(HubSoft, RoundedCornerShape(50))
                    .clickable {
                        val next = PlayQueue.nextSpeed(st.speed)
                        PlayQueue.setSpeed(next)
                        EventLog.ui("PLAY_SPEED", "x=$next from=bar")
                    }
                    .padding(horizontal = 10.dp),
                contentAlignment = Alignment.Center) {
                Text(PlayQueue.speedLabel(st.speed), fontSize = 12.sp,
                    fontWeight = FontWeight.Bold, color = HubPrimary)
            }
            Spacer(Modifier.width(4.dp))
            // 全部换成代码绘制的真图标，不再用「‹ ⏸ ▶ ›」字符
            IconButton(onClick = { PlayQueue.previous() }, modifier = Modifier.size(34.dp)) {
                IconSkip(false, HubPrimary, Modifier.size(18.dp))
            }
            IconButton(onClick = { PlayQueue.toggle() },
                modifier = Modifier.size(44.dp)
                    .background(HubPrimary, RoundedCornerShape(50))) {
                IconPlayPause(st.isPlaying, palette.onPrimary, Modifier.size(20.dp))
            }
            IconButton(onClick = { PlayQueue.next() }, modifier = Modifier.size(34.dp)) {
                IconSkip(true, HubPrimary, Modifier.size(18.dp))
            }
        }
        Spacer(Modifier.height(9.dp))
        // R332 · 点卡片主体（内容行 / 进度条）仍展开；上扒由整条的 pointerInput 统一处理。
        Box(Modifier.fillMaxWidth().height(3.dp)
            .background(HubLine, RoundedCornerShape(50))
            .clickable { onExpand() }) {
            Box(Modifier.fillMaxWidth(frac).fillMaxHeight()
                .background(HubPrimary, RoundedCornerShape(50)))
        }
    }
}
