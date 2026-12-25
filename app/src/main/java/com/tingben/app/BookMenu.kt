package com.tingben.app

import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.core.Producer
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** 目录页右上角「更多」：对整本书的操作都在这里。 */
@Composable
internal fun BookMenu(c: Context, bookId: String?, onResplit: () -> Unit, onSettings: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    var hasCached by remember { mutableStateOf(false) }
    var confirmReset by remember { mutableStateOf(false) }
    val running = Producer.state.collectAsState().value.running
    LaunchedEffect(open, bookId) {
        if (open && bookId != null) {
            hasCached = withContext(Dispatchers.IO) { Producer.hasProgress(c, bookId, null) }
        }
    }
    Box {
        IconButton(onClick = { open = true }) {
            UiGlyph(UiIcon.MORE, palette.primary,
                Modifier.size(22.dp).semantics { contentDescription = "更多" })
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            @Composable
            fun item(label: String, icon: UiIcon, action: () -> Unit) {
                DropdownMenuItem(
                    leadingIcon = { UiIconGlyph(icon, palette.primary, 18.dp) },
                    text = { Text(label, fontSize = 14.sp) },
                    onClick = { open = false; action() })
            }
            item("声音与制作设置", UiIcon.SETTINGS, onSettings)
            item("重新分章", UiIcon.TEXT, onResplit)
            if (hasCached && !running) item("清掉已做的，重新做", UiIcon.BROOM) {
                confirmReset = true
            }
        }
    }
    if (confirmReset && bookId != null) {
        AlertDialog(
            onDismissRequest = { confirmReset = false },
            title = { Text("清掉已做的分段，从头做？") },
            text = { Text("只清制作进度，已经合成好的整章音频不动。") },
            confirmButton = {
                TextButton(onClick = {
                    confirmReset = false
                    Producer.clearProgress(c, bookId, null)
                    Toast.makeText(c, "已清掉，下次从头做", Toast.LENGTH_SHORT).show()
                }) { Text("清掉", color = palette.warn) }
            },
            dismissButton = { TextButton(onClick = { confirmReset = false }) { Text("取消") } }
        )
    }
}
