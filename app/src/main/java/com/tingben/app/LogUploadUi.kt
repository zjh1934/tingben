package com.tingben.app

import android.content.Context
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.asImageBitmap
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

/**
 * R419 · 「关于听本 → 上传诊断日志」卡片。
 *
 * R423 · 按 diagnostic-vault 远端权威 v1.2：手动上传可带图片 + 逐图注释，
 * 不设固定张数，按单次 16 MiB 装；装不下 / 读不出的图原样留在列表里，
 * 机主再点一次接着传。选图、写注释、勾选都只是上传前的本地编辑态，
 * 不发任何网络请求；唯一发起点仍是下面那颗按钮的 onClick。
 *
 * R426 · 借鉴层见 AnatomyForge 的 DiagnosticScreen：一排一张图，
 * 左边缩略图带序号，右边输入框写「这张图想说什么」，右下角 × 去掉；
 * 选完图同帧长出占位灰块，逐张在回调里本地压成小图，失败那排原地留红字，
 * 绝不静默丢图。选图改系统 Photo Picker 默认构造（不塞 maxItems，避开
 * 层见 0.9.11 修过的 IllegalArgumentException 闪退），拉不起来兜底文件选择器。
 * 状态用 rememberSaveable 存短字段，旋转 / 切主题后图和注释都还在。
 * 上传成功后给一张回执：真实会话目录、附图张数、逐图注释回显、复制目录。
 *
 * 第一次点上传要填「仓库地址 + 令牌」，填一次就记住；后面不再填；
 * 令牌过期给一条可点的中文提示，重新输入后继续。
 */
