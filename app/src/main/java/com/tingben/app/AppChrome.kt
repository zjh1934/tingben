package com.tingben.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.border
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.Dp
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

internal const val TAB_LIBRARY = 0
internal const val TAB_TASKS = 1
internal const val TAB_AUDIO = 2
internal const val TAB_NONE = -1

// R162 · 抽屉不再是一组功能导航项，而是「我导进去的书」。
// 这几个 id 只留着给旧状态恢复与历史脚本兼容，界面一处都不再渲染它们。
internal const val NAV_LIBRARY = 0
internal const val NAV_TASKS = 1
internal const val NAV_AUDIO = 2
internal const val NAV_SETTINGS = 3
internal const val NAV_MIXER = 4
internal const val NAV_MODELS = 5
internal const val NAV_INPUT = 6

internal data class ChromeSpec(
    val title: String,
    val activeTab: Int = TAB_NONE,
    val showImport: Boolean = false,
    val showSettings: Boolean = false,
    // R272 · ☰（书架抽屉）只在首页出现，二级页顶栏不再挂它。
    val showMenu: Boolean = false,
    // 统一层级：根级页没有返回键，二级页一律由顶栏给同一枚返回键。
    val canBack: Boolean = false,
)

// 代码绘制的返回箭头，不再用「‹」字符当图标。
@Composable
private fun BackChevron(tint: Color) {
    Canvas(modifier = Modifier.size(22.dp)) {
        val w = size.width
        val h = size.height
        val p = Path().apply {
            moveTo(w * 0.62f, h * 0.22f)
            lineTo(w * 0.34f, h * 0.50f)
            lineTo(w * 0.62f, h * 0.78f)
        }
        drawPath(
            p, color = tint,
            style = Stroke(
                width = 2.2.dp.toPx(),
                cap = StrokeCap.Round,
                join = StrokeJoin.Round
            )
        )
    }
}

// R162 · 右上角齿轮：代码绘制，不用「⚙」字符，深浅主题都随色板取色。
@Composable
private fun GearIcon(tint: Color) {
    Canvas(modifier = Modifier.size(21.dp)) {
        val cx = size.width / 2f
        val cy = size.height / 2f
        val r = size.minDimension / 2f
        val center = Offset(cx, cy)
        // R169 · 真齿轮轮廓：8 枚方齿与轮体连成一条起伏闭合路径。
        // 第一版只是把射线加粗，画出来仍像太阳/亮度；用户要的是齿轮（点它进设置）。
        val teeth = 8
        // Double 运算完再转 Float：Kotlin 不允许 Float × Double / Float ÷ Int
        // 的隐式提升，写成 2f * PI 真编译会直接报错（静态脚本看不见）。
        val step = (2.0 * kotlin.math.PI / teeth).toFloat()
        val root = r * 0.68f
        val tip = r * 0.96f
        val gear = Path()
        var first = true
        for (i in 0 until teeth) {
            val a = i * step
            for ((ang, rad) in listOf(
                a + step * 0.00f to root,
                a + step * 0.18f to tip,
                a + step * 0.32f to tip,
                a + step * 0.50f to root
            )) {
                val x = cx + kotlin.math.cos(ang) * rad
                val y = cy + kotlin.math.sin(ang) * rad
                if (first) { gear.moveTo(x, y); first = false } else gear.lineTo(x, y)
            }
        }
        gear.close()
        drawPath(gear, color = tint,
            style = Stroke(width = 2.dp.toPx(), join = StrokeJoin.Round))
        drawCircle(tint, radius = r * 0.26f, center = center,
            style = Stroke(width = 2.dp.toPx()))
    }
}

/** 品牌标记：和桌面图标同一张矢量图。 */
@Composable
internal fun BrandMark(size: Dp) {
    Box(
        Modifier.size(size).clip(RoundedCornerShape(size * 0.28f))
            .background(Brush.linearGradient(listOf(Color(0xFF3B678F), Color(0xFF1D3550)))),
        contentAlignment = Alignment.Center
    ) {
        Image(painterResource(R.drawable.ic_launcher_art), contentDescription = null,
            modifier = Modifier.requiredSize(size * 1.5f))
    }
}

/** 书架入口：两本立着、一本斜靠，比「☰」更说得清点开是什么。 */
@Composable
private fun ShelfIcon(tint: Color) {
    Canvas(Modifier.size(22.dp).semantics { contentDescription = "打开书架" }) {
        val w = size.width; val h = size.height
        val sw = 2.dp.toPx()
        fun ln(x1: Float, y1: Float, x2: Float, y2: Float) =
            drawLine(tint, Offset(w * x1, h * y1), Offset(w * x2, h * y2),
                strokeWidth = sw, cap = StrokeCap.Round)
        ln(0.14f, 0.16f, 0.14f, 0.84f)
        ln(0.40f, 0.30f, 0.40f, 0.84f)
        ln(0.62f, 0.20f, 0.88f, 0.84f)
    }
}

