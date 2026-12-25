package com.tingben.app

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.Toast
import com.tingben.app.gateway.GatewayScreen
import com.tingben.app.relay.RelayScreen
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.state.ToggleableState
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

/**
 * R419 · 常驻悬浮剪贴板朗读球开关。放「外观设置」紧挨「悬浮进度」：
 * 同属 SAW 视图类、共用一套权限引导，不新增二级页。
 * 默认关；点开关才去申请「显示在其他应用上层」；拒绝不反复弹、不静默装死。
 * trailing 只用 Switch，不新增 Button/TextButton，功能守恒计数不变。
 */
@Composable
internal fun ClipBallRow(c: Context) {
    var on by remember { mutableStateOf(Prefs.clipBall(c)) }
    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    var permTick by remember { mutableStateOf(0) }
    DisposableEffect(lifecycleOwner) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) permTick++
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }
    val permOk = remember(permTick) { KeepAlive.overlayGranted(c) }
    SettingLine(UiIcon.PROGRESS, "剪贴板朗读球",
        if (!on) "关闭" else if (!permOk) "还需允许「显示在其他应用上层」"
        else "点红喇叭读剪贴板 · 合成后追加到首页粘贴朗读",
        danger = on && !permOk) {
        Switch(checked = on, onCheckedChange = { v ->
            if (v && !KeepAlive.overlayGranted(c)) {
                KeepAlive.requestOverlay(c)
                Toast.makeText(c, "先允许「显示在其他应用上层」，回来再打开开关",
                    Toast.LENGTH_LONG).show()
            } else {
                on = v
                Prefs.setClipBall(c, v)
                val i = Intent(c, ClipBallService::class.java)
                try {
                    if (v) c.startForegroundService(i) else c.stopService(i)
                } catch (_: Throwable) {
                    Toast.makeText(c, "悬浮球没能启动，可到权限管理里再试一次",
                        Toast.LENGTH_SHORT).show()
                }
            }
        })
    }
}

// @ui-part: SettingsUi
@Composable
internal fun OverlayProgressRow(c: Context) {
    var on by remember { mutableStateOf(Prefs.overlayProgress(c)) }
    // R217 · 用户说「悬浮窗的开关好像没有做」：开关其实在，但默认关、藏在
    // 设置页末尾，而且打开后若没给「显示在其他应用上层」权限会静默不显示，
    // 看起来就像开关是假的。回前台复检权限，把状态与去授权的出口摆在同一行。
    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    var permTick by remember { mutableStateOf(0) }
    DisposableEffect(lifecycleOwner) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) permTick++
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }
    val permOk = remember(permTick) { KeepAlive.overlayGranted(c) }
    fun askPermission() {
        if (!KeepAlive.requestOverlay(c))
            Toast.makeText(c, "打不开设置页，请到应用详情里开「显示在其他应用上层」",
                Toast.LENGTH_LONG).show()
        else Toast.makeText(c, "允许后回来，制作时就能看到悬浮进度",
                Toast.LENGTH_LONG).show()
    }
    // R239 · 统一行：缺「显示在其他应用上层」权限时整行染警示色，
    // 不再只是副标题一小截灰字里藏着一句提示。
    SettingLine(UiIcon.PROGRESS, "悬浮进度",
        if (!on) "关闭" else if (!permOk) "还需允许「显示在其他应用上层」"
        else "打开即显示预览 · 制作时自动更新 · 停止即收起",
        danger = on && !permOk) {
        if (on && !permOk) {
            TextButton(onClick = { askPermission() }) {
                Text("去允许 ›", fontSize = 12.sp, color = Primary)
            }
        }
        Switch(checked = on, onCheckedChange = {
            on = it
            Prefs.setOverlayProgress(c, it)
            if (!it) OverlayProgress.hide(c)
            else if (!permOk) askPermission()
            else OverlayProgress.update(c, "", "预览", 0, 0, -1f,
                OverlaySource.PREVIEW)
            // R230 · 真修「打开开关根本不理」：以前只有制作中 update 才创建浮窗，
            // 开关打开后当前没在制作就毫无反应。现在权限齐了立刻挂一个 0% 单球预览，
            // 制作开始时由 ProduceService.update 原地更新，停止/完成照旧 hide。
            EventLog.ui("OVERLAY_SETTING", "on=$it · perm=$permOk")
        })
    }
}

/** R159 · 顶层组合函数，不能写进 SettingsScreen 里（Compose 不接受局部组合函数）。 */
@Composable
internal fun AutoResumeRow(c: Context) {
    var on by remember { mutableStateOf(Prefs.autoResumeOnStart(c)) }
    SettingLine(UiIcon.RESUME, "打开软件自动续跑", "只接着没做完的，做完的不重跑") {
        Switch(checked = on, onCheckedChange = {
            on = it
            Prefs.setAutoResumeOnStart(c, it)
            EventLog.ui("RESUME_SETTING", "auto=$it")
        })
    }
}

/**
 * R413 · 低电量保护开关。放在「设置 → 运行与通知」，和「打开软件自动续跑」
 * 同组：都是「软件在后台怎么跑」的行为，不塞进主题 / 调音台 / 权限里。
 * 默认开（R412 用户要的行为）；副标题把「只拦电子书、其余不受影响」写清楚，
 * 免得用户以为关掉它会影响远端中继或试听。
 */
@Composable
internal fun LowBatteryGuardRow(c: Context) {
    var on by remember { mutableStateOf(Prefs.lowBatteryGuard(c)) }
    SettingLine(UiIcon.SHIELD, "低电量保护",
        if (on) "低于 20% 暂缓电子书制作 · 远端 / 试听 / 单段不受影响"
        else "已关闭：电量再低也继续制作") {
        Switch(checked = on, onCheckedChange = {
            on = it
            Prefs.setLowBatteryGuard(c, it)
            EventLog.ui("LOW_BATTERY_SETTING", "on=$it")
        })
    }
}

/** R171 · 「应用详情」是入口不是权限，原来复用 PermRow 会显示「已开启 · 查看」。
 *  R320 · 前导图标由调用方指定，不再拿标题首字放大顶数。 */
@Composable
internal fun PermEntryRow(icon: UiIcon, title: String, hint: String, go: () -> Unit) {
    SettingLine(icon, title, hint) {
        Button(onClick = go,
            modifier = Modifier.height(40.dp),
            shape = RoundedCornerShape(50),
            colors = ButtonDefaults.buttonColors(
                containerColor = Secondary, contentColor = OnSecondary),
            contentPadding = PaddingValues(horizontal = 14.dp)) {
            Text("打开设置 ›", fontSize = 12.sp)
        }
    }
}

/**
 * R238 · 设置页统一行：借鉴 Material 3 Preference 的「前导图标 / 主标题 /
 * 副标题 / 尾部控件」层级，用项目调色板自绘，不引图标库、不加依赖。
 * 以前每行都手搓一遍 Column(weight) + Text + Spacer(2.dp) + 小字，
 * 行高与左右对齐全靠运气；现在所有行等高、副标题可省、危险项单独色。
 * R320 · 前导槽不再用 title.take(1) 放大一个汉字冒充图标：改成 UiIcons.kt
 * 里相对坐标自绘的矢量图形，每项各配一枚有语义的 icon，深浅主题随 tint。
 */
@Composable
internal fun SettingLine(
    icon: UiIcon,
    title: String,
    hint: String = "",
    danger: Boolean = false,
    trailing: @Composable RowScope.() -> Unit
) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            Modifier.size(36.dp)
                .background(if (danger) Warn.copy(alpha = 0.14f) else PrimarySoft,
                    RoundedCornerShape(12.dp)),
            contentAlignment = Alignment.Center
        ) {
            UiIconGlyph(icon, if (danger) Warn else Primary, 20.dp)
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = HiSectionSp, fontWeight = FontWeight.SemiBold,
                color = if (danger) Warn else palette.text)
            if (hint.isNotEmpty()) {
                Spacer(Modifier.height(2.dp))
                Text(hint, fontSize = HiCaptionSp, color = Sub, maxLines = 2,
                    overflow = TextOverflow.Ellipsis)
            }
        }
        Spacer(Modifier.width(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) { trailing() }
    }
}

