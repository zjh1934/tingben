package com.tingben.app

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import com.tingben.app.core.DescPreset
import com.tingben.app.diag.EventLog
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.DescPresetStore

/** 描述预设：一排标签，点一下就用；长按编辑或删除；＋ 把当前描述存下来。 */
@OptIn(ExperimentalFoundationApi::class)
@Composable
internal fun DescPresetRow(
    slot: String,
    onPick: (String) -> Unit,
    current: String = ""
) {
    val ctx = LocalContext.current
    var items by remember { mutableStateOf(DescPresetStore.list(ctx, slot)) }
    var editing by remember { mutableStateOf<DescPreset?>(null) }
    var menuFor by remember { mutableStateOf<String?>(null) }
    fun reload() { items = DescPresetStore.list(ctx, slot) }
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        items.forEach { p ->
            val on = current.isNotBlank() && p.long == current
            Box {
                PresetChip(p.short, on, Modifier.combinedClickable(
                    onClick = { onPick(p.long) },
                    onLongClick = { menuFor = p.id }))
                DropdownMenu(expanded = menuFor == p.id, onDismissRequest = { menuFor = null }) {
                    DropdownMenuItem(text = { Text("编辑", fontSize = 14.sp) },
                        onClick = { menuFor = null; editing = p })
                    DropdownMenuItem(text = { Text("删除", fontSize = 14.sp, color = palette.warn) },
                        onClick = {
                            menuFor = null
                            DescPresetStore.delete(ctx, slot, p.id)
                            EventLog.ui("PRESET_DELETE", "slot=$slot")
                            reload()
                        })
                }
            }
        }
        PresetChip("＋ 存为预设", false, Modifier.clickable {
            editing = DescPreset("", "", current)
        })
    }
    if (items.isNotEmpty()) {
        Spacer(Modifier.height(2.dp))
        Text("长按标签可改、可删", fontSize = 11.sp, color = palette.sub)
    }
    editing?.let { p ->
        var short by remember(p) { mutableStateOf(p.short) }
        var long by remember(p) { mutableStateOf(p.long) }
        AlertDialog(
            onDismissRequest = { editing = null },
            title = { Text(if (p.id.isEmpty()) "存为预设" else "编辑预设") },
            text = {
                Column {
                    OutlinedTextField(value = short, onValueChange = { short = it },
                        singleLine = true, modifier = Modifier.fillMaxWidth(),
                        label = { Text("名称") })
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(value = long, onValueChange = { long = it },
                        modifier = Modifier.fillMaxWidth(), minLines = 4, maxLines = 8,
                        label = { Text("描述") })
                }
            },
            confirmButton = {
                TextButton(enabled = short.isNotBlank() && long.isNotBlank(), onClick = {
                    val ok = if (p.id.isEmpty()) DescPresetStore.save(ctx, slot, short, long)
                             else DescPresetStore.update(ctx, slot, p.id, short, long)
                    if (ok) {
                        EventLog.ui("PRESET_SAVE", "slot=$slot new=${p.id.isEmpty()}")
                        reload()
                        // 正在用的那条改了内容，跟着换上新的
                        if (p.id.isNotEmpty() && p.long == current) onPick(long.trim())
                        editing = null
                    }
                }) { Text("保存") }
            },
            dismissButton = { TextButton(onClick = { editing = null }) { Text("取消") } }
        )
    }
}

@Composable
private fun PresetChip(label: String, on: Boolean, gesture: Modifier) {
    Box(Modifier.height(34.dp).clip(RoundedCornerShape(50))
        .background(if (on) palette.primary else palette.primarySoft)
        .then(gesture)
        .padding(horizontal = 14.dp),
        contentAlignment = Alignment.Center) {
        Text(label, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
            color = if (on) palette.onPrimary else palette.primary)
    }
}

/**
 * R350 · 第二种模式的音色表是模型自带英文名，中文短名按 Qwen3-TTS CustomVoice
 * 官方音色表的描述译，保留每个音色最能区分的特征（京味 / 成都 / 动感 / 美式 /
 * 日系 / 韩语），不再自己按「男声 / 女声 / 少年音」编一套。
 * 送进引擎的仍是模型原名，只在这里显示中文；没收录的名字原样显示，不猜、不硬翻。
 */
internal fun speakerCn(name: String): String = when (name.trim().lowercase()) {
    "vivian" -> "明亮女声"      // 明亮、略带锋芒的年轻女声
    "serena" -> "温暖女声"      // 温暖、柔和的年轻女声
    "uncle_fu" -> "醇厚男声"    // 低沉醇厚的成熟男声
    "dylan" -> "京味男声"       // 清亮自然的京味年轻男声（北京方言）
    "eric" -> "成都男声"        // 略带沙哑的活泼成都男声（四川方言）
    "ryan" -> "动感男声"        // 节奏感强的动感男声
    "aiden" -> "美式男声"       // 阳光清澈的美式男中音
    "ono_anna" -> "日系女声"    // 轻快俏皮的日系女声
    "sohee" -> "韩语女声"       // 温暖富有情感的韩语女声
    else -> name
}

/** R350 · 选中项给官方音色描述原文，中文短名的依据一眼可查、也能对上模型文档。 */
internal fun speakerOfficial(name: String): String = when (name.trim().lowercase()) {
    "vivian" -> "Vivian · 明亮、略带锋芒的年轻女声"
    "serena" -> "Serena · 温暖、柔和的年轻女声"
    "uncle_fu" -> "Uncle_Fu · 低沉醇厚的成熟男声"
    "dylan" -> "Dylan · 清亮自然的京味年轻男声"
    "eric" -> "Eric · 略带沙哑的活泼成都男声"
    "ryan" -> "Ryan · 节奏感强的动感男声"
    "aiden" -> "Aiden · 阳光清澈的美式男中音"
    "ono_anna" -> "Ono_Anna · 轻快俏皮的日系女声"
    "sohee" -> "Sohee · 温暖富有情感的韩语女声"
    else -> name
}
