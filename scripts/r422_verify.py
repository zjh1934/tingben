#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R422 · 手动上传日志「图片 + 文字注释」守门。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。

守的是 R422 用户口径：
  · 日志不是自动上传，是手动上传；选图 / 写注释只是上传前编辑态；
  · 一次点击 = 一个 action_id = 一次上传事务，非用户点击调用栈一律挡回；
  · 图片压到 2 MiB 内、压不下整次中止不静默丢图；
  · 每张图一段文字注释，走同源凭证黑名单但不过长中文行丢弃；
  · 图片内文字不 OCR，靠一次性勾选确认兜底；
  · 会话单最后写、manifest 成功后才覆盖、零新依赖、Manifest 零改动。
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
    'r420': ROOT / 'scripts/r420_verify.py',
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
    if 'fromUserClick, true)' not in ui and ', consent, true)' not in ui:
        e.append('上传按钮没显式传 fromUserClick=true')
    # 只认真实调用，不把 KDoc 里「禁止 LaunchedEffect / WorkManager」的反例词误判成违规
    for bad, pat in (('LaunchedEffect', r'LaunchedEffect\s*\('),
                     ('ConnectivityManager', r'ConnectivityManager'),
                     ('WorkManager', r'WorkManager'),
                     ('onNetAvailable', r'onNetAvailable'),
                     ('enqueueUniqueWork', r'enqueueUniqueWork'),
                     ('BOOT_COMPLETED', r'BOOT_COMPLETED')):
        if re.search(pat, ui) or re.search(pat, up):
            e.append('上传链路出现自动触发写法 ' + bad)
    if 'picker.launch("image/*")' not in ui:
        e.append('选图没走系统选择器')
    if 'GetMultipleContents' not in ui:
        e.append('选图契约不是 GetMultipleContents（会引新权限/新依赖）')

    # ── 2. 图片：零依赖压缩、不静默丢、EXIF、关流、上限 ─────────────
    for tok in ('MAX_IMAGES = 3', 'IMAGE_LIMIT_BYTES = 600 * 1024',
                'MAX_EDGE = 1080', 'inJustDecodeBounds = true', 'inSampleSize',
                'ExifInterface', 'Bitmap.CompressFormat.JPEG', 'CAPTION_MAX = 120',
                'Prep.Fail', 'fun sha256', 'shot%02d.jpg',
                'withContext(Dispatchers.IO)', '?.use {',
                'CAPTION_BLACK.any { it.containsMatchIn(caption) }'):
        if tok not in im:
            e.append('图片准备缺 ' + tok)
    imports = [l for l in im.splitlines() if l.strip().startswith('import ')]
    if any('androidx.exifinterface' in l or 'coil' in l.lower()
           or 'okhttp' in l.lower() for l in imports):
        e.append('图片模块引了新依赖（零依赖红线）')
    for bad in ('exifinterface', 'workmanager', 'coil', 'okhttp'):
        if bad in s['gradle'].lower():
            e.append('build.gradle 出现新依赖 ' + bad)
    if '压不到 600 KB' not in im or '换一张' not in im:
        e.append('压不下 / 读不出的图没给可见失败（会静默丢图）')
    if 'recycle()' not in im:
        e.append('Bitmap 没回收（大图 OOM 回潮）')

    # ── 3. 注释：同源黑名单、不过长行丢弃、不 OCR ────────────────────
    if 'CAPTION_BLACK' not in im or 'CAPTION_BLACK.any' not in im:
        e.append('用户注释没过同源凭证黑名单')
    if '[DROP:content]' in im:
        e.append('用户注释被套上长中文行丢弃（会误杀主动写的短句）')
    if '不做 OCR' not in im and '不做 OCR' not in up:
        e.append('没写明图片内文字不做 OCR')
    if 'attachment_consent' not in up or 'Checkbox' not in ui:
        e.append('图片内文字漏口没靠一次性勾选兜底')
    if 'ocr_skipped' not in up:
        e.append('会话单没记 ocr_skipped')

    # ── 4. 会话单：附件字段、顺序、旧锚点一个不破 ────────────────────
    for tok in ('dir + "attachments/"', 'attachments_total_bytes', 'attachment_consent',
                'schema_version", 2', 'put("attachments"', 'put("files"',
                'totals_bytes", body.size + imgTotal'):
        if tok not in up:
            e.append('会话单缺 ' + tok)
    i_att = up.find('dir + "attachments/"')
    i_ses = up.find('cli.putFile(dir + "_session.json"')
    if i_att < 0 or i_ses < 0 or i_att > i_ses:
        e.append('_session.json 没在附件 PUT 之后最后写')
    for tok in ('internal object LogUpload', 'internal sealed class State',
                'internal suspend fun validate', 'const val APP_ID = "tingben"',
                'zjh1934/diagnostic-vault', 'dirPrefix', 'sanitize(raw)',
                'MAX_BYTES', '[DROP:content]', 'blackHits > 0', 'sanitize_pass'):
        if tok not in up:
            e.append('R420 旧锚点被改坏 ' + tok)
    if 'R422 更新最近上传清单' not in up:
        e.append('manifest 没标 R422')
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
    for tok in ('shot01.jpg', 'user_manual', 'schema_version', 'attachments/',
                '不静默丢图', '不做 OCR', '不点任何按钮', '600 KB'):
        if tok not in rr:
            e.append('仓库内附件规范缺 ' + tok)
    if s['rulesVault'] and 'shot01.jpg' not in s['rulesVault']:
        e.append('诊断仓 RULES.md 没同步附件规范')
    ver = s['ver'].strip()
    if ver != '1.1.73':
        e.append('版本真值源不是 1.1.73')
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐 ' + k)
    if 'r422_verify.py' not in s['ci']:
        e.append('CI 漏挂 r422')
    if '"r422_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r422')
    if 'r420_verify.py' not in s['ci']:
        e.append('旧守门 r420 被摘')

    return e