/**
 * R245 · 设置页分组重画：借鉴 Material 3 Preference / AOSP Settings 的分组层级
 * ——分组标题用主色小字 + 一根代码画的竖条做锚，卡片留白统一，低频项后置。
 * 旧形态是「彩色小徽标框 + 粗黑大标题」，四张卡各挂「软件/系统/排查/本机」，
 * 纯装饰还把标题行挤满。badge **不再渲染**，只进 semantics 供读屏分组；
 * 调用签名一字不动（r156/r171/r174/r238/r239/r73/r152 都按它定位）。
 */
@Composable
internal fun SettingsSection(
    title: String, badge: String, open: Boolean = true, onToggle: (Boolean) -> Unit = {},
    collapsible: Boolean = true,
    content: @Composable ColumnScope.() -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth().padding(bottom = HiSectionGap),
        shape = RoundedCornerShape(HiCardRadius),
        colors = CardDefaults.cardColors(containerColor = palette.card),
        elevation = CardDefaults.cardElevation(defaultElevation = 1.dp)
    ) {
        Column(Modifier.fillMaxWidth()
            .padding(horizontal = HiPagePad, vertical = 12.dp)) {
            Row(
                Modifier.fillMaxWidth()
                    .let { if (collapsible) it.clickable { onToggle(!open) } else it }
                    .semantics { contentDescription = "$title · $badge" },
                verticalAlignment = Alignment.CenterVertically
            ) {
                // 代码画的主色竖条，替代原来的彩色徽标框
                Box(Modifier.size(width = 3.dp, height = 16.dp)
                    .background(Primary, RoundedCornerShape(2.dp)))
                Spacer(Modifier.width(9.dp))
                Text(title, fontWeight = FontWeight.Bold, fontSize = HiSectionSp,
                    color = Primary, modifier = Modifier.weight(1f))
                if (collapsible) {
                    Text(if (open) "收起 ⌃" else "展开 ›", fontSize = HiCaptionSp,
                        color = Sub.copy(alpha = HiHairAlpha))
                }
            }
            if (!collapsible || open) {
                Spacer(Modifier.height(8.dp))
                content()
            }
        }
    }
}

/** R158 · 设置页权限行。必须是顶层组合函数，局部函数 Compose 编译器不接受。
 *  R165 · 用户实证「权限如果已经有了，应该是变绿，不是还跟原来一样去开启」：
 *  已开启换成绿底，未开启维持主色；绿底前景按主题取，保证深浅都读得清。 */
@Composable
internal fun PermRow(icon: UiIcon, title: String, granted: Boolean,
                     hint: String, go: () -> Unit) {
    val goodFg = if (appThemeDark) Color(0xFF0E1117) else Color(0xFFFFFFFF)
    SettingLine(icon, title, hint) {
        Button(onClick = go,
            modifier = Modifier.height(40.dp),
            shape = RoundedCornerShape(50),
            colors = ButtonDefaults.buttonColors(
                containerColor = if (granted) Good else Primary,
                contentColor = if (granted) goodFg else palette.onPrimary),
            contentPadding = PaddingValues(horizontal = 14.dp)) {
            Text(if (granted) "已打开" else "去打开", fontSize = 12.sp)
        }
    }
}

/**
 * R341 · 合成设置缺的不是开关，是「改完到底生效成啥」的一眼可见。
 * 三档朗读预设早停用（会抢 prompt）、采样九项在调音台、64kbps 单声道
 * M4A 是硬口径，都不该开成新选项（r221/r231 守恒）。所以只补只读摘要：
 * 音色模式 / 节奏 / 成章方式 / 接缝 / 成品格式，外加「改一次对所有书生效」。
 * 数值直接吃当前 state，点一下档位立刻跟着变，不是另一份会漂的副本。
 */
@Composable
internal fun ProduceOverviewCard(
    c: Context, gapMs: Int, retries: Int, autoMerge: Boolean, declickMs: Int
) {
    Column(Modifier.fillMaxWidth()
        .background(palette.primarySoft.copy(alpha = 0.55f), RoundedCornerShape(12.dp))
        .padding(12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("当前这一套", fontSize = 13.sp, fontWeight = FontWeight.Bold,
                color = Primary, modifier = Modifier.weight(1f))
            Text("对所有书生效", fontSize = 12.sp, color = Sub)
        }
        Spacer(Modifier.height(6.dp))
        ProduceOverviewLine("音色", modeText(Prefs.modelMode(c)))
        ProduceOverviewLine("节奏", "段间静音 ${gapMs}ms · 失败重做 $retries 次")
        ProduceOverviewLine("成章",
            if (autoMerge) "小块齐了自动拼这一章"
            else "关自动 · 去目录页点「拼接并转码」")
        ProduceOverviewLine("接缝",
            when (declickMs) { 0 -> "直接接"; 15 -> "轻"; else -> "标准" })
        ProduceOverviewLine("成品", "64kbps 单声道 M4A · 验过才删内部 WAV")
    }
}

@Composable
internal fun ProduceOverviewLine(k: String, v: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text(k, fontSize = 12.sp, color = Sub, modifier = Modifier.width(40.dp))
        Text(v, fontSize = 12.sp, color = palette.text,
            modifier = Modifier.weight(1f))
    }
}

