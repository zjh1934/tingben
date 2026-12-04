#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R422/R423 · 手动上传日志「图片 + 文字注释」守门。

R423 口径按 diagnostic-vault 远端权威 v1.2：不设固定张数、16 MiB 会话预算、
320 KB 目标、schema 3、根目录 main.log / device.json / _session.json。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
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
    'rulesRepo': ROOT / 'contracts/诊断日志仓附件规范.md',
    'rulesVault': pathlib.Path('/data/workspace/diagnostic-vault/RULES.md'),
    'images': APP / 'core/LogUploadImages.kt',
    'upload': APP / 'core/LogUpload.kt',
    'uploadUi': APP / 'LogUploadUi.kt',
    'about': APP / 'AboutUi.kt',
    'client': APP / 'relay/LogUploadClient.kt',
    'manifest': ROOT / 'app/src/main/AndroidManifest.xml',
    'gradle': ROOT / 'app/build.gradle.kts',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []
    im = s['images']
    up = s['upload']
    ui = s['uploadUi']

    # ── 1. 完全手动：唯一入口、点击闸门、零自动重放 ──────────────────
    for tok in ('fromUserClick', 'if (!fromUserClick)', 'LOG_UPLOAD_GATE',
                'blocked=non_user_click', 'action_id', '"user_manual"'):
        if tok not in up:
            e.append('手动闸门缺 ' + tok)
    if 'uploadSession(' not in up:
        e.append('没开带图会话入口 uploadSession')
    calls = len(re.findall(r'LogUpload\.uploadSession\s*\(', ui))
    if calls != 1:
        e.append('UI 里 uploadSession 调用点应为 1 个（实际 %d），多一个就可能变成自动' % calls)
    if ', consent, true)' not in ui:
        e.append('上传按钮没显式传 fromUserClick=true')
    for bad, pat in (('LaunchedEffect', r'LaunchedEffect\s*\('),
                     ('ConnectivityManager', r'ConnectivityManager'),
                     ('WorkManager', r'WorkManager'),
                     ('enqueueUniqueWork', r'enqueueUniqueWork'),
                     ('BOOT_COMPLETED', r'BOOT_COMPLETED')):
        if re.search(pat, ui) or re.search(pat, up):
            e.append('上传链路出现自动触发写法 ' + bad)
    # R426 · 选图按层见 0.9.11 修复后的形态改准：系统 Photo Picker 默认构造
    # + 旧机型 GetMultipleContents 兜底；塞 maxItems 超大数会直接抛异常闪退。
    if 'PickMultipleVisualMedia()' not in ui:
        e.append('选图没走系统 Photo Picker 默认构造')
    if 'GetMultipleContents' not in ui:
        e.append('缺旧机型兜底选择器 GetMultipleContents')
    if re.search(r'PickMultipleVisualMedia\s*\(\s*\d', ui) or re.search(r'maxItems\s*=', ui):
        e.append('Photo Picker 塞了 maxItems（层见 0.9.11 闪退坑）')

    # ── 2. 图片：v1.2 不限张数、16MiB 预算、320KB 目标、不静默丢 ───
    for tok in ('SESSION_LIMIT_BYTES = 16 * 1024 * 1024',
                'SESSION_RESERVE_BYTES = 64 * 1024',
                'TARGET_BYTES = 320 * 1024',
                'SINGLE_HARD_BYTES = 2 * 1024 * 1024',
                'MAX_EDGE = 1080', 'CAPTION_MAX = 200',
                'img_%02d_%s.jpg', 'inJustDecodeBounds = true', 'inSampleSize',
                'ExifInterface', 'Bitmap.CompressFormat.JPEG', 'fun sha256',
                'CAPTION_BLACK.any { it.containsMatchIn(caption) }',
                'remaining', '留在列表里', 'withContext(Dispatchers.IO)',
                '?.use {', 'recycle()'):
        if tok not in im:
            e.append('图片准备缺 ' + tok)
    imports = [l for l in im.splitlines() if l.strip().startswith('import ')]
    if any('androidx.exifinterface' in l or 'coil' in l.lower()
           or 'okhttp' in l.lower() for l in imports):
        e.append('图片模块引了新依赖（零依赖红线）')
    for bad in ('exifinterface', 'workmanager', 'coil', 'okhttp'):
        if bad in s['gradle'].lower():
            e.append('build.gradle 出现新依赖 ' + bad)
    if '不设张数上限' not in ui:
        e.append('UI 仍写死张数上限（v1.2 不限张数）')
    if '再点一次' not in ui:
        e.append('装不下的图没提示再点一次接着传')

    # ── 3. 注释：同源黑名单、不过长行丢弃、勾选可选、不 OCR ─────────
    if 'CAPTION_BLACK.any { it.containsMatchIn(caption) }' not in im:
        e.append('用户注释没过同源凭证黑名单')
    if '[DROP:content]' in im:
        e.append('用户注释被套上长中文行丢弃（会误杀主动写的短句）')
    if '不做 OCR' not in im and '不做 OCR' not in ui:
        e.append('没写明图片内文字不做 OCR')
    if 'attachment_consent' not in up or 'Checkbox' not in ui:
        e.append('确认勾选字段/控件被摘')
    if '不勾也照传' not in ui:
        e.append('勾选被写成必选，违反 v1.2「不勾也照传」')
    if 'ocr_skipped' not in up:
        e.append('会话单没记 ocr_skipped')

    # ── 4. 会话单：v1.2 根目录三件、schema 3、顺序、旧锚点 ──────────
    for tok in ('"main.log"', '"device.json"', 'dir + "attachments/"',
                'image_count', 'images_bytes', 'attachments_total_bytes',
                'schema_version", 3', 'put("attachments"', 'put("files"',
                'sha8', 'sha12(', 'totals_bytes', 'R423 更新最近上传清单'):
        if tok not in up:
            e.append('会话单缺 ' + tok)
    i_dev = up.find('cli.putFile(dir + deviceName')
    i_att = up.find('dir + "attachments/"')
    i_ses = up.find('cli.putFile(dir + "_session.json"')
    if min(i_dev, i_att, i_ses) < 0 or not (i_dev < i_att < i_ses):
        e.append('根目录/附件/_session.json 顺序被改')
    for tok in ('internal object LogUpload', 'internal sealed class State',
                'internal suspend fun validate', 'const val APP_ID = "tingben"',
                'zjh1934/diagnostic-vault', 'dirPrefix', 'sanitize(raw)',
                'MAX_BYTES', '[DROP:content]', 'blackHits > 0', 'sanitize_pass'):
        if tok not in up:
            e.append('R420 旧锚点被改坏 ' + tok)
    if '失败不写' not in up and 'manifest 只在成功后' not in up:
        e.append('manifest 失败不写的约束丢了')

    # ── 5. 零出站 / Manifest 零改动 ──────────────────────────────────
    if '只允许连 api.github.com' not in s['client']:
        e.append('上传客户端域名白名单被改')
    for bad in ('READ_MEDIA_IMAGES', 'READ_EXTERNAL_STORAGE'):
        if bad in s['manifest']:
            e.append('Manifest 为选图加了读图权限（零改动红线）')

    # ── 6. 规范与发版对齐 ────────────────────────────────────────────
    rr = s['rulesRepo']
    for tok in ('img_{nn}_{sha8}.jpg', 'schema_version = 3', '16 MiB',
                '320 KB', '200 字', '不设固定张数上限', 'device.json',
                '不点任何按钮', '不勾也照传', 'LOG_UPLOAD_GATE'):
        if tok not in rr:
            e.append('仓库内附件规范缺 ' + tok)
    if s['rulesVault'] and 'img_{nn}_{sha8}.jpg' not in s['rulesVault']:
        e.append('诊断仓 RULES.md 没同步 v1.2 附件规范')
    ver = s['ver'].strip()
    # R424 · 不绑死某个修订号（一升版就恒红）；仍要求四份文档都含当前真值。
    if not re.match(r'^1\.1\.\d+$', ver):
        e.append('版本真值源格式不对')
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐 ' + k)
    if 'r422_verify.py' not in s['ci']:
        e.append('CI 漏挂 r422')
    if '"r422_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r422')

    return e


