#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R426 · 上传诊断日志「图片 + 旁边文字注释」编辑态守门。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。

借鉴层见 AnatomyForge 的 DiagnosticScreen（网页进不去时按单文件读），
守住本轮口径：
  · 一排一张图：左 64dp 缩略图带序号，右输入框写这张图的注释，× 去掉；
  · 选图回调里立刻本地出小图，逐张进度、失败原地红字，绝不静默丢图；
  · 系统 Photo Picker 默认构造（不塞 maxItems，避开层见 0.9.11 闪退），
    旧机型 GetMultipleContents 兜底，零读图权限、零新依赖；
  · 状态 rememberSaveable 存短字段，旋转 / 切主题后图与注释都还在；
  · 上传回执用业务层真值（会话目录 / 附图张数），不拼不猜不编路径；
  · 唯一上传入口仍是那颗按钮，fromUserClick=true，上传链路一字不动。
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'ver': ROOT / 'version.txt',
    'changelog': ROOT / 'CHANGELOG.md',
    'readme': ROOT / 'README.md',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'ui': APP / 'LogUploadUi.kt',
    'images': APP / 'core/LogUploadImages.kt',
    'upload': APP / 'core/LogUpload.kt',
    'gradle': ROOT / 'gradle/libs.versions.toml',
    'manifest': ROOT / 'app/src/main/AndroidManifest.xml',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'r422': ROOT / 'scripts/r422_verify.py',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []
    ui = s['ui']
    im = s['images']
    up = s['upload']

    # ── 1. 一排一图：缩略图真的画出来，不是「图 1」文字标签 ────────
    for tok in ('fun AttachmentThumb', 'Image(bitmap = bmp',
                'BitmapFactory.decodeFile', 'asImageBitmap',
                'contentDescription = "第 "', 'Modifier.size(64.dp)',
                'Modifier.align(Alignment.TopStart)',
                'LogUploadImages.thumbnail', 'thumbDir',
                'if (a.error.isBlank()) "…" else "!"'):
        if tok not in ui and tok not in im:
            e.append('缩略图缺 ' + tok)
    if 'fun thumbnail(' not in im or '256f' not in im or '72, bos' not in im:
        e.append('本地小图口径缺')
    # 小图函数绝不能碰上传：零网络、不改 16MiB / 320KB 口径。
    i_thumb = im.find('suspend fun thumbnail(')
    i_prep = im.find('suspend fun prepare(')
    seg = im[i_thumb:i_prep] if i_thumb >= 0 and i_prep > i_thumb else ''
    for bad in ('putFile', 'SESSION_LIMIT_BYTES', 'TARGET_BYTES', 'Http', 'api.github.com'):
        if bad in seg:
            e.append('小图函数碰了上传链路 ' + bad)

    # ── 2. 图片旁边写备注：输入框、200 字、逐排更新、× 移除 ────────
    for tok in ('attachments.forEachIndexed', 'key(a.id)', 'AttachmentThumb(a, index, p)',
                'OutlinedTextField(', 'value = a.caption', 'placeholder = {',
                '给这张图写一句注释（≤200 字）', 's.take(200)',
                'patchRow(a.id)', 'setRows(attachments.filter { it.id != a.id })',
                'Text("×", fontSize = HiBodySp)', 'File(a.thumb).delete()'):
        if tok not in ui:
            e.append('逐图注释编辑区缺 ' + tok)

    # ── 3. 逐张处理进度 / 失败不静默丢 ───────────────────────────────
    for tok in ('fun addUris(uris: List<Uri>)', 'processing = "正在处理 0/"',
                '"正在放进列表…"', '"已放好 · "',
                '"这张读不出来："', 'error = "这张读不出来"',
                '文字日志照传', '放好了 " + done + " 张'):
        if tok not in ui:
            e.append('逐张反馈缺 ' + tok)

    # ── 4. 状态跨配置重建 ─────────────────────────────────────────────
    for tok in ('var rowsJson by rememberSaveable', 'var consent by rememberSaveable',
                'fun setRows(next: List<Attachment>)',
                'rowsJson = rowsToJson(next)', 'fun rowsToJson(', 'fun jsonToRows(',
                'put("uri", r.uri.toString())', 'Uri.parse(o.optString("uri"))',
                'var attachments by remember { mutableStateOf(jsonToRows(rowsJson)) }'):
        if tok not in ui:
            e.append('状态保存缺 ' + tok)

    # ── 5. 选图：Photo Picker 默认构造 + 兜底 + 零权限零依赖 ─────────
    for tok in ('PickMultipleVisualMedia()', 'PickVisualMediaRequest(',
                'ActivityResultContracts.PickVisualMedia.ImageOnly',
                'GetMultipleContents()', 'fallbackPicker.launch("image/*")',
                'runCatching {', 'LOG_PICK_OPEN'):
        if tok not in ui:
            e.append('选图链路缺 ' + tok)
    if re.search(r'PickMultipleVisualMedia\s*\(\s*\d', ui) or re.search(r'maxItems\s*=', ui):
        e.append('Photo Picker 塞了 maxItems（层见 0.9.11 闪退坑）')
    for bad in ('READ_MEDIA_IMAGES', 'READ_EXTERNAL_STORAGE'):
        if bad in s['manifest']:
            e.append('Manifest 为选图加了读图权限')
    for bad in ('coil', 'glide', 'picasso', 'okhttp', 'exifinterface'):
        if bad in s['gradle'].lower():
            e.append('引了新依赖 ' + bad)

    # ── 6. 回执：业务层真值，不编路径 ────────────────────────────────
    for tok in ('data class UploadReceipt', 'val dir: String = ""',
                'val imageCount: Int = 0', 'dir, imgParts.size',
                'UploadReceipt(st.dir, st.imageCount, st.bytes, sent)',
                '"仓内目录 " + r.dir', '"含 " + r.images + " 张附图',
                '复制目录', '收起回执', 'r.captions.forEachIndexed'):
        if tok not in ui and tok not in up:
            e.append('上传回执缺 ' + tok)
    if 'val sent = snapshot.filter' not in ui:
        e.append('回执注释不是按真传上去的图筛的')
    if 'LogUpload.pathHint' in ui:
        e.append('回执拿模板路径冒充真会话目录')

    # ── 7. 手动性与上传链路守恒 ──────────────────────────────────────
    calls = len(re.findall(r'LogUpload\.uploadSession\s*\(', ui))
    if calls != 1:
        e.append('UI 里 uploadSession 调用点应为 1 个（实际 %d）' % calls)
    if ', consent, true)' not in ui:
        e.append('上传按钮没显式传 fromUserClick=true')
    for tok in ('if (!fromUserClick)', 'LOG_UPLOAD_GATE', '"user_manual"',
                'schema_version", 3', 'SESSION_LIMIT_BYTES = 16 * 1024 * 1024',
                'TARGET_BYTES = 320 * 1024', 'img_%02d_%s.jpg'):
        if tok not in up and tok not in im:
            e.append('上传链路旧锚点被改坏 ' + tok)
    for bad, pat in (('LaunchedEffect', r'LaunchedEffect\s*\('),
                     ('WorkManager', r'WorkManager'),
                     ('BOOT_COMPLETED', r'BOOT_COMPLETED'),
                     ('ConnectivityManager', r'ConnectivityManager')):
        if re.search(pat, ui):
            e.append('上传页出现自动触发写法 ' + bad)
    for tok in ('不设张数上限', '再点一次', '不勾也照传', '不做 OCR',
                'Checkbox', '单次 ≤16 MiB'):
        if tok not in ui:
            e.append('v1.2 口径文案缺 ' + tok)

    # ── 8. 发版对齐 ─────────────────────────────────────────────────
    ver = s['ver'].strip()
    if not re.match(r'^1\.1\.\d+$', ver):
        e.append('版本真值源格式不对')
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐 ' + k)
    if 'r426_verify.py' not in s['ci']:
        e.append('CI 漏挂 r426')
    if '"r426_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r426')

    return e


