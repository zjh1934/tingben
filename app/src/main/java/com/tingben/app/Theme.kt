package com.tingben.app

import android.app.Activity
import android.content.Context
import android.content.res.Configuration
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowInsetsControllerCompat

internal data class Pal(
    val bg: Color, val card: Color, val primary: Color, val primarySoft: Color,
    val sub: Color, val good: Color, val line: Color, val warn: Color,
    val text: Color, val onPrimary: Color, val grey: Color, val onWarn: Color,
    val btnSecondary: Color, val onBtnSecondary: Color,
    val btnTertiary: Color, val onBtnTertiary: Color, val btnTertiaryLine: Color,
    /** 声波橙：只给品牌标记和「正在播放」用。 */
    val accent: Color
)

// 书声 3.0 · 亮白底 + 鲜紫主色 + 珊瑚点缀。
internal val LightPal = Pal(
    bg = Color(0xFFF6F6FB), card = Color(0xFFFFFFFF), primary = Color(0xFF5B4DF5),
    primarySoft = Color(0xFFEEECFF), sub = Color(0xFF6B6A7C), good = Color(0xFF0E9F62),
    line = Color(0xFFE9E8F1), warn = Color(0xFFD9620B), text = Color(0xFF17161F),
    onPrimary = Color(0xFFFFFFFF), grey = Color(0xFFCAC8D6), onWarn = Color(0xFFFFFFFF),
    btnSecondary = Color(0xFFEEECFF), onBtnSecondary = Color(0xFF4A3DD9),
    btnTertiary = Color(0xFFFFFFFF), onBtnTertiary = Color(0xFF4A3DD9),
    btnTertiaryLine = Color(0xFFD8D5EE), accent = Color(0xFFFF6B7D)
)

// 深色下文字保持白色、对比明显，层次交给字号、字重和底色块。
internal val DarkPal = Pal(
    bg = Color(0xFF0F0F16), card = Color(0xFF1A1A25), primary = Color(0xFFA89FFF),
    primarySoft = Color(0xFF2C2954), sub = Color(0xFFE3E1EE), good = Color(0xFF4FD99A),
    line = Color(0xFF2D2C3C), warn = Color(0xFFFFB25A), text = Color(0xFFFFFFFF),
    onPrimary = Color(0xFF17123F), grey = Color(0xFF6D6B80), onWarn = Color(0xFF2A1500),
    btnSecondary = Color(0xFF38356A), onBtnSecondary = Color(0xFFFFFFFF),
    btnTertiary = Color(0xFF1A1A25), onBtnTertiary = Color(0xFFFFFFFF),
    btnTertiaryLine = Color(0xFF4A4866), accent = Color(0xFFFF8C9A)
)

private var _appThemeDark by mutableStateOf(false)

internal val appThemeDark: Boolean get() = _appThemeDark

internal val palette: Pal get() = if (_appThemeDark) DarkPal else LightPal

// 全站尺寸令牌：改一处，各页面一起跟着走。
internal val HiPagePad = 18.dp
internal val HiCardPad = 16.dp
internal val HiCardRadius = 20.dp
internal val HiChipRadius = 14.dp
internal val HiSectionGap = 16.dp
internal val HiTitleSp = 20.sp
internal val HiSectionSp = 14.sp
internal val HiBodySp = 14.sp
internal val HiCaptionSp = 12.sp
internal val HiMicroSp = 11.sp
internal const val HiHairAlpha = 0.55f

/** 书名、页面标题、品牌字用衬线体，读书的气质从这里来。 */
internal val BrandFont = FontFamily.Serif

private val AppTypography = Typography(
    headlineSmall = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.Bold,
        fontFamily = BrandFont, lineHeight = 28.sp),
    titleLarge = TextStyle(fontSize = HiTitleSp, fontWeight = FontWeight.Bold,
        fontFamily = BrandFont),
    titleMedium = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 15.sp),
    bodyMedium = TextStyle(fontSize = HiSectionSp),
    bodySmall = TextStyle(fontSize = HiCaptionSp),
    labelLarge = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
    labelSmall = TextStyle(fontSize = HiMicroSp)
)

internal fun isSystemNight(c: Context): Boolean =
    (c.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
        Configuration.UI_MODE_NIGHT_YES

internal fun applyAppTheme(c: Context, mode: Int) {
    _appThemeDark = when (mode) {
        1 -> false
        2 -> true
        else -> isSystemNight(c)
    }
}

@Composable
internal fun TingbenTheme(content: @Composable () -> Unit) {
    val dark = appThemeDark
    val view = LocalView.current
    DisposableEffect(dark) {
        val window = (view.context as? Activity)?.window
        if (window != null) {
            val controller = WindowInsetsControllerCompat(window, view)
            controller.isAppearanceLightStatusBars = !dark
            controller.isAppearanceLightNavigationBars = !dark
        }
        onDispose { }
    }
    val p = palette
    val scheme = if (dark) {
        darkColorScheme(
            primary = p.primary, background = p.bg, surface = p.card,
            onPrimary = p.onPrimary, onBackground = p.text, onSurface = p.text,
            outline = p.line
        )
    } else {
        lightColorScheme(
            primary = p.primary, background = p.bg, surface = p.card,
            onPrimary = p.onPrimary, onBackground = p.text, onSurface = p.text,
            outline = p.line
        )
    }.withAppRoles(p)
    // 外层只给圆角；内层沿用同一圆角，再接统一排版。
    MaterialTheme(colorScheme = scheme, shapes = AppShapes) {
        MaterialTheme(colorScheme = scheme, typography = AppTypography, content = content)
    }
}

// 弹窗、下拉菜单、开关、滑块、输入框用到的颜色角色。不补齐时它们走
// Material 默认的紫灰色，和项目色板对不上。
private fun ColorScheme.withAppRoles(p: Pal): ColorScheme = copy(
    primaryContainer = p.primarySoft, onPrimaryContainer = p.text,
    secondary = p.primary, onSecondary = p.onPrimary,
    secondaryContainer = p.btnSecondary, onSecondaryContainer = p.onBtnSecondary,
    tertiary = p.good, onTertiary = p.onPrimary,
    surfaceVariant = p.primarySoft, onSurfaceVariant = p.sub,
    surfaceTint = p.card, outlineVariant = p.line,
    error = p.warn, onError = p.onWarn,
    surfaceContainerLowest = p.card, surfaceContainerLow = p.card,
    surfaceContainer = p.card, surfaceContainerHigh = p.card,
    surfaceContainerHighest = p.primarySoft
)

// 菜单、输入框、卡片、弹窗的圆角与页面卡片同一套节奏。
private val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(12.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(HiChipRadius),
    large = RoundedCornerShape(HiCardRadius),
    extraLarge = RoundedCornerShape(28.dp)
)