BAD = [
    ('trigger 被改成自动', lambda d: d.__setitem__('upload', d['upload'].replace('"user_manual"', '"auto"')), '手动闸门'),
    ('点击闸门被摘', lambda d: d.__setitem__('upload', d['upload'].replace('if (!fromUserClick)', 'if (false)')), '手动闸门'),
    ('gate 埋点被摘', lambda d: d.__setitem__('upload', d['upload'].replace('LOG_UPLOAD_GATE', 'NO_GATE')), '手动闸门'),
    ('action_id 被摘', lambda d: d.__setitem__('upload', d['upload'].replace('action_id', 'click_id')), '手动闸门'),
    ('UI 多一个自动调用', lambda d: d.__setitem__('uploadUi', d['uploadUi'] + '\n// LaunchedEffect(Unit) { LogUpload.uploadSession(c, {}, emptyList(), false, true) }\n'), 'LaunchedEffect'),
    ('选图回调直接传', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('fun addUris(uris: List<Uri>) {', 'fun addUris(uris: List<Uri>) { LogUpload.uploadSession(c, {}, emptyList(), false, true)')), '调用点应为 1'),
    ('fromUserClick 被改 false', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace(', consent, true)', ', consent, false)')), 'fromUserClick'),
    ('16MiB 预算被改', lambda d: d.__setitem__('images', d['images'].replace('SESSION_LIMIT_BYTES = 16 * 1024 * 1024', 'SESSION_LIMIT_BYTES = 8 * 1024 * 1024')), 'SESSION_LIMIT_BYTES'),
    ('320KB 目标被改', lambda d: d.__setitem__('images', d['images'].replace('TARGET_BYTES = 320 * 1024', 'TARGET_BYTES = 2 * 1024 * 1024')), 'TARGET_BYTES'),
    ('2MiB 单文件被改', lambda d: d.__setitem__('images', d['images'].replace('SINGLE_HARD_BYTES = 2 * 1024 * 1024', 'SINGLE_HARD_BYTES = 99 * 1024 * 1024')), 'SINGLE_HARD_BYTES'),
    ('长边被放开', lambda d: d.__setitem__('images', d['images'].replace('MAX_EDGE = 1080', 'MAX_EDGE = 99999')), 'MAX_EDGE'),
    ('注释字数被放开', lambda d: d.__setitem__('images', d['images'].replace('CAPTION_MAX = 200', 'CAPTION_MAX = 9999')), 'CAPTION_MAX'),
    ('文件名被改', lambda d: d.__setitem__('images', d['images'].replace('img_%02d_%s.jpg', 'shot_%02d.jpg')), 'img_%02d_%s.jpg'),
    ('bounds 采样被摘', lambda d: d.__setitem__('images', d['images'].replace('inJustDecodeBounds = true', 'inJustDecodeBounds = false')), 'inJustDecodeBounds'),
    ('EXIF 旋转被摘', lambda d: d.__setitem__('images', d['images'].replace('ExifInterface', 'NoExif')), 'ExifInterface'),
    ('流不关', lambda d: d.__setitem__('images', d['images'].replace('?.use {', '?.let {')), '?.use {'),
    ('Bitmap 不回收', lambda d: d.__setitem__('images', d['images'].replace('recycle()', 'keep()')), 'recycle()'),
    ('注释黑名单被摘', lambda d: d.__setitem__('images', d['images'].replace('CAPTION_BLACK.any { it.containsMatchIn(caption) }', 'false')), 'CAPTION_BLACK.any'),
    ('注释被套长行丢弃', lambda d: d.__setitem__('images', d['images'] + '\n// [DROP:content]\n'), '长中文行丢弃'),
    ('读不出静默丢', lambda d: d.__setitem__('images', d['images'].replace('留在列表里', '静默跳过')), '留在列表里'),
    ('不勾也照传被摘', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('不勾也照传', '不勾不许传')), '不勾也照传'),
    ('main.log 被改', lambda d: d.__setitem__('upload', d['upload'].replace('"main.log"', '"main.txt"')), '会话单缺'),
    ('device.json 被摘', lambda d: d.__setitem__('upload', d['upload'].replace('"device.json"', '"env.json"')), '会话单缺'),
    ('附件路径被摘', lambda d: d.__setitem__('upload', d['upload'].replace('dir + "attachments/"', 'dir + p.fileName')), '会话单缺'),
    ('会话单提前', lambda d: d.__setitem__('upload', d['upload'].replace('_session.json', 'session.txt')), '顺序被改'),
    ('schema 没升', lambda d: d.__setitem__('upload', d['upload'].replace('schema_version", 3', 'schema_version", 2')), 'schema_version'),
    ('勾选字段被摘', lambda d: d.__setitem__('upload', d['upload'].replace('attachment_consent', 'no_consent')), '确认勾选字段'),
    ('旧锚点 sanitize 被摘', lambda d: d.__setitem__('upload', d['upload'].replace('sanitize(raw)', 'raw to 0')), 'R420 旧锚点'),
    ('Manifest 加了读图权限', lambda d: d.__setitem__('manifest', d['manifest'] + '\n    <uses-permission android:name="android.permission.READ_MEDIA_IMAGES" />\n'), '读图权限'),
    ('规范没同步', lambda d: d.__setitem__('rulesRepo', d['rulesRepo'].replace('img_{nn}_{sha8}.jpg', 'image.jpg')), '附件规范'),
    ('规范丢了 schema3', lambda d: d.__setitem__('rulesRepo', d['rulesRepo'].replace('schema_version = 3', 'schema_version = 2')), '附件规范'),
    ('CI 漏挂', lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r422_verify.py', '')), 'CI 漏挂'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace('"r422_verify.py"', '')), '现行清单'),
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
    print('R422/R423 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R422/R423 FAIL %d 项' % len(e))
        return 1
    print('R422/R423 PASS · 手动上传 / v1.2 不限张数 / 16MiB / 注释脱敏 / schema3')
    return 0


if __name__ == '__main__':
    sys.exit(main())