@Composable
@Suppress("UNUSED_PARAMETER")
internal fun SettingsScreen(c: Context, refresh: Int, onModels: () -> Unit,
                           onLibrary: () -> Unit,
                           onMixer: () -> Unit,
                           page: String,
                           onPageChange: (String) -> Unit) {
    val missing = remember(refresh) { ModelStore.missing(c) }
    var themeMode by remember { mutableStateOf(Prefs.themeMode(c)) }
    // R171 · 开发者工具默认收起，普通用户打开设置不再先看到两枚排查按钮。
    var devOpen by remember { mutableStateOf(false) }
    // R390 · page 上提到 App 层：主顶栏要按当前子页写标题、返回箭头要先回设置首页。
    // 这里只留「系统返回键先回首页」这一条，二级页不再自己画一条重复标题行。
    BackHandler(enabled = page.isNotEmpty()) { onPageChange("") }

    // R156 · 成品导出：让用户用系统文件管理器自己选一个文件夹（一般是 Download），
    // 记住后把每章成品 WAV 按书名分文件夹写进去。不开放内部 work/audio 路径配置，
    // 理由写在 core/AudioExport.kt 的类注释里。
    val expScope = rememberCoroutineScope()
    // R158 · 系统特殊权限不给 result code，用户从设置页返回后必须复检。
    var permTick by remember { mutableStateOf(0) }
    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, e ->
            if (e == androidx.lifecycle.Lifecycle.Event.ON_RESUME) permTick++
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }
    val batOk = remember(permTick) { KeepAlive.batteryIgnoring(c) }
    val ovOk = remember(permTick) { KeepAlive.overlayGranted(c) }
    var expTreeLabel by remember { mutableStateOf(AudioExport.treeLabel(c)) }
    var expCount by remember { mutableStateOf(0) }
    // 中间小块按书分组：bookId → 书名，避免把 UUID 当分组名露给用户
    var bookTitles by remember { mutableStateOf(emptyMap<String, String>()) }
    // R268 · 导出以前只有一闪而过的 Toast：点完没反应、结果也回看不了。
    // 现在按钮有导出中态、结果留在页里，重复点也进不来。
    var exporting by remember { mutableStateOf(false) }
    var exportResult by remember { mutableStateOf("") }
    // R355 · 点「导出」时还没记住文件夹：先弹系统选择，选完自动接着导，
    // 不用先滚上去设位置、再回来点第二次。两份状态都只存文件清单，不存正文。
    var pendingExport by remember { mutableStateOf<List<Pair<String, File>>?>(null) }
    var resumeExport by remember { mutableStateOf<List<Pair<String, File>>?>(null) }
    LaunchedEffect(refresh) {
        expCount = withContext(Dispatchers.IO) { AudioExport.collect(c).size }
        bookTitles = withContext(Dispatchers.IO) {
            BookStore.list(c).associate { it.id to it.title }
        }
    }
    // 两个本机目录在设置里可达：私有目录第三方文件管理器进不去，
    // 所以应用内列清单，点一个文件另存到用户自己挑的位置。
    // R320 · 两个本机目录合成一个浏览入口，弹层里用页签切，不再各占一行
    var browseOpen by remember { mutableStateOf(false) }
    var pendingSave by remember { mutableStateOf<File?>(null) }
    val saveOne = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/wav")) { uri ->
        val src = pendingSave
        pendingSave = null
        if (uri != null && src != null) {
            expScope.launch {
                val ok = withContext(Dispatchers.IO) { AudioOps.copyTo(c, src, uri) }
                Toast.makeText(c, if (ok) "已另存" else "另存失败", Toast.LENGTH_SHORT).show()
            }
        }
    }
    // R308 · M4A 成品用 audio/mp4 打开系统保存界面，别把压缩音频当 WAV 写出去。
    val saveOneM4a = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("audio/mp4")) { uri ->
        val src = pendingSave
        pendingSave = null
        if (uri != null && src != null) {
            expScope.launch {
                val ok = withContext(Dispatchers.IO) { AudioOps.copyTo(c, src, uri) }
                Toast.makeText(c, if (ok) "已另存" else "另存失败", Toast.LENGTH_SHORT).show()
            }
        }
    }
    val treeLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri == null) {
            pendingExport = null
            Toast.makeText(c, "没选导出位置，先到「导出位置」里挑一个文件夹",
                Toast.LENGTH_SHORT).show()
            return@rememberLauncherForActivityResult
        }
        AudioExport.saveTree(c, uri)
        expTreeLabel = AudioExport.treeLabel(c)
        Toast.makeText(c, "导出位置已记住", Toast.LENGTH_SHORT).show()
        // R355 · 选完文件夹把刚才那次「导出」接着做完（由窗口内 LaunchedEffect 执行）
        resumeExport = pendingExport
        pendingExport = null
    }

    // R142 · 日志是给开发者排查用的：导出完整 .md，或一键复制摘要直接贴过来。
    val exportScope = rememberCoroutineScope()
    val diagClipboard = LocalClipboardManager.current
    val exportLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("text/markdown")) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        exportScope.launch {
            val ok = withContext(Dispatchers.IO) {
                try {
                    val os = c.contentResolver.openOutputStream(uri)
                    if (os == null) {
                        UiErrors.storage("诊断日志没导出来：系统没给写入通道", null)
                        false
                    } else {
                        os.use { it.write(EventLog.exportBundle(c).toByteArray(Charsets.UTF_8)) }
                        true
                    }
                } catch (t: Throwable) {
                    UiErrors.storage("诊断日志没导出来", t)
                    false
                }
            }
            if (ok) Toast.makeText(c, "诊断日志已保存", Toast.LENGTH_SHORT).show()
        }
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())
        .padding(horizontal = 14.dp, vertical = 12.dp)) {
        // R354 · 首页与子页互斥：首页只放状态卡 + 板块入口，二级页才显示板块内容。
        if (page.isEmpty()) {
        // R245 · 状态卡不再是页面上一大块色斑：中性底 + 一圈淡边框 + 一枚
        // 状态圆点，和下面分组卡同一套材质，缺模型时边框转警示色。
        Card(
            modifier = Modifier.fillMaxWidth().padding(bottom = 12.dp)
                .border(1.dp,
                    if (missing.isEmpty()) Primary.copy(alpha = 0.30f)
                    else Warn.copy(alpha = 0.45f),
                    RoundedCornerShape(HiCardRadius)),
            shape = RoundedCornerShape(HiCardRadius),
            colors = CardDefaults.cardColors(containerColor = palette.card),
            elevation = CardDefaults.cardElevation(defaultElevation = 0.dp)
        ) {
            Column(Modifier.fillMaxWidth().padding(14.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(9.dp)
                        .background(if (missing.isEmpty()) Good else Warn,
                            RoundedCornerShape(50)))
                    Spacer(Modifier.width(9.dp))
                    Text(if (missing.isEmpty()) "模型已就绪" else "模型还没齐",
                        fontSize = 15.sp, fontWeight = FontWeight.Bold,
                        color = if (missing.isEmpty()) Primary else Warn,
                        modifier = Modifier.weight(1f))
                    Button(onClick = onModels,
                        modifier = Modifier.height(40.dp),
                        shape = RoundedCornerShape(50),
                        contentPadding = PaddingValues(horizontal = 14.dp)) {
                        Text("查看 ›", fontSize = 12.sp)
                    }
                }
                // R417 · 用户点名：顶部卡下面这两行是重复的调试信息——
                // 「模型已就绪」已经说了份数齐，抽屉点版本号进「关于听本」
                // 有版本与构建信息（R408），这里再摆一遍纯占地方。
                // 缺件清单是有用的引导，保留：只有没齐时才显示。
                if (missing.isNotEmpty()) {
                    Spacer(Modifier.height(5.dp))
                    Text("还差 ${missing.size} 份 · 共 4 份：" + missing.joinToString("、"),
                        fontSize = 12.sp, color = Warn, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                }
            }
        }

        // R430 · 一级设置按「用户任务」重新分层，不再把九个入口一股脑塞进
        // 一张叫「设置分类 / 全部」的卡里。旧结构里功能页（网关 / 中继 / 请求文本）、
        // 配置页（主题 / 制作）、内容管理（音频文件）与排查工具完全平级，
        // 组名又是废话，用户带着一个任务进来只能逐行扫。现在四组各 2–3 行，
        // 组名用名词短语，按「听之前 → 做出来 → 管文件 → 查权限」的时序排：
        //   听与显示 → 制作与朗读 → 文件与记录 → 权限与排查
        // 层级锁死两级：点任意一行只进对应子页，不出现第三层；低频与排查沉到末组。
        // 九条入口的标题、图标、副标题与 onPageChange 一字未动（能力守恒）。
        // R390 · 点入口只上报子页变化，标题与返回由 App 层唯一的主顶栏统一处理。
        SettingsSection("听与显示", "主题 · 续跑 · 低电保护", collapsible = false) {
            SettingsEntry(UiIcon.PALETTE, "外观设置", "主题 · 悬浮进度 · 图例") {
                onPageChange("appearance")
            }
            SettingsEntry(UiIcon.RESUME, "运行与通知", "自动续跑 · 低电量保护") {
                onPageChange("runtime")
            }
        }
        SettingsSection("制作与朗读", "文字怎么变成声音", collapsible = false) {
            SettingsEntry(UiIcon.SETTINGS, "制作设置", "段间静音 · 自动拼章 · 接缝") {
                onPageChange("produce")
            }
            // R398 · 入口副标题不声称固定开关态：网关可能已经手动开启，
            // 写死「默认关」会和 51 页状态卡打架。真值只在语音网关页读。
            SettingsEntry(UiIcon.SYNTH, "语音网关", "本机接口 · 音色只读本机") {
                onPageChange("gateway")
            }
            SettingsEntry(UiIcon.M4A, "跨网中继", "GitHub 免费仓库 · 零付费 · 压缩音频回传") {
                onPageChange("relay")
            }
        }
        SettingsSection("文件与记录", "成品音频 · 请求留存", collapsible = false) {
            SettingsEntry(UiIcon.FOLDER, "音频文件", "浏览 · 批量导出 · 删除") {
                onPageChange("files")
            }
            // R390 · 请求文本：两渠道改成整宽选项卡切换，只留文字不留音频。
            SettingsEntry(UiIcon.BOOK, "请求文本", "两渠道切换 · 各 10 条 · 复制 / 多选删 / 清空") {
                onPageChange("archive")
            }
        }
        SettingsSection("权限与排查", "系统权限 · 诊断工具", collapsible = false) {
            SettingsEntry(UiIcon.SHIELD, "权限管理", "通知 · 电池优化 · 悬浮窗") {
                onPageChange("perms")
            }
            SettingsEntry(UiIcon.EXPORT, "开发者工具", "诊断摘要 · 完整日志") {
                devOpen = true; onPageChange("dev")
            }
        }
        } else {
        // R390 · 顶栏只留一层：左上角返回箭头 + 当前页名由 App 层的主顶栏显示，
        // 这里不再叠一条「设置 / 请求文本」大标题（真机截图实证两层重复占空间）。
        if (page == "gateway") {
            GatewayScreen(c, onArchive = { onPageChange("archive") })
        }
        if (page == "relay") {
            RelayScreen(c, onArchive = { onPageChange("archive") })
        }
        if (page == "archive") {
            ArchiveScreen(c)
        }
        if (page == "appearance") {
        SettingsSection("外观与显示", "软件", collapsible = false) {
            // R239 · 主题是三段选择器，不是「一行 + 尾部控件」；但标题行也走
            // SettingLine 的徽标槽，和下面「悬浮进度」左右对齐，trailing 留空。
            SettingLine(UiIcon.PALETTE, "主题", "外观基调") { }
            Row(Modifier.fillMaxWidth()
                .background(PrimarySoft, RoundedCornerShape(12.dp))
                .padding(3.dp)) {
                listOf("跟随系统" to 0, "浅色" to 1, "深色" to 2).forEach { (label, m) ->
                    val on = themeMode == m
                    Box(Modifier.weight(1f).height(34.dp)
                        .background(if (on) palette.card else Color.Transparent,
                            RoundedCornerShape(8.dp))
                        .clickable {
                            themeMode = m
                            Prefs.setThemeMode(c, m)
                            applyAppTheme(c, m)
                        },
                        contentAlignment = Alignment.Center) {
                        Text(label, fontSize = 12.sp,
                            fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                            color = if (on) Primary else Sub)
                    }
                }
            }
            OverlayProgressRow(c)
            ClipBallRow(c)
            // R436 · 悬浮窗外观：不透明度 / 大小 / 松手贴边 / 贴边半隐藏，
            // 两枚球共用同一套 Prefs，改一项两枚一起变。控件直接落在子页里，
            // 不新开第三级入口（R430 两级封顶）。
            Spacer(Modifier.height(8.dp))
            Text("悬浮窗外观（两枚球共用）", fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold, color = Primary)
            var ovAlpha by remember { mutableStateOf(Prefs.overlayAlpha(c)) }
            var ovSize by remember { mutableStateOf(Prefs.overlaySizeDp(c)) }
            var ovSnap by remember { mutableStateOf(Prefs.overlaySnap(c)) }
            var ovHide by remember { mutableStateOf(Prefs.overlayEdgeHide(c)) }
            Text("不透明度 · 当前 ${(ovAlpha * 100).toInt()}%",
                fontSize = 12.sp, color = Sub)
            Row(Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                listOf(0.4f, 0.6f, 0.8f, 1f).forEach { v ->
                    TextButton(onClick = {
                        Prefs.setOverlayAlpha(c, v); ovAlpha = v
                    }) {
                        Text("${(v * 100).toInt()}%", fontSize = 12.sp,
                            color = if (ovAlpha == v) Primary else Sub)
                    }
                }
            }
            Text("大小 · 当前 ${ovSize}dp（关掉再打开悬浮窗生效）",
                fontSize = 12.sp, color = Sub)
            Row(Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                listOf(44 to "小", 56 to "标准", 68 to "大", 80 to "特大").forEach { (v, label) ->
                    TextButton(onClick = {
                        Prefs.setOverlaySizeDp(c, v); ovSize = v
                    }) {
                        Text(label, fontSize = 12.sp,
                            color = if (ovSize == v) Primary else Sub)
                    }
                }
            }
            Row(Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = {
                    val nv = !ovSnap; Prefs.setOverlaySnap(c, nv); ovSnap = nv
                }) {
                    Text("松手贴边：${if (ovSnap) "开" else "关"}",
                        fontSize = 12.sp, color = if (ovSnap) Primary else Sub)
                }
                TextButton(onClick = {
                    val nv = !ovHide; Prefs.setOverlayEdgeHide(c, nv); ovHide = nv
                }) {
                    Text("贴边半隐藏：${if (ovHide) "开" else "关"}",
                        fontSize = 12.sp, color = if (ovHide) Primary else Sub)
                }
            }
            // R320 · 图 46：不透明圆球的双球是「上＝整本、下＝这一章」，
            // 旧图里两个环叠在一起没有说明，谁也认不出哪个是哪个。浮窗本体
            // 仍按 R214 口径不写字，图例只放设置页里。
            Row(Modifier.fillMaxWidth()
                    .padding(start = 43.dp, top = 2.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically) {
                UiIconGlyph(UiIcon.PROGRESS, Primary, 14.dp)
                Text(" 整本", fontSize = 12.sp, color = Sub)
                Spacer(Modifier.width(12.dp))
                UiIconGlyph(UiIcon.PROGRESS, Sub, 14.dp)
                Text(" 这一章", fontSize = 12.sp, color = Sub)
                Spacer(Modifier.weight(1f))
                Text("不透明圆球", fontSize = 11.sp, color = Sub)
            }
        }
        }
        if (page == "runtime") {
        SettingsSection("运行与通知", "系统", collapsible = false) {
            AutoResumeRow(c)
            LowBatteryGuardRow(c)
        }
        }
        // R320 · 埋的雷兑现：段间静音 / 失败重做 / 自动拼章 / 接缝处理本来就是
        // 全局偏好（写 Prefs，与哪一本书无关），却一直挂在带 bookId 的独立
        // 「制作设置」页里，用户想改一次参数还得先开一本书。现在统一收进设置页，
        // 点一下即落盘；那张独立页降级成只管「这本书」的操作页，不再定参数。
        if (page == "produce") {
        SettingsSection("制作设置", "合成", collapsible = false) {
            var cfg by remember { mutableStateOf(Prefs.defaultPerf(c)) }
            var autoMerge by remember { mutableStateOf(Prefs.autoMergeChapter(c)) }
            var autoDelSegs by remember { mutableStateOf(Prefs.autoDeleteSegsAfterMerge(c)) }
            var declickMs by remember { mutableStateOf(Prefs.mergeDeclickMs(c)) }
            // R341 · 先看「现在生效的是哪一套」再逐项改；R361 新增第五项只管小块清理。
            ProduceOverviewCard(c, cfg.gapMs, cfg.gateRetries, autoMerge, declickMs)
            Spacer(Modifier.height(8.dp))
            OptionRow("段间静音", "两小段之间的停顿",
                ProduceConfig.GAP_OPTIONS.map { it to "${it}ms" }, cfg.gapMs) {
                cfg = cfg.copy(gapMs = it)
                Prefs.setDefaultPerf(c, cfg)
            }
            OptionRow("分段失败重做", "某一段没出来时再试几次",
                ProduceConfig.RETRY_OPTIONS.map { it to "${it}次" }, cfg.gateRetries) {
                cfg = cfg.copy(gateRetries = it)
                Prefs.setDefaultPerf(c, cfg)
            }
            OptionRow("自动拼成整章", "关掉后小块先留着，去目录页小块下面点「拼接并转码」",
                listOf(true to "开", false to "关"), autoMerge) {
                autoMerge = it
                Prefs.setAutoMergeChapter(c, it)
            }
            // R361 · 新规则：过去「章固化＝小块必删」写死在拼章尾部，现在只认这枚开关。
            OptionRow("拼好后删除中间小块", "开：章音频转码校验通过就删这一章小块；关：留着，可在「音频文件」里导出或删除",
                listOf(true to "开", false to "关"), autoDelSegs) {
                autoDelSegs = it
                Prefs.setAutoDeleteSegsAfterMerge(c, it)
            }
            OptionRow("接缝处理", "相邻小块淡入淡出，压掉咔哒声",
                listOf(0 to "直接接", 15 to "轻", 30 to "标准"), declickMs) {
                declickMs = it
                Prefs.setMergeDeclickMs(c, it)
            }
            TextButton(onClick = {
                cfg = ProduceConfig()
                Prefs.setDefaultPerf(c, cfg)
                autoMerge = true
                Prefs.setAutoMergeChapter(c, true)
                autoDelSegs = true
                Prefs.setAutoDeleteSegsAfterMerge(c, true)
                declickMs = 30
                Prefs.setMergeDeclickMs(c, 30)
                Toast.makeText(c, "已恢复默认制作设置", Toast.LENGTH_SHORT).show()
            }) { Text("恢复默认", fontSize = 12.sp, color = Sub) }
        }
        }
        // R303 · 权限单独成块：每行按真实状态显示「已打开」/「去打开」，
        // 点一下都直接落到安卓系统对应的权限设置页，应用里不写教程。
        // 回前台（permTick）复检，已给绿底、未给主色，四行同一口径。
        if (page == "perms") {
        SettingsSection("权限", "权限", collapsible = false) {
            val notifOk = remember(permTick) { NotifPerm.granted(c) }
            val goodFg = if (appThemeDark) Color(0xFF0E1117) else Color(0xFFFFFFFF)
            SettingLine(UiIcon.BELL, "通知权限",
                if (notifOk) "制作进度会显示在通知栏" else "还没允许") {
                Button(onClick = {
                        try {
                            val i = android.content.Intent(
                                android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                                .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, c.packageName)
                            c.startActivity(i)
                        } catch (_: Throwable) {
                            Toast.makeText(c, "这台机器没有通知设置入口", Toast.LENGTH_SHORT).show()
                        }
                    },
                    modifier = Modifier.height(40.dp),
                    shape = RoundedCornerShape(50),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (notifOk) Good else Primary,
                        contentColor = if (notifOk) goodFg else palette.onPrimary),
                    contentPadding = PaddingValues(horizontal = 14.dp)) {
                    Text(if (notifOk) "已打开" else "去打开", fontSize = 12.sp)
                }
            }
            // R158b · 用户明确「教程不要塞进应用里」：长说明、图文步骤、
            // 箭头流程全部撤掉，只留按钮 + 状态。说明放沙盒方案文档，不进 APK。
            PermRow(UiIcon.SHIELD, "忽略电池优化", batOk, "后台不被系统掐断") {
                if (!KeepAlive.requestIgnoreBattery(c))
                    Toast.makeText(c, "打不开设置页，请手动到应用详情里找",
                        Toast.LENGTH_SHORT).show()
            }
            PermRow(UiIcon.PROGRESS, "显示在其他应用上层", ovOk, "悬浮进度与朗读球需要") {
                if (!KeepAlive.requestOverlay(c))
                    Toast.makeText(c, "打不开设置页，请手动到应用详情里找",
                        Toast.LENGTH_SHORT).show()
            }
            PermEntryRow(UiIcon.SETTINGS, "应用详情", "系统设置") {
                if (!KeepAlive.openAppDetails(c))
                    Toast.makeText(c, "这台机器打不开应用详情", Toast.LENGTH_SHORT).show()
            }
        }
        }
        if (page == "files") {
            SettingsSection("音频文件", "本机", collapsible = false) {
                SettingLine(UiIcon.FOLDER, "本机音频",
                    "章成品 / 中间小块 · 按书分组 · 可勾选批量导出") {
                    Button(onClick = { browseOpen = true },
                        modifier = Modifier.height(40.dp),
                        shape = RoundedCornerShape(50),
                        contentPadding = PaddingValues(horizontal = 14.dp)) {
                        Text("浏览", fontSize = 12.sp)
                    }
                }
                // R354 · 「导出成品」与「清理中间小块」不再单列：全选即导出全部，
                // 勾选即精确删除，导出位置 / 结果 / 删除确认全在浏览窗口里。
                Text("已做好 $expCount 个章成品",
                    fontSize = 12.sp, color = Sub,
                    modifier = Modifier.padding(start = 43.dp, top = 2.dp))
                Text("导出与删除都在浏览窗口",
                    fontSize = 12.sp, color = Sub,
                    modifier = Modifier.padding(start = 43.dp, bottom = 2.dp))
            }
        }
        if (page == "dev") {
        SettingsSection("开发者工具", "排查", open = devOpen,
                        onToggle = { devOpen = it }) {
            // R142 · 日志定位：给开发者排查用，不是给使用者看的。
            Text("开发日志", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(3.dp))
            // R225 脱敏之后日志只留长度/哈希/id，这句旧提示会误导人以为有隐私风险
            Text("只记诊断信号，不记书名与正文", fontSize = 12.sp, color = Sub)
            Spacer(Modifier.height(8.dp))
            // R165 · 用户实证「一键复制 / 导出 md 也应该是按钮，要有圆角矩形的底」：
            // 原来只是两枚裸文字按钮，看着不像能按。两枚等宽，次/主靠底色区分。
            Row(Modifier.fillMaxWidth().padding(bottom = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = {
                    EventLog.ui("DIAG_COPY", "summary")
                    exportScope.launch {
                        val txt = withContext(Dispatchers.IO) { EventLog.exportSummary(c) }
                        diagClipboard.setText(AnnotatedString(txt))
                        Toast.makeText(c, "诊断摘要已复制，直接贴给开发者",
                            Toast.LENGTH_SHORT).show()
                    }
                },
                    modifier = Modifier.weight(1f).height(40.dp),
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Secondary, contentColor = OnSecondary),
                    contentPadding = PaddingValues(horizontal = 8.dp)) {
                    Text("一键复制摘要", fontSize = 12.sp)
                }
                Button(onClick = {
                    EventLog.ui("DIAG_EXPORT", "markdown")
                    val name = "tingben_diag_" +
                        java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US)
                            .format(java.util.Date()) + ".md"
                    try { exportLauncher.launch(name) }
                    catch (t: Throwable) {
                        UiErrors.storage("打不开系统保存界面，没法导出日志", t)
                    }
                },
                    modifier = Modifier.weight(1f).height(40.dp),
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = Primary, contentColor = palette.onPrimary),
                    contentPadding = PaddingValues(horizontal = 8.dp)) {
                    Text("导出完整 .md", fontSize = 12.sp)
                }
            }
            // R436 · 用户口径：上传日志归到「导出日志」这一块，跟「一键复制摘要 /
            // 导出完整 .md」同一处，不再藏在「版本 → 关于听本」里。卡片自带状态机，
            // 仍是唯一手动发起点；唯一改动是位置，上传链路一字未动。
            Spacer(Modifier.height(8.dp))
            LogUploadCard(c)
        }
        }
        }
        if (browseOpen) {
            LocalFilesDialog(
                roots = listOf("整章成品" to AudioLibrary.dir(c),
                               "中间小块" to File(c.filesDir, "work")),
                bookTitles = bookTitles,
                onSave = { f ->
                    pendingSave = f
                    try {
                        if (f.name.endsWith(".m4a", ignoreCase = true))
                            saveOneM4a.launch(f.name)
                        else saveOne.launch(f.name)
                    } catch (_: Throwable) { pendingSave = null }
                },
                onSaveSelected = { picked ->
                    // R347 · 一键导出：沿用「导出全部」已经设好的目录树。
                    // R355 · 没记住位置时不再只弹一句提示，直接打开系统文件夹选择，
                    // 选完由 treeLauncher → resumeExport 自动接着导，少点一次。
                    val tree = AudioExport.treeUri(c)
                    if (tree == null) {
                        pendingExport = picked
                        try { treeLauncher.launch(null) }
                        catch (_: Throwable) {
                            pendingExport = null
                            Toast.makeText(c, "先到「导出位置」里挑一个文件夹",
                                Toast.LENGTH_SHORT).show()
                        }
                    } else if (!exporting) {
                        exportScope.launch {
                            exporting = true
                            val res = withContext(Dispatchers.IO) {
                                AudioExport.exportPicked(c, tree,
                                    picked.map { (g, f) ->
                                        AudioExport.Item(
                                            AudioLibrary.safeName(g), f.name, f)
                                    })
                            }
                            exporting = false
                            val tail = when {
                                res.failed > 0 -> "，${res.failed} 个没导出去" +
                                    (if (res.reason.isNotEmpty()) "（${res.reason}）" else "")
                                res.skipped > 0 -> "，${res.skipped} 个已在文件夹里跳过"
                                else -> ""
                            }
                            exportResult = "已导出 ${res.ok} 个音频到「" +
                                AudioExport.treeLabel(c) + "」$tail"
                            Toast.makeText(c, exportResult, Toast.LENGTH_SHORT).show()
                        }
                    }
                },
                treeLabel = expTreeLabel,
                onPickTree = {
                    try { treeLauncher.launch(AudioExport.treeUri(c)) }
                    catch (_: Throwable) {
                        Toast.makeText(c, "这台机器打不开文件夹选择",
                            Toast.LENGTH_SHORT).show()
                    }
                },
                exportResult = exportResult,
                exporting = exporting,
                resumeExport = resumeExport,
                onResumed = { resumeExport = null },
                onDismiss = { browseOpen = false })
        }

    }
}