@Composable
internal fun LogUploadCard(c: Context) {
    val p = palette
    val scope = rememberCoroutineScope()
    val clip = LocalClipboardManager.current

    var state by remember { mutableStateOf<LogUpload.State>(LogUpload.State.Idle) }
    var showConfig by remember { mutableStateOf(false) }
    var configReason by remember { mutableStateOf("") }
    // R436 · 用户口径：这软件就自己用，仓库地址预填好、可删可改；
    // 令牌仍手动填一次（本机加密记住），明文令牌绝不写进代码或 APK。
    var repoInput by remember { mutableStateOf(LogUpload.REPO_HINT) }
    var tokenInput by remember { mutableStateOf("") }
    var inlineErr by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    // 上传前编辑态：每排一张图 + 它自己的一句注释 + 本地小图状态。
    // rowsJson 走 rememberSaveable，跨配置重建图与注释都不丢。
    var rowsJson by rememberSaveable { mutableStateOf("[]") }
    var attachments by remember { mutableStateOf(jsonToRows(rowsJson)) }
    var consent by rememberSaveable { mutableStateOf(false) }
    var attachErr by rememberSaveable { mutableStateOf("") }
    var processing by rememberSaveable { mutableStateOf("") }
    var receipt by remember { mutableStateOf<UploadReceipt?>(null) }

    val thumbDir = remember { File(c.cacheDir, "logupload_thumbs").apply { mkdirs() } }

    fun setRows(next: List<Attachment>) {
        attachments = next
        rowsJson = rowsToJson(next)
    }
    fun patchRow(id: String, change: (Attachment) -> Attachment) {
        setRows(attachments.map { if (it.id == id) change(it) else it })
    }

    /** 选图回调里立刻做本地小图；零网络、不进上传会话、不排队重放。 */
    fun addUris(uris: List<Uri>) {
        if (uris.isEmpty()) {
            attachErr = "相册已取消，列表里的图都还在"
            return
        }
        val fresh = uris.map { Attachment(newId(), it, "") }
        setRows(attachments + fresh)
        attachErr = ""
        processing = "正在处理 0/" + fresh.size + " 张…"
        scope.launch {
            fresh.forEachIndexed { index, row ->
                val out = withContext(Dispatchers.IO) {
                    val arr = LogUploadImages.thumbnail(c, row.uri)
                    if (arr == null) null else {
                        val f = File(thumbDir, row.id + ".jpg")
                        try {
                            f.writeBytes(arr)
                            f.absolutePath to arr.size
                        } catch (_: Throwable) { null }
                    }
                }
                if (out == null) {
                    patchRow(row.id) {
                        it.copy(thumb = "", bytes = 0, error = "这张读不出来")
                    }
                } else {
                    patchRow(row.id) {
                        it.copy(thumb = out.first, bytes = out.second, error = "")
                    }
                }
                processing = "正在处理 " + (index + 1) + "/" + fresh.size + " 张…"
            }
            processing = ""
            val done = attachments.count { it.thumb.isNotEmpty() }
            attachErr = "放好了 " + done + " 张，每张右边都能写一句话"
        }
    }

    // 系统 Photo Picker 默认构造：maxItems 由系统上限决定，自己塞超大数会崩。
    val picker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickMultipleVisualMedia()) { uris -> addUris(uris) }
    // 旧机型 / 选择器拉不起来时的兜底，不申请任何读图权限。
    val fallbackPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.GetMultipleContents()) { uris -> addUris(uris) }

    fun openConfig(reason: String) {
        repoInput = if (LogUploadPrefs.owner(c).isNotBlank())
            LogUploadPrefs.repoLabel(c) else LogUpload.REPO_HINT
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
    // 选图回调、注释输入、网络恢复、失败重放一律不碰它。
    fun doUpload() {
        if (!LogUploadPrefs.configured(c)) {
            openConfig("第一次使用，请填一次仓库地址和令牌；以后点上传不用再填")
            return
        }
        if (LogUploadPrefs.authBad(c)) {
            openConfig("令牌已失效，请重新填入新令牌；仓库地址沿用")
            return
        }
        attachErr = ""
        receipt = null
        val snapshot = attachments.toList()
        scope.launch {
            LogUpload.uploadSession(c, { st ->
                state = st
                if (st is LogUpload.State.Done) {
                    // 装不下的图原样留在列表里（带缩略图与注释），再点一次接着传。
                    val keptRows = st.kept.map { (u, cap) ->
                        attachments.firstOrNull { it.uri == u }?.copy(caption = cap)
                            ?: Attachment(newId(), u, cap)
                    }
                    setRows(keptRows)
                    attachErr = st.hint
                    if (keptRows.isEmpty()) consent = false
                    val sent = snapshot.filter { a -> st.kept.none { it.first == a.uri } }
                        .map { it.caption }
                    receipt = UploadReceipt(st.dir, st.imageCount, st.bytes, sent)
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
                + "不含书名、章节、朗读正文、Token、设备标识。可以带图片并给每张图写一句注释；"
                + "单次会话 ≤16 MiB，装不下的图留在列表里，再点一次接着传。",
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
                    if (s.hint.isNotEmpty()) {
                        Text(s.hint, fontSize = HiCaptionSp, color = p.warn)
                    }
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

            // 回执：仓内目录是真值（业务层算好），逐图注释只回显这次真传上去的。
            val r = receipt
            if (r != null) {
                Spacer(Modifier.height(8.dp))
                Surface(Modifier.fillMaxWidth(), color = p.card,
                    shape = RoundedCornerShape(HiCardRadius),
                    tonalElevation = 2.dp) {
                    Column(Modifier.padding(10.dp)) {
                        Text("上传完成", fontSize = HiBodySp,
                            fontWeight = FontWeight.Bold, color = p.text)
                        Spacer(Modifier.height(4.dp))
                        Text("仓内目录 " + r.dir, fontSize = HiMicroSp, color = p.sub)
                        Text("含 " + r.images + " 张附图 · " + r.bytes / 1024 + " KB",
                            fontSize = HiMicroSp, color = p.sub)
                        r.captions.forEachIndexed { i, cap ->
                            if (cap.isNotBlank()) {
                                Text("第 " + (i + 1) + " 张：" + cap.take(200),
                                    fontSize = HiMicroSp, color = p.sub)
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            TextButton(onClick = {
                                clip.setText(AnnotatedString(r.dir))
                            }) { Text("复制目录", fontSize = HiMicroSp) }
                            TextButton(onClick = { receipt = null }) {
                                Text("收起回执", fontSize = HiMicroSp)
                            }
                        }
                    }
                }
            }

            // 反馈卡紧贴附图列表上方，选完图第一眼就能看见。
            if (processing.isNotEmpty() || attachErr.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                Surface(Modifier.fillMaxWidth(), color = p.card,
                    shape = RoundedCornerShape(HiCardRadius),
                    tonalElevation = 1.dp) {
                    Column(Modifier.padding(8.dp)) {
                        if (processing.isNotEmpty()) {
                            Text(processing, fontSize = HiCaptionSp, color = p.text)
                        }
                        if (attachErr.isNotEmpty()) {
                            Text(attachErr, fontSize = HiCaptionSp, color = p.sub)
                        }
                    }
                }
            }

            // ── 图片 + 文字注释编辑区（纯本地，零网络） ─────────────────
            Spacer(Modifier.height(10.dp))
            Text("附图（图片 + 文字注释）", fontSize = HiBodySp,
                fontWeight = FontWeight.Bold, color = p.text)
            val readyCount = attachments.count { it.thumb.isNotEmpty() }
            val totalKb = attachments.sumOf { it.bytes } / 1024
            Text("已加 " + attachments.size + " 张 · 放好 " + readyCount + " 张 · 合计 "
                + totalKb + " KB · 不设张数上限 · 单次 ≤16 MiB"
                + if (attachments.size > readyCount) " · 还有 "
                    + (attachments.size - readyCount) + " 张在处理" else "",
                fontSize = HiMicroSp, color = p.sub)
            Text("从相册选，选哪张才读哪张；手机端重编码丢掉 EXIF/GPS，图片内文字不做 OCR。"
                + "不选图照样能传文字日志；装不下的图留在列表里，再点一次接着传。",
                fontSize = HiMicroSp, color = p.sub)

            attachments.forEachIndexed { index, a ->
                key(a.id) {
                    Surface(Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        color = p.card, shape = RoundedCornerShape(HiCardRadius),
                        tonalElevation = 1.dp) {
                        Row(Modifier.padding(8.dp),
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                            verticalAlignment = Alignment.Top) {
                            AttachmentThumb(a, index, p)
                            Column(Modifier.weight(1f)) {
                                OutlinedTextField(
                                    value = a.caption,
                                    onValueChange = { s ->
                                        patchRow(a.id) { it.copy(caption = s.take(200)) }
                                    },
                                    placeholder = {
                                        Text("给这张图写一句注释（≤200 字）",
                                            fontSize = HiMicroSp)
                                    },
                                    minLines = 2, maxLines = 3,
                                    modifier = Modifier.fillMaxWidth())
                                if (a.error.isNotBlank()) {
                                    Text("这张读不出来：" + a.error + "，可去掉换一张，文字日志照传",
                                        fontSize = HiMicroSp, color = p.warn)
                                } else if (a.thumb.isNotEmpty()) {
                                    Text("已放好 · " + a.bytes / 1024 + " KB",
                                        fontSize = HiMicroSp, color = p.sub)
                                } else {
                                    Text("正在放进列表…", fontSize = HiMicroSp, color = p.sub)
                                }
                            }
                            TextButton(onClick = {
                                if (a.thumb.isNotEmpty()) {
                                    try { File(a.thumb).delete() } catch (_: Throwable) { }
                                }
                                setRows(attachments.filter { it.id != a.id })
                                if (attachments.isEmpty()) consent = false
                                attachErr = "去掉了第 " + (index + 1) + " 张"
                            }) { Text("×", fontSize = HiBodySp) }
                        }
                    }
                }
            }

            if (attachments.isNotEmpty()) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = consent, onCheckedChange = { consent = it })
                    Text("可选：已确认截图内不含密钥 / 手机号 / 内网路径。不勾也照传，字段如实记录。",
                        fontSize = HiMicroSp, color = p.sub)
                }
            }

            OutlinedButton(
                onClick = {
                    // 系统选择器万一拉不起来，兜底文件选择器，不让整页崩掉。
                    val opened = runCatching {
                        picker.launch(PickVisualMediaRequest(
                            ActivityResultContracts.PickVisualMedia.ImageOnly))
                    }.isSuccess
                    if (!opened) {
                        val fallback = runCatching { fallbackPicker.launch("image/*") }.isSuccess
                        attachErr = if (fallback) "系统相册没打开，已用文件选择器兜底"
                        else "这台手机没打开相册，可点「复制诊断包」自己传"
                    } else {
                        attachErr = "正在打开相册…"
                    }
                    EventLog.ui("LOG_PICK_OPEN", "opened=$opened")
                },
                modifier = Modifier.fillMaxWidth()) {
                Text("＋ 添加图片", fontSize = HiCaptionSp)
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

/** 一排一张图：左 64dp 缩略图带序号，读不出来显示 !，绝不空白丢图。 */
@Composable
private fun AttachmentThumb(a: Attachment, index: Int, p: Pal) {
    val bmp = remember(a.thumb) {
        if (a.thumb.isBlank()) null else runCatching {
            BitmapFactory.decodeFile(a.thumb)?.asImageBitmap()
        }.getOrNull()
    }
    Box(Modifier.size(64.dp)) {
        Surface(color = p.card, shape = RoundedCornerShape(8.dp),
            modifier = Modifier.size(64.dp)) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                if (bmp != null) {
                    Image(bitmap = bmp,
                        contentDescription = "第 " + (index + 1) + " 张附图",
                        modifier = Modifier.size(64.dp).clip(RoundedCornerShape(8.dp)))
                } else {
                    Text(if (a.error.isBlank()) "…" else "!",
                        fontSize = HiBodySp,
                        color = if (a.error.isBlank()) p.sub else p.warn)
                }
            }
        }
        Text("" + (index + 1), fontSize = HiMicroSp, color = p.text,
            modifier = Modifier.align(Alignment.TopStart).padding(3.dp))
    }
}

private data class UploadReceipt(
    val dir: String,
    val images: Int,
    val bytes: Int,
    val captions: List<String>,
)

private data class Attachment(
    val id: String,
    val uri: Uri,
    val caption: String,
    val thumb: String = "",
    val bytes: Int = 0,
    val error: String = "",
)

private fun newId(): String = UUID.randomUUID().toString().replace("-", "").take(10)

/** 只存可保存的短字段：Uri 串、注释、本机小图路径、字节、错误短码；不存正文。 */
private fun rowsToJson(rows: List<Attachment>): String = JSONArray().apply {
    rows.forEach { r ->
        put(JSONObject().apply {
            put("id", r.id); put("uri", r.uri.toString()); put("caption", r.caption)
            put("thumb", r.thumb); put("bytes", r.bytes); put("error", r.error)
        })
    }
}.toString()

private fun jsonToRows(text: String): List<Attachment> = runCatching {
    val a = JSONArray(if (text.isBlank()) "[]" else text)
    (0 until a.length()).map { i ->
        val o = a.getJSONObject(i)
        Attachment(o.optString("id"), Uri.parse(o.optString("uri")),
            o.optString("caption"), o.optString("thumb"),
            o.optInt("bytes", 0), o.optString("error"))
    }
}.getOrDefault(emptyList())
