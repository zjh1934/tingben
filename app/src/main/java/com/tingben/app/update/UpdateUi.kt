package com.tingben.app.update

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tingben.app.BuildConfig
import com.tingben.app.HiCardRadius
import com.tingben.app.ProgressLine
import com.tingben.app.palette
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** 首页用：有新版或正在更新时才出现。 */
@Composable
internal fun UpdateBanner(c: Context) {
    val st by Updater.state.collectAsState()
    if (st is Updater.State.Idle || st is Updater.State.Checking ||
        st is Updater.State.Latest) return
    UpdateCard(c, st, Modifier.padding(bottom = 14.dp))
}

/** 关于页用：当前状态、检查按钮和静默安装开关。 */
@Composable
internal fun UpdateSection(c: Context) {
    val scope = rememberCoroutineScope()
    val st by Updater.state.collectAsState()
    var shizu by remember { mutableStateOf(Installer.shizuku()) }
    LaunchedEffect(Unit) { while (true) { delay(1000); shizu = Installer.shizuku() } }
    Column(Modifier.fillMaxWidth().padding(horizontal = 18.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (st !is Updater.State.Idle && st !is Updater.State.Checking &&
            st !is Updater.State.Latest) UpdateCard(c, st, Modifier)
        Button(
            onClick = { scope.launch { Updater.check(c) } },
            enabled = st !is Updater.State.Checking && st !is Updater.State.Downloading,
            modifier = Modifier.fillMaxWidth().height(48.dp),
            shape = RoundedCornerShape(16.dp)
        ) {
            Text(when (st) {
                is Updater.State.Checking -> "正在检查…"
                is Updater.State.Latest -> "已是最新版本 ${BuildConfig.VERSION_NAME}"
                else -> "检查更新"
            }, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
        }
        Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("静默安装", fontSize = 14.sp, color = palette.text)
                Text(when (shizu) {
                    Installer.Shizu.READY -> "Shizuku 已授权"
                    Installer.Shizu.NEEDS_PERMISSION -> "Shizuku 在运行，还没授权"
                    Installer.Shizu.NONE -> "未检测到 Shizuku，安装时系统会确认一次"
                }, fontSize = 12.sp, color = palette.sub)
            }
            if (shizu == Installer.Shizu.NEEDS_PERMISSION) {
                TextButton(onClick = { Installer.requestShizuku() }) { Text("授权") }
            }
        }
    }
}

@Composable
private fun UpdateCard(c: Context, st: Updater.State, mod: Modifier) {
    val scope = rememberCoroutineScope()
    val shape = RoundedCornerShape(HiCardRadius)
    val release = when (st) {
        is Updater.State.Available -> st.release
        is Updater.State.Downloading -> st.release
        is Updater.State.Installing -> st.release
        is Updater.State.Failed -> st.release
        else -> null
    }
    Column(mod.fillMaxWidth().clip(shape).background(palette.primarySoft)
        .border(1.dp, palette.primary.copy(alpha = 0.25f), shape)
        .padding(horizontal = 16.dp, vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (release != null) "新版本 ${release.version}" else "更新",
                    fontSize = 15.sp, fontWeight = FontWeight.Bold, color = palette.text)
                val line = when (st) {
                    is Updater.State.Downloading -> "正在下载 ${st.percent}%"
                    is Updater.State.Installing -> "正在安装，弹出确认时点「安装」"
                    is Updater.State.Failed -> st.why
                    else -> release?.notes.orEmpty()
                }
                if (line.isNotBlank()) Text(line, fontSize = 12.sp, color = palette.sub,
                    maxLines = 2)
            }
            if (release != null && (st is Updater.State.Available || st is Updater.State.Failed)) {
                Button(onClick = { scope.launch { Updater.downloadAndInstall(c, release) } },
                    shape = RoundedCornerShape(14.dp)) { Text("更新") }
            }
        }
        if (st is Updater.State.Downloading) {
            Spacer(Modifier.height(8.dp))
            ProgressLine(st.percent / 100f, palette.primary, palette.card)
        }
    }
}