/** 按书分组递归列 WAV。
 *  中间小块实际在 work/<bookId>/v11/direct/all/ 第四层，旧的两层列举根本列不出来；
 *  bookId 是 UUID 也不该当组名露给用户，用书名替换，查不到的长 id 只留前 8 位。
 *  整章成品在 audio/<书名>/ 下，第一层目录名本身就是书名，直接沿用。 */
internal fun browseGroups(root: File, bookTitles: Map<String, String>): List<Pair<String, List<File>>> {
    val prefix = root.absolutePath + File.separator
    val byGroup = linkedMapOf<String, MutableList<File>>()
    try {
        root.walkTopDown().forEach { f ->
            // R308 · 章成品已改成 M4A，只列 WAV 会让「我的音频」空掉。
            if (!f.isFile || !(f.name.endsWith(".wav", ignoreCase = true) ||
                    f.name.endsWith(".m4a", ignoreCase = true))) return@forEach
            val rel = f.absolutePath.removePrefix(prefix)
            val top = rel.substringBefore(File.separatorChar, "")
            val group = when {
                top.isEmpty() -> root.name
                bookTitles.containsKey(top) -> bookTitles.getValue(top)
                top.length > 24 -> top.take(8) + "…"
                else -> top
            }
            byGroup.getOrPut(group) { mutableListOf() }.add(f)
        }
    } catch (_: Throwable) { }
    return byGroup.map { (g, fs) -> g to fs.sortedByDescending { it.lastModified() } }
        .sortedBy { it.first }
}

