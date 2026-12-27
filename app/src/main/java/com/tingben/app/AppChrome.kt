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

@Composable
private fun BackChevron(tint: Color) = UiGlyph(UiIcon.BACK, tint, Modifier.size(24.dp))

@Composable
private fun GearIcon(tint: Color) = UiGlyph(UiIcon.SETTINGS, tint, Modifier.size(22.dp))

/** 品牌标记：和桌面图标同一张矢量图。 */
@Composable
internal fun BrandMark(size: Dp) {
    Box(
        Modifier.size(size).clip(RoundedCornerShape(size * 0.28f))
            .background(Brush.linearGradient(listOf(Color(0xFF6D5BFF), Color(0xFF8A55F7), Color(0xFFFF6B8B)))),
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

@Composable
internal fun MixerIcon(tint: Color, label: String = "调音",
                       modifier: Modifier = Modifier.size(22.dp)) =
    UiGlyph(UiIcon.MIXER, tint, modifier.semantics { contentDescription = label })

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