BAD = [
    ('trigger 被改成自动', lambda d: d.__setitem__('upload', d['upload'].replace('"user_manual"', '"auto"')), 'user_manual'),
    ('点击闸门被摘', lambda d: d.__setitem__('upload', d['upload'].replace('if (!fromUserClick)', 'if (false)')), '手动闸门'),
    ('gate 埋点被摘', lambda d: d.__setitem__('upload', d['upload'].replace('LOG_UPLOAD_GATE', 'NO_GATE')), 'LOG_UPLOAD_GATE'),
    ('action_id 被摘', lambda d: d.__setitem__('upload', d['upload'].replace('action_id', 'click_id')), 'action_id'),
    ('UI 多一个自动调用', lambda d: d.__setitem__('uploadUi', d['uploadUi'] + '\n// LaunchedEffect(Unit) { LogUpload.uploadSession(c, {}, emptyList(), false, true) }\n'), 'LaunchedEffect'),
    ('选图回调直接传', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('picker.launch("image/*")', 'picker.launch("image/*"); LogUpload.uploadSession(c, {}, emptyList(), false, true)')), '调用点应为 1'),
    ('图片上限被放开', lambda d: d.__setitem__('images', d['images'].replace('MAX_IMAGES = 3', 'MAX_IMAGES = 999')), 'MAX_IMAGES'),
    ('600KB 上限被放开', lambda d: d.__setitem__('images', d['images'].replace('IMAGE_LIMIT_BYTES = 600 * 1024', 'IMAGE_LIMIT_BYTES = 99 * 1024 * 1024')), 'IMAGE_LIMIT_BYTES'),
    ('注释字数被放开', lambda d: d.__setitem__('images', d['images'].replace('CAPTION_MAX = 120', 'CAPTION_MAX = 9999')), 'CAPTION_MAX'),
    ('长边被放开', lambda d: d.__setitem__('images', d['images'].replace('MAX_EDGE = 1080', 'MAX_EDGE = 99999')), 'MAX_EDGE'),
    ('bounds 采样被摘', lambda d: d.__setitem__('images', d['images'].replace('inJustDecodeBounds = true', 'inJustDecodeBounds = false')), 'inJustDecodeBounds'),
    ('EXIF 旋转被摘', lambda d: d.__setitem__('images', d['images'].replace('ExifInterface', 'NoExif')), 'ExifInterface'),
    ('流不关', lambda d: d.__setitem__('images', d['images'].replace('?.use {', '?.let {')), '?.use {'),
    ('注释黑名单被摘', lambda d: d.__setitem__('images', d['images'].replace('CAPTION_BLACK.any { it.containsMatchIn(caption) }', 'false')), 'CAPTION_BLACK.any'),
    ('注释被套长行丢弃', lambda d: d.__setitem__('images', d['images'] + '\n// [DROP:content]\n'), '长中文行丢弃'),
    ('图片压不下静默丢', lambda d: d.__setitem__('images', d['images'].replace('压不到 600 KB，请裁一下再传', '跳过该图')), '静默丢图'),
    ('附件路径被摘', lambda d: d.__setitem__('upload', d['upload'].replace('dir + "attachments/"', 'dir + p.fileName')), '会话单缺'),
    ('会话单提前', lambda d: d.__setitem__('upload', d['upload'].replace('_session.json', 'session.txt')), '最后写'),
    ('勾选兜底被摘', lambda d: d.__setitem__('upload', d['upload'].replace('attachment_consent', 'no_consent')), 'attachment_consent'),
    ('schema 没升', lambda d: d.__setitem__('upload', d['upload'].replace('schema_version", 2', 'schema_version", 1')), 'schema_version'),
    ('旧锚点 sanitize 被摘', lambda d: d.__setitem__('upload', d['upload'].replace('sanitize(raw)', 'raw to 0')), 'R420 旧锚点'),
    ('Manifest 加了读图权限', lambda d: d.__setitem__('manifest', d['manifest'] + '\n    <uses-permission android:name="android.permission.READ_MEDIA_IMAGES" />\n'), '读图权限'),
    ('规范没同步', lambda d: d.__setitem__('rulesRepo', d['rulesRepo'].replace('shot01.jpg', 'image_01.jpg').replace('shot01', 'image_01')), '附件规范'),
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
    print('R422 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R422 FAIL %d 项' % len(e))
        return 1
    print('R422 PASS · 手动上传 / 图片压缩 / 注释脱敏 / 附件会话单 / 零依赖')
    return 0


if __name__ == '__main__':
    sys.exit(main())