/** R347 · 行内自带「哪本书 · 第几章 / 第几段」：分组标题滚走了也认得出；
 *  完整文件名另占两行显示，长名不再被一行截断。
 *  R348 · 小块补上所属章号（复用 AudioTree 的 seg_chapters.json），
 *  长书名 / 长章名也不再被一行 Ellipsis 吃掉。 */
internal fun audioFileLabel(f: File, group: String, segChapter: Int? = null): String {
    val stem = f.nameWithoutExtension
    val chapter = Regex("""^(\d{3})_(.+)$""").matchEntire(stem)
    val legacy = Regex("""^chapter_[0-9a-fA-F]{8}_(\d{3})_[0-9a-fA-F]{8}$""")
        .matchEntire(stem)
    val seg = Regex("""^(?:chunk|direct)_(\d{4})$""").matchEntire(stem)
    return when {
        stem == "整本" -> "$group · 整本音频"
        chapter != null -> "$group · 第 ${chapter.groupValues[1].toIntOrNull() ?: 0} 章 · " +
            chapter.groupValues[2]
        legacy != null -> "$group · 第 ${legacy.groupValues[1].toIntOrNull() ?: 0} 章 · 旧版成品"
        seg != null -> "$group · " +
            (segChapter?.let { "第 ${it + 1} 章 · " } ?: "") +
            "第 ${seg.groupValues[1]} 段"
        else -> "$group · 音频文件"
    }
}