BAD = [
    ('缩略图组件被摘', lambda d: d.__setitem__('ui', d['ui'].replace('fun AttachmentThumb', 'fun NoThumb')), '缩略图缺'),
    ('Image 被摘', lambda d: d.__setitem__('ui', d['ui'].replace('Image(bitmap = bmp', 'NoImage(bmp')), '缩略图缺'),
    ('小图函数被摘', lambda d: d.__setitem__('images', d['images'].replace('suspend fun thumbnail(', 'suspend fun noThumb(')), '本地小图口径缺'),
    ('小图碰上传', lambda d: d.__setitem__('images', d['images'].replace('val bos = ByteArrayOutputStream()', 'val bos = ByteArrayOutputStream() // api.github.com')), '小图函数碰了上传链路'),
    ('序号被摘', lambda d: d.__setitem__('ui', d['ui'].replace('contentDescription = "第 "', 'contentDescription = "图"')), '缩略图缺'),
    ('注释输入框被摘', lambda d: d.__setitem__('ui', d['ui'].replace('value = a.caption', 'value = ""')), '逐图注释编辑区缺'),
    ('200 字限制被摘', lambda d: d.__setitem__('ui', d['ui'].replace('s.take(200)', 's')), '逐图注释编辑区缺'),
    ('逐排更新被摘', lambda d: d.__setitem__('ui', d['ui'].replace('patchRow(a.id)', 'Unit')), '逐图注释编辑区缺'),
    ('× 移除被摘', lambda d: d.__setitem__('ui', d['ui'].replace('Text("×", fontSize = HiBodySp)', 'Text("移除")')), '逐图注释编辑区缺'),
    ('失败红字被摘', lambda d: d.__setitem__('ui', d['ui'].replace('"这张读不出来："', '"这张跳过"')), '逐张反馈缺'),
    ('读不出静默丢', lambda d: d.__setitem__('ui', d['ui'].replace('error = "这张读不出来"', 'error = ""')), '逐张反馈缺'),
    ('逐张进度被摘', lambda d: d.__setitem__('ui', d['ui'].replace('processing = "正在处理 0/"', 'processing = ""')), '逐张反馈缺'),
    ('状态保存被摘', lambda d: d.__setitem__('ui', d['ui'].replace('var rowsJson by rememberSaveable', 'var rowsJson by remember')), '状态保存缺'),
    ('序列化被摘', lambda d: d.__setitem__('ui', d['ui'].replace('rowsJson = rowsToJson(next)', 'rowsJson = "[]"')), '状态保存缺'),
    ('Photo Picker 被改带上限', lambda d: d.__setitem__('ui', d['ui'].replace('PickMultipleVisualMedia()', 'PickMultipleVisualMedia(999)')), 'maxItems'),
    ('兜底选择器被摘', lambda d: d.__setitem__('ui', d['ui'].replace('GetMultipleContents()', 'GetContent()')), '选图链路缺'),
    ('拉不起不兜底', lambda d: d.__setitem__('ui', d['ui'].replace('runCatching {', 'kotlin.runCatchingNo {')), '选图链路缺'),
    ('读图权限回潮', lambda d: d.__setitem__('manifest', d['manifest'] + '\n    <uses-permission android:name="android.permission.READ_MEDIA_IMAGES" />\n'), '读图权限'),
    ('引新依赖', lambda d: d.__setitem__('gradle', d['gradle'] + '\ncoil = "2.0"\n'), '新依赖'),
    ('业务层不带真目录', lambda d: d.__setitem__('upload', d['upload'].replace('val dir: String = ""', 'val dir: String = "fake"')), '上传回执缺'),
    ('emit 不传真目录', lambda d: d.__setitem__('upload', d['upload'].replace('dir, imgParts.size', '"", 0')), '上传回执缺'),
    ('回执卡被摘', lambda d: d.__setitem__('ui', d['ui'].replace('"仓内目录 " + r.dir', '"上传好了"')), '上传回执缺'),
    ('回执注释没筛真传图', lambda d: d.__setitem__('ui', d['ui'].replace('val sent = snapshot.filter', 'val sent = snapshot.map')), '回执注释'),
    ('自动上传混入', lambda d: d.__setitem__('ui', d['ui'] + '\n// LaunchedEffect(Unit) { LogUpload.uploadSession(c, {}, emptyList(), false, true) }\n'), '自动触发写法'),
    ('fromUserClick 改 false', lambda d: d.__setitem__('ui', d['ui'].replace(', consent, true)', ', consent, false)')), 'fromUserClick'),
    ('v1.2 不限张数被删', lambda d: d.__setitem__('ui', d['ui'].replace('不设张数上限', '最多 9 张')), 'v1.2 口径'),
    ('CI 漏挂', lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r426_verify.py', '')), 'CI 漏挂'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace('"r426_verify.py"', '')), '现行清单'),
    ('版本串没对齐', lambda d: d.__setitem__('status', d['status'].replace(d['ver'].strip(), '9.9.9')), '版本串没对齐'),
]


def selftest():
    base = sources()
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        ok = any(expect in g for g in got)
        print(('  OK   ' if ok else '  FAIL ') + name)
        if not ok:
            failed.append(name)
    print('R426 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R426 FAIL %d 项' % len(e))
        return 1
    print('R426 PASS · 一排一图带缩略图 / 旁边注释 / 逐张反馈 / 回执 / 手动性 / 守恒')
    return 0


if __name__ == '__main__':
    sys.exit(main())
