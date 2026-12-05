#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R420 · 收口守门：手动上传诊断日志 + 悬浮朗读球落地 + 发版对齐。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。

守的是本轮用户口径：
  · 账号下建一个多软件共用的私有日志仓，规则写进去，听本先占位；
  · 已有日志功能之上加「手动上传日志」按钮，首次填仓库地址 + 令牌，
    填一次就记住，令牌过期给可点的中文提示；
  · 悬浮窗这一轮落地（三态 / 防抖 / 分块合成 / 追加首页 / 顺序播）；
  · 升一个修订号出一次包，CI 与现行清单都挂上守门。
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
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'r419': ROOT / 'scripts/r419_verify.py',
    'manifest': ROOT / 'app/src/main/AndroidManifest.xml',
    'about': APP / 'AboutUi.kt',
    'settings': APP / 'SettingsUi.kt',
    'prefs': APP / 'core/Prefs.kt',
    'clipPrefs': APP / 'core/LogUploadPrefs.kt',
    'upload': APP / 'core/LogUpload.kt',
    'uploadUi': APP / 'LogUploadUi.kt',
    'client': APP / 'relay/LogUploadClient.kt',
    'service': APP / 'ClipBallService.kt',
    'view': APP / 'ClipBallView.kt',
    'runner': APP / 'core/ClipTaskRunner.kt',
    'layout': APP / 'OverlayLayoutPolicy.kt',
    'library': APP / 'core/ClipLibrary.kt',
    'input': APP / 'InputReadUi.kt',
    'backup': ROOT / 'app/src/main/res/xml/data_extraction_rules.xml',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []

    # ── 1. 日志仓：App 只带提示，不把私有仓写死成唯一地址 ──────────
    u = s['upload']
    if 'zjh1934/diagnostic-vault' not in u:
        e.append('日志仓占位提示没写进 App')
    if 'const val APP_ID = "tingben"' not in u:
        e.append('app_id 没编译期写死（路径首段会被用户输入拼装）')
    if 'dirPrefix' not in u or 'v" + version()' not in u or 'dayStamp()' not in u:
        e.append('四层会话路径被改（软件/版本/日期/会话）')
    if 'user_manual' not in u:
        e.append('trigger 没写死 user_manual（会变成自动采集口径）')
    if 'sanitize_pass' not in u:
        e.append('会话单缺脱敏规则版本')

    # ── 2. 上传前脱敏与会话单顺序 ───────────────────────────────────
    for tok in ('fun sanitize', '[REDACTED]', '[DROP:content]', 'blackHits > 0',
                '_session.json', 'TRUNCATED', 'MAX_BYTES'):
        if tok not in u:
            e.append('上传链路缺 ' + tok)
    if '失败不写' not in u and 'manifest' not in u:
        e.append('manifest 失败不写的约束丢了')
    if 'cli.putFile(dir + "_session.json"' not in u:
        e.append('_session.json 没最后传')
    if 'sanitize(raw)' not in u:
        e.append('脱敏复验没接在导出包上')

    # ── 3. 令牌：不硬编码、不回显、Keystore、401 优雅降级 ────────────
    p = s['clipPrefs']
    for tok in ('AndroidKeyStore', 'AES/GCM/NoPadding', 'KeyGenParameterSpec',
                'setUserAuthenticationRequired', 'fun decrypt', 'fun clear(',
                'markAuthBad', 'markOk', 'statusText', 'parseRepo'):
        if tok not in p:
            e.append('LogUploadPrefs 缺 ' + tok)
    if '.setUserAuthenticationRequired(true)' in p:
        e.append('Keystore 被绑上锁屏认证（低频上传会被卡死）')
    if 'ghp_' in s['client'] or 'github_pat_' in s['client']:
        e.append('relay 包里出现令牌字面量（r377 同源红线）')
    if 'Authorization", "Bearer " + token' not in s['client']:
        e.append('上传客户端没带 Bearer 凭据头')
    if '"只允许连 api.github.com"' not in s['client']:
        e.append('上传客户端没做域名白名单硬校验')
    if '409' not in s['client'] or '422' not in s['client'] or 'sha' not in s['client']:
        e.append('Contents API 的 sha / 409 / 422 语义被改')
    if 'repoExists' not in s['client']:
        e.append('404 二义性没复验 GET /repos')
    ui = s['uploadUi']
    for tok in ('LogUploadCard(c)', '保存并验证', '留空则不修改', '清除配置',
                '令牌已失效', 'PasswordVisualTransformation', 'configured(c)'):
        if tok not in ui and tok not in s['about'] and tok not in s['settings']:
            e.append('上传 UI 缺 ' + tok)
    # R436 · 用户口径「上传日志不要放在版本/关于这里，要放在导出日志那里」：
    # 判据等值迁移到「设置 → 开发者工具」的导出区，并加一条负空间防回潮。
    # 不是放宽：摘卡片照样红，只是摘的位置换了；关于页再挂也红。
    if 'LogUploadCard(c)' not in s['settings']:
        e.append('开发者工具导出区没挂上传日志卡片')
    if 'LogUploadCard(c)' in s['about']:
        e.append('上传日志卡片回潮到关于页')
    if 'sharedpref' not in s['backup'] or 'data-extraction-rules' not in s['backup']:
        e.append('备份排除规则被摘')

    # ── 4. 悬浮球：三态 / 防抖 / 取词红线 / 仲裁 / 分块 ──────────────
    v = s['view']
    for st in ('IDLE', 'SYNTH', 'PLAYING', 'ERROR'):
        if 'ClipBallState.' + st not in v and st not in v:
            e.append('三态缺 ' + st)
    for tok in ('animateWidth', 'flashError', 'restoreFromError', 'reduceMotion',
                'FLAG_NOT_FOCUSABLE', 'FLAG_NOT_TOUCH_MODAL'):
        if tok not in v and tok not in s['service']:
            e.append('悬浮球缺 ' + tok)
    sv = s['service']
    for tok in ('MIN_SYNTH_MS = 300L', 'PLAY_TAIL_MS = 600L', 'ERROR_MS',
                'TYPE_APPLICATION_OVERLAY', 'ACTION_STOP', 'startForeground',
                'ClipReadLauncher.launch', 'ClipBridge.consume',
                'ClipTaskRunner.run', 'createParts', 'PlayQueue.setTracks'):
        if tok not in sv:
            e.append('悬浮球服务缺 ' + tok)
    if re.search(r'getPrimaryClip\s*\(', sv):
        e.append('前台服务直读剪贴板（只能走透明中转页）')
    if 'specialUse' not in s['manifest'] or '.ClipBallService' not in s['manifest']:
        e.append('清单没声明 specialUse 悬浮球服务')
    if 'PROPERTY_SPECIAL_USE_FGS_SUBTYPE' not in s['manifest']:
        e.append('specialUse 用途说明被摘')
    if 'ClipBallRow(c)' not in s['settings'] or 'fun clipBall' not in s['prefs']:
        e.append('设置页开关 / Prefs 存储没接上')
    if 'status_bar_height' not in s['layout'] or 'maximumWindowMetrics' not in s['layout']:
        e.append('OverlayLayoutPolicy 没算状态栏或没在 API 30+ 重算窗口')
    for tok in ('TextSplitter.split', 'OWNER_CLIP', 'awaitAndAcquire'):
        if tok not in s['runner']:
            e.append('分块执行体缺 ' + tok)
    if 'parts' not in s['library'] or 'playableFiles' not in s['library']:
        e.append('ClipLibrary 没兼容多块条目')
    if 'flatMap' not in s['input'] or 'playableFiles()' not in s['input']:
        e.append('首页片段列表没展开多块顺序播')

    # ── 5. 发版对齐：版本唯一真值源 + CI + 现行清单 ─────────────────
    ver = s['ver'].strip()
    if not re.match(r'^\d+\.\d+\.\d+$', ver):
        e.append('version.txt 不是三段版本号')
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐：' + k)
    for name in ('r419', 'r420'):
        for mode in ('', ' --selftest'):
            if 'python3 scripts/' + name + '_verify.py' + mode not in s['ci']:
                e.append('CI 漏挂 ' + name + mode)
        if '"' + name + '_verify.py"' not in s['r135']:
            e.append('r135 现行清单漏登记 ' + name)
    if 'r420_verify.py' not in pathlib.Path(__file__).read_text(encoding='utf-8'):
        e.append('守门自指被摘')

    # ── R421 · 真编译错误防回潮（静态守门挡不住 import 包名与可见性，
    # rc #319 的 gradle 把这两处打回；这里把报错形态钉死，不再靠真编译兜） ──
    v = s['view']
    if 'import android.view.animation.LinearInterpolator' not in v:
        e.append('ClipBallView 缺 view.animation.LinearInterpolator 导入')
    if 'import android.animation.LinearInterpolator' in v:
        e.append('ClipBallView 回潮到不存在的 android.animation.LinearInterpolator')
    up = s['upload']
    for tok, why in (('internal object LogUpload', 'LogUpload 对外仍是 public'),
                     ('internal sealed class State', 'State 对外仍是 public'),
                     ('internal suspend fun validate', 'validate 对外仍是 public')):
        if tok not in up:
            e.append(why + '（会暴露 internal 的 UiError / Res）')

    return e