@Composable
internal fun AppTopBar(
    spec: ChromeSpec,
    onMenu: () -> Unit,
    onImport: () -> Unit,
    onSettings: () -> Unit,
    surface: Color,
    primary: Color,
    onBack: (() -> Unit)? = null,
    trailing: @Composable RowScope.() -> Unit = {},
) {
    Row(
        Modifier.fillMaxWidth().background(surface).heightIn(min = 60.dp)
            .padding(horizontal = 8.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (spec.canBack && onBack != null) {
            IconButton(onClick = onBack) { BackChevron(palette.text) }
        }
        if (spec.showMenu) {
            IconButton(onClick = onMenu) { ShelfIcon(primary) }
        }
        Spacer(Modifier.width(4.dp))
        if (spec.title.isNotEmpty()) {
            Text(
                spec.title,
                style = MaterialTheme.typography.titleLarge,
                color = palette.text,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f).basicMarquee()
            )
        } else {
            if (spec.showMenu) {
                BrandMark(30.dp)
                Spacer(Modifier.width(10.dp))
                Text("书声", fontFamily = BrandFont, fontSize = 22.sp,
                    fontWeight = FontWeight.Bold, color = palette.text)
            }
            Spacer(Modifier.weight(1f))
        }
        if (spec.showSettings) {
            IconButton(onClick = onSettings) { GearIcon(primary) }
        }
        if (spec.showImport) {
            Button(
                onClick = onImport,
                shape = RoundedCornerShape(HiChipRadius),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp)
            ) { Text("导入", fontSize = 14.sp, fontWeight = FontWeight.SemiBold) }
        }
        trailing()
    }
}

/**
 * R230 · 抽屉壳按常见侧滑抽屉重排：
 *   · 顶部标题单独一行，「导入」独占一整排（主页右上角 ＋ 撤掉后这里是常驻入口）
 *   · 中间是书列表
 *   · 左下角一枚设置（主页右上角齿轮撤掉后收在这里）
 * 模型 / 调音台 / 任务 / 输入朗读仍各归其位，不再往抽屉塞功能菜单。
 */
/**
 * R244 · 顶栏字按钮改代码自绘图标：混音推子 / 任务清单 / 停止 / 播放。
 * 用户口径「几竖加几竖里面有几个点」「三角和两竖」；全部 Canvas 画、不引图标库，
 * 深浅主题随调用方传的 tint。界面上不再出现文字，无障碍文案走 semantics。
 * internal 是因为 MainActivity 的顶栏要跨文件调用；本文件不参与 ui_sources 合并视图。
 */
@Composable
internal fun MixerIcon(tint: Color, label: String = "调音",
                       modifier: Modifier = Modifier.size(18.dp)) {
    Canvas(modifier.semantics { contentDescription = label }) {
        val w = size.width; val h = size.height
        val sw = 2.dp.toPx()
        for (i in 0..2) {
            val x = w * (0.20f + 0.30f * i)
            // R246 · drawLine 没有 (Color, Offset, Offset, Stroke) 重载，
            // 真编译报 None of the following candidates is applicable
            drawLine(tint, Offset(x, h * 0.08f), Offset(x, h * 0.92f),
                strokeWidth = sw, cap = StrokeCap.Round)
        }
        // 三根推子上各一枚滑块，高度错开才像调音台
        val ys = listOf(0.32f, 0.62f, 0.44f)
        for (i in 0..2) {
            drawCircle(tint, radius = w * 0.11f,
                center = Offset(w * (0.20f + 0.30f * i), h * ys[i]))
        }
    }
}

@Composable
internal fun TasksIcon(tint: Color, label: String = "任务",
                       modifier: Modifier = Modifier.size(18.dp)) {
    Canvas(modifier.semantics { contentDescription = label }) {
        val w = size.width; val h = size.height
        val sw = 2.dp.toPx()
        for (i in 0..2) {
            val y = h * (0.22f + 0.28f * i)
            drawCircle(tint, radius = w * 0.055f, center = Offset(w * 0.16f, y))
            drawLine(tint, Offset(w * 0.34f, y), Offset(w * 0.88f, y),
                strokeWidth = sw, cap = StrokeCap.Round)
        }
    }
}

@Composable
internal fun StopIcon(tint: Color, label: String = "停止",
                      modifier: Modifier = Modifier.size(18.dp)) {
    Canvas(modifier.semantics { contentDescription = label }) {
        val w = size.width; val h = size.height
        val sq = Path().apply {
            moveTo(w * 0.26f, h * 0.26f); lineTo(w * 0.74f, h * 0.26f)
            lineTo(w * 0.74f, h * 0.74f); lineTo(w * 0.26f, h * 0.74f); close()
        }
        drawPath(sq, color = tint)
    }
}

