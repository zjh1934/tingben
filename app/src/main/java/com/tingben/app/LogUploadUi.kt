package com.tingben.app

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import com.tingben.app.core.LogUpload
import com.tingben.app.core.LogUploadImages
import com.tingben.app.core.LogUploadPrefs
import com.tingben.app.diag.EventLog
import com.tingben.app.relay.LogUploadClient
import kotlinx.coroutines.launch

/**
 * R419 · 「关于听本 → 上传诊断日志」卡片。
 *
 * R422 · 用户补的口径：日志不是自动上传，是手动上传；还要能带
 * 「图片 + 文字注释」。选图与写注释只是上传前的本地编辑态，
 * 不进 LogUpload.State、不触发任何网络；唯一发起点仍是下面那颗按钮的 onClick。
 *
 * 用户口径：第一次点上传要填「仓库地址 + 令牌」，填一次就记住；
 * 后面点上传不再填；令牌过期给一条可点的中文提示，重新输入后继续。
 *
 * 状态机在 core/LogUpload.kt，UI 只消费枚举、不碰状态码、不拼服务端原文。
 * 令牌用掩码框、不进 rememberSaveable、不进任何日志；保存前先 probe + 验仓，
 * 全绿才落盘，失败不清用户已输内容。
 */
@Composable
internal fun LogUploadCard(c: Context) {
    val p = palette
    val scope = rememberCoroutineScope()
    val clip = LocalClipboardManager.current

    var state by remember { mutableStateOf<LogUpload.State>(LogUpload.State.Idle) }
    var showConfig by remember { mutableStateOf(false) }
    var configReason by remember { mutableStateOf("") }
    var repoInput by remember { mutableStateOf("") }
    var tokenInput by remember { mutableStateOf("") }
    var inlineErr by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    // R422 · 上传前编辑态：选进来的图 + 每张图一句注释 + 一次性确认。
    // 用 mutableStateListOf 改下标，避免 TextField 每敲一字重建整表丢焦点。
    val attachments = remember { mutableStateListOf<Attachment>() }
    var consent by remember { mutableStateOf(false) }
    var attachErr by remember { mutableStateOf("") }

    val picker = rememberLauncherForActivityResult(
        ActivityResultContracts.GetMultipleContents()) { uris ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        val room = LogUploadImages.MAX_IMAGES - attachments.size
        if (room <= 0) {
            attachErr = "一次最多带 " + LogUploadImages.MAX_IMAGES + " 张图"
            return@rememberLauncherForActivityResult
        }
        attachments.addAll(uris.take(room).map { Attachment(it, "") })
        attachErr = if (uris.size > room)
            "一次最多带 " + LogUploadImages.MAX_IMAGES + " 张图，多余的没加进来" else ""
    }

    fun openConfig(reason: String) {
        repoInput = if (LogUploadPrefs.owner(c).isNotBlank())
            LogUploadPrefs.repoLabel(c) else ""
        tokenInput = ""
        inlineErr = ""
        configReason = reason
        showConfig = true
    }

    fun doSave() {
        val parsed = LogUploadPrefs.parseRepo(repoInput)
        if (parsed == null) {
            inlineErr = "仓库地址格式不对：填 owner/repo，或整条 GitHub 链接"
            return
        }
        val tok = tokenInput.trim()
        if (tok.isNotEmpty() && !LogUpload.tokenLooksOk(tok)) {
            inlineErr = "令牌要以 ghp_ 或 github_pat_ 开头，注意别带空格"
            return
        }
        if (tok.isEmpty() && !LogUploadPrefs.hasToken(c)) {
            inlineErr = "请先填令牌"
            return
        }
        busy = true; inlineErr = ""
        scope.launch {
            val effective = tok.ifEmpty { LogUploadPrefs.token(c) }
            val res = LogUpload.validate(parsed.first, parsed.second, effective)
            if (res is LogUploadClient.Res.Ok) {
                val ok = LogUploadPrefs.save(c, parsed.first, parsed.second, tok)
                if (ok) {
                    LogUploadPrefs.clearAuthBad(c)
                    showConfig = false
                    state = LogUpload.State.Idle
                    EventLog.ui("LOG_UPLOAD_CONFIG", "saved=1")
                } else {
                    inlineErr = "本机加密不可用，令牌没能保存"
                }
            } else {
                inlineErr = LogUploadClient.classify(res)?.hint ?: "验证没通过，请检查仓库与令牌"
            }
            busy = false
        }
    }

    // 唯一上传入口：只在用户点「上传诊断日志」时进到这里。
    // 选图回调、注释输入、LaunchedEffect、网络恢复、失败重放一律不碰它。
    fun doUpload() {
        if (!LogUploadPrefs.configured(c)) {
            openConfig("第一次使用，请填一次仓库地址和令牌；以后点上传不用再填")
            return
        }
        if (LogUploadPrefs.authBad(c)) {
            openConfig("令牌已失效，请重新填入新令牌；仓库地址沿用")
            return
        }
        if (attachments.isNotEmpty() && !consent) {
            attachErr = "带图上传前请先勾选确认"
            return
        }
        attachErr = ""
        scope.launch {
            LogUpload.uploadSession(c, { st ->
                state = st
                if (st is LogUpload.State.Done) {
                    attachments.clear()
                    consent = false
                }
            }, attachments.map { it.uri to it.caption }, consent, true)
        }
    }

    Surface(Modifier.fillMaxWidth(), color = p.card,
        shape = RoundedCornerShape(HiCardRadius)) {
        Column(Modifier.padding(HiCardPad)) {
            Text("上传诊断日志", fontSize = HiSectionSp,
                fontWeight = FontWeight.Bold, color = p.text)
            Spacer(Modifier.height(6.dp))
            Text("只在你点这一下才上传。24 小时内的脱敏日志传到自己的私有仓库；"
                + "不含书名、章节、朗读正文、Token、设备标识。可以带图片并给每张图写一句注释。",
                fontSize = HiCaptionSp, color = p.sub)
            Spacer(Modifier.height(6.dp))
            Text(LogUploadPrefs.statusText(c), fontSize = HiCaptionSp,
                color = if (LogUploadPrefs.authBad(c)) p.warn else p.primary)

            when (val s = state) {
                is LogUpload.State.Uploading -> {
                    Spacer(Modifier.height(8.dp))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(8.dp))
                        Text("正在检查并上传…", fontSize = HiCaptionSp, color = p.sub)
                    }
                }
                is LogUpload.State.Validating -> {
                    Spacer(Modifier.height(8.dp))
                    Text("正在验证仓库与令牌…", fontSize = HiCaptionSp, color = p.sub)
                }
                is LogUpload.State.Done -> {
                    Spacer(Modifier.height(8.dp))
                    Text("已上传 " + s.name + "（" + s.bytes / 1024 + " KB）",
                        fontSize = HiCaptionSp, color = p.good)
                }
                is LogUpload.State.NeedReauth -> {
                    Spacer(Modifier.height(8.dp))
                    TextButton(onClick = {
                        openConfig("令牌已失效，请重新填入新令牌；仓库地址沿用")
                    }) { Text("令牌已失效，点此重新输入", fontSize = HiCaptionSp, color = p.warn) }
                }
                is LogUpload.State.Failed -> {
                    Spacer(Modifier.height(8.dp))
                    Text(s.err.hint, fontSize = HiCaptionSp, color = p.warn)
                }
                is LogUpload.State.Idle -> Unit
            }

            // ── R422 · 图片 + 文字注释编辑区（纯本地，零网络） ──────────
            Spacer(Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { picker.launch("image/*") }) {
                    Text("添加图片", fontSize = HiCaptionSp)
                }
                Spacer(Modifier.width(8.dp))
                Text("已选 " + attachments.size + " / " + LogUploadImages.MAX_IMAGES + " 张",
                    fontSize = HiMicroSp, color = p.sub)
            }
            for (i in attachments.indices) {
                val a = attachments[i]
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("图 " + (i + 1), fontSize = HiMicroSp, color = p.sub,
                        modifier = Modifier.width(34.dp))
                    OutlinedTextField(
                        value = a.caption,
                        onValueChange = { s -> attachments[i] = a.copy(caption = s) },
                        placeholder = { Text("给这张图写一句注释（≤120 字）", fontSize = HiMicroSp) },
                        singleLine = false, maxLines = 2,
                        modifier = Modifier.weight(1f))
                    TextButton(onClick = { attachments.remove(a); if (attachments.isEmpty()) consent = false }) {
                        Text("移除", fontSize = HiMicroSp)
                    }
                }
            }
            if (attachments.isNotEmpty()) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = consent, onCheckedChange = { consent = it })
                    Text("已确认截图内不含密钥 / 手机号 / 内网路径（图片内文字不做识别）",
                        fontSize = HiMicroSp, color = p.sub)
                }
            }
            if (attachErr.isNotEmpty()) {
                Text(attachErr, fontSize = HiCaptionSp, color = p.warn)
            }

            Spacer(Modifier.height(10.dp))
            Button(onClick = { if (!busy) doUpload() },
                enabled = !busy && state !is LogUpload.State.Uploading,
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                Text("上传诊断日志")
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                TextButton(onClick = { openConfig("更换仓库或令牌（令牌留空则不修改）") }) {
                    Text("更换", fontSize = 12.sp)
                }
                TextButton(onClick = {
                    LogUploadPrefs.clear(c)
                    state = LogUpload.State.Idle
                    EventLog.ui("LOG_UPLOAD_CONFIG", "cleared=1")
                }) { Text("清除配置", fontSize = 12.sp) }
                TextButton(onClick = {
                    clip.setText(AnnotatedString(EventLog.exportBundle(c)))
                }) { Text("复制诊断包", fontSize = 12.sp) }
            }
        }
    }

    if (showConfig) {
        Dialog(onDismissRequest = { if (!busy) showConfig = false }) {
            Surface(color = p.card, shape = RoundedCornerShape(HiCardRadius)) {
                Column(Modifier.padding(HiCardPad)) {
                    Text("日志仓库配置", fontSize = HiSectionSp,
                        fontWeight = FontWeight.Bold, color = p.text)
                    Spacer(Modifier.height(6.dp))
                    Text(configReason, fontSize = HiCaptionSp, color = p.sub)
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = repoInput,
                        onValueChange = { repoInput = it },
                        label = { Text("仓库地址", fontSize = HiCaptionSp) },
                        placeholder = { Text(LogUpload.REPO_HINT, fontSize = HiCaptionSp) },
                        singleLine = true, modifier = Modifier.fillMaxWidth())
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = tokenInput,
                        onValueChange = { tokenInput = it },
                        label = { Text("访问令牌", fontSize = HiCaptionSp) },
                        placeholder = { Text(
                            if (LogUploadPrefs.hasToken(c)) "已保存，留空则不修改" else "ghp_ / github_pat_ 开头",
                            fontSize = HiCaptionSp) },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        modifier = Modifier.fillMaxWidth())
                    if (inlineErr.isNotEmpty()) {
                        Spacer(Modifier.height(8.dp))
                        Text(inlineErr, fontSize = HiCaptionSp, color = p.warn)
                    }
                    Spacer(Modifier.height(12.dp))
                    Text("令牌用本机加密保存，只发往 api.github.com；"
                        + "建议用 fine-grained PAT，只勾这个仓、只给 Contents 读写。",
                        fontSize = HiMicroSp, color = p.sub)
                    Spacer(Modifier.height(10.dp))
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(onClick = { if (!busy) showConfig = false }, enabled = !busy) {
                            Text("取消")
                        }
                        Spacer(Modifier.width(8.dp))
                        Button(onClick = { if (!busy) doSave() }, enabled = !busy) {
                            Text(if (busy) "验证中…" else "保存并验证")
                        }
                    }
                }
            }
        }
    }
}

private data class Attachment(val uri: Uri, val caption: String)
