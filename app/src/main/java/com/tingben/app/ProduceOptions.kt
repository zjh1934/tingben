package com.tingben.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// R320 · 原来选中与未选中底色都取 primarySoft，四个档位看着全一样，
// 只能靠文字深浅猜选了哪个。现在未选中淡底、选中实底加一圈主色描边。

/**
 * R341 · 合成设置的四组参数原来是「制作设置页」时代的裸控件：
 * 粗体标题 + 灰字 + 三枚等宽色块连着排，和设置页 SettingLine /
 * 主题三段选择器不是一套语言，看着像外挂进来的。
 * 现在对齐设置页：32dp 前导图标槽、标题右端亮出当前值、下方一条
 * 柔底分段选择器（选中实底 + 主色描边），与「主题」那一行完全同款。
 * 调用签名、label / hint / options 一字未改（r114/r197/r221/r231 按它定位）。
 */
@Composable
fun <T> OptionRow(
    label: String,
    hint: String = "",
    options: List<Pair<T, String>>,
    current: T,
    onChange: (T) -> Unit
) {
    val icon = when {
        label.contains("停顿") -> UiIcon.PAUSE
        label.contains("重试") -> UiIcon.LOOP
        label.contains("合成整章") -> UiIcon.MERGE
        label.contains("删掉") -> UiIcon.DELETE
        label.contains("衔接") -> UiIcon.SYNTH
        else -> UiIcon.SETTINGS
    }
    Column(Modifier.fillMaxWidth().padding(vertical = 10.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(36.dp)
                .background(palette.primarySoft, RoundedCornerShape(12.dp)),
                contentAlignment = Alignment.Center) {
                UiIconGlyph(icon, palette.primary, 20.dp)
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(label, fontSize = HiSectionSp, fontWeight = FontWeight.SemiBold,
                    color = palette.text)
                if (hint.isNotBlank()) {
                    Spacer(Modifier.height(2.dp))
                    Text(hint, fontSize = HiCaptionSp, color = palette.sub, maxLines = 2)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Segmented(options, current, Modifier.padding(start = 48.dp), onChange)
    }
}