BAD = [
    ('日志仓占位被改', lambda d: d.__setitem__('upload', d['upload'].replace('zjh1934/diagnostic-vault', 'x/y')), '日志仓占位'),
    ('app_id 可由输入拼', lambda d: d.__setitem__('upload', d['upload'].replace('const val APP_ID = "tingben"', 'var APP_ID = "x"')), 'app_id'),
    ('脱敏复验被摘', lambda d: d.__setitem__('upload', d['upload'].replace('sanitize(raw)', 'raw to 0')), '脱敏复验'),
    ('会话单不最后传', lambda d: d.__setitem__('upload', d['upload'].replace('_session.json', 'session.txt')), '_session.json'),
    ('Keystore 被换明文', lambda d: d.__setitem__('clipPrefs', d['clipPrefs'].replace('AndroidKeyStore', 'SharedPreferences')), 'AndroidKeyStore'),
    ('绑锁屏认证回潮', lambda d: d.__setitem__('clipPrefs', d['clipPrefs'] + '\n    .setUserAuthenticationRequired(true)\n'), '锁屏认证'),
    ('备份排除被摘', lambda d: d.__setitem__('backup', d['backup'].replace('sharedpref', 'file')), '备份排除'),
    ('relay 包硬编码令牌', lambda d: d.__setitem__('client', d['client'] + '\n// ghp_abcdefghijklmnopqrstuvwxyz0123456789\n'), '令牌字面量'),
    ('域名白名单被摘', lambda d: d.__setitem__('client', d['client'].replace('只允许连 api.github.com', 'allow any')), '域名白名单'),
    ('404 不复验', lambda d: d.__setitem__('client', d['client'].replace('repoExists', 'noRepoCheck')), '404'),
    ('开发者工具摘上传卡片', lambda d: d.__setitem__('settings', d['settings'].replace('LogUploadCard(c)', '')), '开发者工具导出区没挂'),
    ('上传卡片回潮关于页', lambda d: d.__setitem__('about', d['about'] + '\nLogUploadCard(c)\n'), '回潮到关于页'),
    ('UI 回显令牌', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('PasswordVisualTransformation', 'PlainVisualTransformation')), 'PasswordVisualTransformation'),
    ('服务直读剪贴板', lambda d: d.__setitem__('service', d['service'] + '\n// getPrimaryClip()\n'), '直读'),
    ('三态缺 PLAYING', lambda d: d.__setitem__('view', d['view'].replace('PLAYING', 'ZZZ')), 'PLAYING'),
    ('防抖 300ms 被改', lambda d: d.__setitem__('service', d['service'].replace('MIN_SYNTH_MS = 300L', 'MIN_SYNTH_MS = 0L')), 'MIN_SYNTH_MS'),
    ('收尾 600ms 被摘', lambda d: d.__setitem__('service', d['service'].replace('PLAY_TAIL_MS = 600L', 'PLAY_TAIL_MS = 0L')), 'PLAY_TAIL_MS'),
    ('specialUse 被摘', lambda d: d.__setitem__('manifest', d['manifest'].replace('specialUse', 'dataSync')), 'specialUse'),
    ('切块绕过 TextSplitter', lambda d: d.__setitem__('runner', d['runner'].replace('TextSplitter', 'FakeSplitter')), 'TextSplitter.split'),
    ('多块兼容被摘', lambda d: d.__setitem__('library', d['library'].replace('playableFiles', 'singleFile')), '多块'),
    ('版本串没对齐', lambda d: d.__setitem__('status', d['status'].replace(d['ver'].strip(), '9.9.9')), '版本串没对齐'),
    ('CI 漏挂 r420', lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r420_verify.py', '')), 'CI 漏挂'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace('"r420_verify.py"', '')), '现行清单'),
    ('插值器包名回潮', lambda d: d.__setitem__('view', d['view'].replace('import android.view.animation.LinearInterpolator', 'import android.animation.LinearInterpolator')), '回潮'),
    ('LogUpload 可见性回潮', lambda d: d.__setitem__('upload', d['upload'].replace('internal object LogUpload', 'object LogUpload')), 'public'),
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
    print('R420 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD))
          if not failed else 'R420 反向注入漏放：' + ', '.join(failed))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    bad = check(sources())
    if bad:
        for x in bad:
            print('  RED  ' + x)
        print('R420 判红 %d 项' % len(bad))
        return 1
    print('R420 PASS · 日志仓占位 / 手动上传 / 令牌轮换 / 悬浮球收口 / 发版对齐')
    return 0


if __name__ == '__main__':
    sys.exit(main())