/** R348 · 文件名固定占两行。R349 看图后第三稿：两行放得下就整名折行、
 *  一个字都不省；只有两行也放不下才从中间省，开头与「段号 + 扩展名」
 *  一定留在屏幕上。旧版 30 字就省，把「稍微长一些」的名字白白掩盖了。 */
internal fun audioFileNameLines(name: String): String {
    val perLine = 19
    if (name.length <= perLine) return name
    if (name.length <= perLine * 2) {
        // R349 · 折在下划线附近，但尾部至少留 5 字符：
        // 不许把 .m4a / .wav 单独甩到第二行变成孤行。
        val window = (perLine - 12)..(perLine + 3)
        val cut = window.filter { i ->
            i in 1 until name.length &&
                (name.length - i) >= 5 &&
                (name[i] == '_' || name[i] == '.')
        }.minByOrNull { i -> if (i > perLine) i - perLine else perLine - i }
            ?: perLine
        return name.substring(0, cut) + "\n" + name.substring(cut)
    }
    return name.take(perLine) + "\n…" + name.takeLast(perLine)
}

/** R348 · 从文件往父目录找 seg_chapters.json，读不到就返回 null，
 *  只显示「第 N 段」，绝不猜一个章号糊上去。 */
internal fun browseSegChapter(f: File, seg: Int): Int? {
    var d = f.parentFile
    var hop = 0
    while (d != null && hop < 6) {
        val m = AudioTree.readSegChapters(d)
        if (m != null) return m[seg]
        d = d.parentFile
        hop++
    }
    return null
}

internal val browseSegName = Regex("""^(?:chunk|direct)_(\d{4})$""")
internal fun browseSegIndex(f: File): Int? =
    browseSegName.matchEntire(f.nameWithoutExtension)
        ?.groupValues?.get(1)?.toIntOrNull()

/** 本机音频目录的应用内浏览：按书分组列 M4A / WAV。
 *  R320 · 两个目录收进同一个弹层，用页签切。
 *  R347 · 两个页签都有多选 / 全选 / 选本组 / 一键导出；整行点击切换勾选，
 *  单文件「另存」原样保留在行尾；文件名固定留两行、长名折行不再被截断。
 *  R348 · 补「反选」、行内章号、长名两行首尾可见、导出中锁按钮防连点。 */