@Composable
internal fun PlayIcon(tint: Color, label: String = "继续",
                      modifier: Modifier = Modifier.size(18.dp)) {
    Canvas(modifier.semantics { contentDescription = label }) {
        val w = size.width; val h = size.height
        val tri = Path().apply {
            moveTo(w * 0.28f, h * 0.14f); lineTo(w * 0.86f, h * 0.50f)
            lineTo(w * 0.28f, h * 0.86f); close()
        }
        drawPath(tri, color = tint)
    }
}

@Composable
private fun DrawerFootButton(label: String, desc: String, mod: Modifier,
                             icon: UiIcon?, onClick: () -> Unit) {
    Row(
        mod.height(46.dp).clip(RoundedCornerShape(HiChipRadius))
            .background(palette.card)
            .border(1.dp, palette.line, RoundedCornerShape(HiChipRadius))
            .clickable { onClick() }
            .semantics { contentDescription = desc },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.Center
    ) {
        if (icon != null) {
            UiIconGlyph(icon, palette.primary, 18.dp)
            Spacer(Modifier.width(8.dp))
        }
        Text(label, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = palette.text)
    }
}

@Composable
internal fun AppDrawerSheet(
    onImport: () -> Unit,
    onSettings: () -> Unit,
    surface: Color,
    content: @Composable () -> Unit
) {
    var showAbout by remember { mutableStateOf(false) }
    ModalDrawerSheet(
        modifier = Modifier.requiredWidth(308.dp),
        drawerContainerColor = surface
    ) {
        Column(Modifier.fillMaxSize().padding(top = 14.dp, bottom = 8.dp)) {
            Row(Modifier.padding(horizontal = 18.dp),
                verticalAlignment = Alignment.CenterVertically) {
                BrandMark(44.dp)
                Spacer(Modifier.width(12.dp))
                Column {
                    Text("书声", fontFamily = BrandFont, fontSize = 22.sp,
                        fontWeight = FontWeight.Bold, color = palette.text)
                    Text("把书念给你听", fontSize = HiCaptionSp, color = palette.sub)
                }
            }
            Spacer(Modifier.height(16.dp))
            Button(
                onClick = onImport,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 18.dp).height(48.dp),
                shape = RoundedCornerShape(HiChipRadius)
            ) { Text("＋  导入一本书", fontSize = 15.sp, fontWeight = FontWeight.SemiBold) }
            Box(Modifier.weight(1f)) { content() }
            val ctx = androidx.compose.ui.platform.LocalContext.current
            Row(Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                DrawerFootButton("设置", "打开设置", Modifier.weight(1f),
                    UiIcon.SETTINGS, onSettings)
                DrawerFootButton("关于 v" + BuildConfig.VERSION_NAME,
                    "关于书声，版本 " + BuildConfig.VERSION_NAME,
                    Modifier.weight(1f), null) { showAbout = true }
            }
            if (showAbout) AboutScreen(ctx) { showAbout = false }
        }
    }
}

/** 抽屉书单那条小横条：按住往下拖一段刷新。R155 查实全软件只有这一处刷新手势。 */
@Composable
internal fun RefreshStrip(
    onRefresh: () -> Unit,
    primary: Color,
    primarySoft: Color,
    sub: Color,
) {
    var pulled by remember { mutableStateOf(false) }
    Box(
        Modifier
            .fillMaxWidth()
            .height(if (pulled) 30.dp else 22.dp)
            .background(if (pulled) primarySoft else Color.Transparent, RoundedCornerShape(12.dp))
            // R328 · 主页改成输入框后书列表搬进抽屉，原来刷新热区被页面开关挡着
            // 不渲染，等于把全软件唯一的刷新入口弄丢了。现在常显，且下拉之外
            // 点一下也能刷新：整页下拉手势与 LazyColumn 滚动抢事件，风险高于收益，
            // 不硬上；「刷新能力不丢」这条按可见热区 + 双触发方式兑现。
            .clickable { onRefresh() }
            .pointerInput(Unit) {
                var acc = 0f
                detectVerticalDragGestures(
                    onDragStart = { acc = 0f },
                    onDragEnd = {
                        if (acc > 55f) onRefresh()
                        pulled = false
                        acc = 0f
                    },
                    onVerticalDrag = { _, dy ->
                        if (dy > 0) {
                            acc += dy
                            pulled = acc > 20f
                        }
                    }
                )
            },
        contentAlignment = Alignment.Center
    ) {
        Box(
            Modifier
                .width(if (pulled) 44.dp else 26.dp)
                .height(3.dp)
                .background(if (pulled) primary else sub.copy(alpha = 0.35f), RoundedCornerShape(50))
        )
    }
}