@Composable
internal fun LocalFilesDialog(roots: List<Pair<String, File>>,
                              bookTitles: Map<String, String>,
                              onSave: (File) -> Unit,
                              onSaveSelected: (List<Pair<String, File>>) -> Unit,
                              treeLabel: String = "",
                              onPickTree: () -> Unit = {},
                              exportResult: String = "",
                              exporting: Boolean = false,
                              resumeExport: List<Pair<String, File>>? = null,
                              onResumed: () -> Unit = {},
                              onDismiss: () -> Unit) {
    val ctx = LocalContext.current
    var tab by remember { mutableStateOf(0) }
    // R355 · 窗口标题固定写「本机音频」，不再和页签里的「整章成品」
    // 顶着头重复一遍；页签只管切目录，标题只管说这个窗口是什么。
    val root = roots[tab].second
    // R354 · 删除后让分组重新列一次，列表不再停留在已删掉的文件上。
    var listTick by remember { mutableStateOf(0) }
    val groups = remember(root.absolutePath, listTick) { browseGroups(root, bookTitles) }
    var deleting by remember { mutableStateOf(false) }
    var confirmDelete by remember { mutableStateOf(false) }
    val clearScope = rememberCoroutineScope()
    val total = groups.sumOf { it.second.size }
    // R355 · 系统文件夹选完回来，把刚才那次「导出」接着做完。
    LaunchedEffect(resumeExport) {
        resumeExport?.let { onSaveSelected(it) }
        onResumed()
    }
    // 切页签即清空勾选，避免跨页签把别处的选中项一起导出去。
    var picked by remember(tab) { mutableStateOf(emptySet<String>()) }
    val byPath = remember(groups) {
        groups.flatMap { (g, fs) -> fs.map { f -> f.absolutePath to (g to f) } }.toMap()
    }
    val allPaths = remember(groups) { byPath.keys.toSet() }
    val allOn = total > 0 && picked.size == total
    Dialog(onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Card(Modifier.fillMaxWidth(0.92f), shape = RoundedCornerShape(HiCardRadius)) {
            Column(Modifier.padding(14.dp)) {
                // R354 · 与调音台同款：红色实心圆底 + 白色粗叉，44dp 可点区。
                // 一个界面只留一个出口，底部「关闭」文字按钮一并撤掉。
                Row(Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("本机音频", fontSize = 15.sp,
                            fontWeight = FontWeight.SemiBold)
                        Spacer(Modifier.height(3.dp))
                        Text("按书分组 · $total 个 · 勾选后可批量导出",
                            fontSize = 12.sp, color = Sub)
                    }
                    Box(Modifier.size(44.dp)
                            .clip(RoundedCornerShape(22.dp))
                            .background(Color(0xFFE53935))
                            .clickable { onDismiss() },
                        contentAlignment = Alignment.Center) {
                        IconClose(Color.White, Modifier.size(20.dp))
                    }
                }
                Spacer(Modifier.height(10.dp))
                Row(Modifier.fillMaxWidth()
                    .background(PrimarySoft, RoundedCornerShape(12.dp))
                    .padding(3.dp)) {
                    roots.forEachIndexed { i, (name, _) ->
                        val on = i == tab
                        Box(Modifier.weight(1f).height(32.dp)
                            .background(if (on) palette.card else Color.Transparent,
                                RoundedCornerShape(8.dp))
                            .clickable { tab = i },
                            contentAlignment = Alignment.Center) {
                            Text(name, fontSize = 12.sp,
                                fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                                color = if (on) Primary else Sub)
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                // R355 · 导出位置挪到底部与「删除 / 导出」同一排；
                // 没记住位置时点「导出」直接弹系统文件夹选择，选完自动续导。
                Text(if (treeLabel.isEmpty()) "导出位置 · 未设置"
                    else "导出位置 · " + treeLabel,
                    fontSize = 12.sp, color = Sub, maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(bottom = 2.dp))
                if (exportResult.isNotEmpty()) {
                    Text(exportResult, fontSize = 12.sp, color = Sub,
                        modifier = Modifier.padding(bottom = 2.dp))
                }
                Spacer(Modifier.height(2.dp))
                // R347 · 全选 / 已选合计：两个页签共用同一行，不额外占一层。
                Row(Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically) {
                    // R348 · 看图后调整：勾了一部分时给半选态，
                    // 不再「勾着 3 个、框却是空的」让人以为没勾上。
                    TriStateCheckbox(
                        state = when {
                            picked.isEmpty() -> ToggleableState.Off
                            allOn -> ToggleableState.On
                            else -> ToggleableState.Indeterminate
                        },
                        onClick = {
                            picked = if (allOn) emptySet() else allPaths
                        },
                        modifier = Modifier.size(30.dp))
                    Text(if (allOn) "取消全选" else "全选",
                        fontSize = 12.sp, color = Primary,
                        modifier = Modifier.clickable {
                            picked = if (allOn) emptySet() else allPaths
                        })
                    // R348 · 反选：勾了大半本、只想导剩下几段时不用从头点。
                    Text("反选", fontSize = 12.sp, color = Sub,
                        modifier = Modifier.clickable { picked = allPaths - picked }
                            .padding(horizontal = 10.dp, vertical = 2.dp))
                    Spacer(Modifier.weight(1f))
                    val mb = picked.mapNotNull { byPath[it]?.second }
                        .sumOf { it.length() } / 1024f / 1024f
                    Text("已选 ${picked.size} / $total" +
                        (if (picked.isEmpty()) "" else " · %.1f MB".format(mb)),
                        fontSize = 12.sp, color = Sub)
                }
                Spacer(Modifier.height(2.dp))
                if (groups.isEmpty()) {
                    Text("这里现在没有音频文件", fontSize = 12.sp, color = Sub)
                } else {
                    LazyColumn(Modifier.heightIn(max = 380.dp)) {
                        groups.forEach { (g, fs) ->
                            item(key = "group_$g") {
                                Row(Modifier.fillMaxWidth()
                                    .padding(start = 10.dp, end = 10.dp,
                                        top = 8.dp, bottom = 3.dp),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    Text("$g · ${fs.size} 个", fontSize = 12.sp,
                                        color = Primary,
                                        fontWeight = FontWeight.SemiBold,
                                        modifier = Modifier.weight(1f))
                                    Text(if (fs.all { it.absolutePath in picked })
                                            "取消本组" else "选本组",
                                        fontSize = 12.sp, color = Sub,
                                        modifier = Modifier.clickable {
                                            val ps = fs.map { it.absolutePath }.toSet()
                                            picked = if (ps.all { it in picked })
                                                picked - ps else picked + ps
                                        }.padding(horizontal = 8.dp, vertical = 2.dp))
                                }
                            }
                            items(fs, key = { it.absolutePath }) { f ->
                                val on = f.absolutePath in picked
                                // R348 · IO 只在文件第一次进列表时做一次，重组不重读。
                                val segCh = remember(f.absolutePath) {
                                    browseSegIndex(f)?.let { browseSegChapter(f, it) }
                                }
                                Row(
                                    Modifier.fillMaxWidth()
                                        .clip(RoundedCornerShape(12.dp))
                                        .background(
                                            if (on) PrimarySoft else Color.Transparent,
                                            RoundedCornerShape(12.dp))
                                        .clickable {
                                            picked = if (on) picked - f.absolutePath
                                                else picked + f.absolutePath
                                        }
                                        .padding(horizontal = 8.dp, vertical = 9.dp),
                                    verticalAlignment = Alignment.Top) {
                                    Checkbox(checked = on, onCheckedChange = null,
                                        modifier = Modifier.padding(top = 4.dp)
                                            .size(26.dp))
                                    Column(Modifier.weight(1f).padding(start = 4.dp)) {
                                        // R348 · 书名 / 章名长也不截断，最多两行。
                                        Text(audioFileLabel(f, g, segCh), fontSize = 12.sp,
                                            fontWeight = FontWeight.SemiBold,
                                            maxLines = 2,
                                            lineHeight = 15.sp)
                                        // R347 · 文件名固定留两行；R348 · 超长从中间省，
                                        // 首尾（段号 + 扩展名）永远看得见。
                                        Text(audioFileNameLines(f.name),
                                            fontSize = 11.sp, color = Sub,
                                            maxLines = 2,
                                            overflow = TextOverflow.Ellipsis,
                                            lineHeight = 13.sp,
                                            modifier = Modifier.heightIn(min = 30.dp)
                                                .padding(top = 2.dp))
                                    }
                                    // R348 · 看图后调整：格式标签挪到体积下面，
                                    // 左侧只留「哪章哪段 + 两行文件名」，不再五行挤一格。
                                    Column(horizontalAlignment = Alignment.End,
                                        modifier = Modifier.padding(top = 4.dp)) {
                                        Text("%.1f MB".format(
                                            f.length() / 1024f / 1024f),
                                            fontSize = 12.sp, color = Sub)
                                        Text(if (f.name.endsWith(".m4a",
                                                ignoreCase = true)) "M4A · 章音频"
                                            else "WAV · 中间小块",
                                            fontSize = 11.sp, color = Sub)
                                        // 单文件另存原样保留，只是从「点整行」挪到行尾。
                                        TextButton(onClick = { onSave(f) },
                                            modifier = Modifier.height(40.dp),
                                            contentPadding = PaddingValues(
                                                horizontal = 8.dp)) {
                                            Text("另存", fontSize = 12.sp,
                                                color = Primary)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                if (confirmDelete) {
                    // R354 · 破坏性动作就地换成确认条，不另叠一层弹窗：
                    // 写清删几个、删了不可恢复，取消 / 确认都在同一行。
                    Row(Modifier.fillMaxWidth()
                            .background(Warn.copy(alpha = 0.10f),
                                RoundedCornerShape(12.dp))
                            .padding(horizontal = 8.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text("删掉选中的 ${picked.size} 个音频？不可恢复",
                            fontSize = 12.sp, color = Warn,
                            modifier = Modifier.weight(1f))
                        TextButton(onClick = { confirmDelete = false },
                            modifier = Modifier.height(40.dp)) {
                            Text("取消", fontSize = 12.sp, color = Sub)
                        }
                        TextButton(onClick = {
                                val targets = picked.mapNotNull { byPath[it]?.second }
                                confirmDelete = false
                                clearScope.launch {
                                    deleting = true
                                    val n = withContext(Dispatchers.IO) {
                                        targets.count {
                                            runCatching { it.delete() }.getOrDefault(false)
                                        }
                                    }
                                    listTick++
                                    picked = emptySet()
                                    deleting = false
                                    Toast.makeText(ctx, "已删除 $n 个音频",
                                        Toast.LENGTH_SHORT).show()
                                }
                            }, modifier = Modifier.height(40.dp)) {
                            Text("确认删除", fontSize = 12.sp, color = Warn,
                                fontWeight = FontWeight.Bold)
                        }
                    }
                } else {
                    Row(Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        // R355 · 改文件夹不用再滚回上面，和导出同一排。
                        Button(onClick = onPickTree,
                            modifier = Modifier.height(40.dp).weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = Secondary,
                                contentColor = OnSecondary),
                            contentPadding = PaddingValues(horizontal = 6.dp)) {
                            Text(if (treeLabel.isEmpty()) "导出位置"
                                else "位置 · " + treeLabel.take(6),
                                fontSize = 12.sp, maxLines = 1,
                                overflow = TextOverflow.Ellipsis)
                        }
                        // R354 · 原设置页「清理中间小块」并进来：只删勾中的那几个，
                        // 不再一锅端清掉整本临时段；警示色 + 二次确认。
                        Button(onClick = { confirmDelete = true },
                            enabled = picked.isNotEmpty() && !exporting && !deleting,
                            modifier = Modifier.height(40.dp).weight(1f),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = Warn.copy(alpha = 0.14f),
                                contentColor = Warn),
                            contentPadding = PaddingValues(horizontal = 6.dp)) {
                            Text(if (picked.isEmpty()) "删除选中"
                                else "删除选中 · ${picked.size} 个", fontSize = 12.sp,
                                maxLines = 1)
                        }
                        Button(onClick = {
                                onSaveSelected(picked.mapNotNull { byPath[it] })
                            },
                            enabled = picked.isNotEmpty() && !exporting,
                            modifier = Modifier.height(40.dp).weight(1.15f),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = Primary,
                                contentColor = palette.onPrimary),
                            contentPadding = PaddingValues(horizontal = 6.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                // R349 · 与形态图一致：导出中给转圈，不只是变灰的文字
                                if (exporting) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(14.dp),
                                        strokeWidth = 2.dp,
                                        color = palette.onPrimary)
                                    Spacer(Modifier.width(6.dp))
                                }
                                Text(if (exporting) "正在导出…"
                                    else if (picked.isEmpty()) "导出选中"
                                    else "导出选中 · ${picked.size} 个", fontSize = 12.sp,
                                    maxLines = 1)
                            }
                        }
                    }
                }
            }
        }
    }
}


/** R354 · 设置首页的板块入口：整行可点，前导图标与右端箭头都是代码画的矢量图形，
 *  不拿一个汉字放大冒充图标。入口只负责翻页，板块内容各自在单独一页里。 */
@Composable
internal fun SettingsEntry(icon: UiIcon, title: String, hint: String, go: () -> Unit) {
    Row(
        Modifier.fillMaxWidth()
            .clip(RoundedCornerShape(HiChipRadius))
            .clickable(onClick = go)
            .padding(vertical = 10.dp, horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(Modifier.size(32.dp)
                .background(PrimarySoft, RoundedCornerShape(12.dp)),
            contentAlignment = Alignment.Center) {
            UiIconGlyph(icon, Primary, 18.dp)
        }
        Spacer(Modifier.width(11.dp))
        Column(Modifier.weight(1f)) {
            Text(title, fontSize = HiSectionSp, fontWeight = FontWeight.Bold,
                color = palette.text)
            Spacer(Modifier.height(2.dp))
            Text(hint, fontSize = HiMicroSp, color = Sub.copy(alpha = HiHairAlpha), maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(6.dp))
        ChevronRight(Sub, Modifier.size(16.dp))
    }
}

@Composable
internal fun ChevronRight(tint: Color, modifier: Modifier = Modifier) {
    Canvas(modifier) {
        val w = size.width
        val h = size.height
        val p = w * 0.30f
        val sw = (w * 0.10f).coerceAtLeast(1.6.dp.toPx())
        drawLine(tint, Offset(p, h * 0.25f), Offset(w - p, h * 0.50f),
            sw, StrokeCap.Round)
        drawLine(tint, Offset(w - p, h * 0.50f), Offset(p, h * 0.75f),
            sw, StrokeCap.Round)
    }
}

/**
 * R390 · 设置子页标题的唯一映射表：主顶栏（AppChrome.AppTopBar）按当前 page
 * 显示「返回箭头 + 这一页叫什么」，设置首页仍显示「设置」。
 * 设置页自身不再画第二条标题行（真机截图实证两层重复、白占一整行）。
 */
internal fun settingsPageTitle(page: String): String = when (page) {
    "appearance" -> "外观设置"
    "runtime" -> "运行与通知"
    "produce" -> "制作设置"
    "perms" -> "权限管理"
    "files" -> "音频文件"
    "dev" -> "开发者工具"
    "gateway" -> "语音网关"
    "relay" -> "跨网中继"
    "archive" -> "请求文本"
    else -> "设置"
}
