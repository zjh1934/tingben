#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R436 · 用户 2026-12-05 六条反馈的第一批（入口 / 预填 / 悬浮窗）。

用户原话要点：
  ① 上传日志不该放在「版本 / 关于」这里，早说过要放在「导出日志」那里；
  ② 这软件就自己用，仓库地址预填好、可删可改（令牌自己填一次即记住）；
  ③ 进度的悬浮窗和剪贴板朗读的悬浮窗为什么不能并存；
  ④ 悬浮窗的不透明度、贴边、贴边半隐藏、大小为什么不能设置。
本批只落这四条；「点继续制作跳章」与「目录页非常卡」是同一轮反馈里另外
两条真机 bug，要动 Producer 主循环与目录页 IO 调度，单独一批配真编译。

**改准不放宽**：r420 原来守「关于页挂上传卡片」，按用户口径等值迁移到
「设置 → 开发者工具导出区挂卡片」，并加一条负空间「关于页不许回潮」；
摘卡片照样红，只是摘的位置换了。r345 的 RING_DP 字面量、R313 拖动锚点、
上传链路唯一发起点、零权限、零新依赖全部一字未动。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'about': APP / 'AboutUi.kt',
    'settings': APP / 'SettingsUi.kt',
    'uploadUi': APP / 'LogUploadUi.kt',
    'prefs': APP / 'core/Prefs.kt',
    'policy': APP / 'OverlayLayoutPolicy.kt',
    'ov': APP / 'OverlayProgress.kt',
    'service': APP / 'ClipBallService.kt',
    'produceSvc': APP / 'ProduceService.kt',
    'r420': ROOT / 'scripts/r420_verify.py',
    'r345': ROOT / 'scripts/r345_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'baseline': ROOT / 'contracts/ui_function_baseline.json',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []
    about, settings, ui, prefs = s['about'], s['settings'], s['uploadUi'], s['prefs']
    policy, ov, svc, psvc = s['policy'], s['ov'], s['service'], s['produceSvc']
    r420, ci, r135 = s['r420'], s['ci'], s['r135']

    # ① 上传日志归位到「导出日志」区
    if 'LogUploadCard(c)' not in settings:
        e.append('开发者工具导出区没挂上传日志卡片')
    if 'LogUploadCard(c)' in about:
        e.append('上传日志卡片回潮到关于页')
    # 必须紧跟「一键复制摘要 / 导出完整 .md」，不是随便塞在设置页别处
    i = settings.find('Text("导出完整 .md"')
    j = settings.find('LogUploadCard(c)')
    if i < 0 or j < 0 or j < i or j - i > 900:
        e.append('上传卡片没紧跟导出日志按钮')
    if '设置 → 开发者工具' not in about:
        e.append('关于页没给导出/上传的去处指引')
    if 'AboutCard("运行日志")' not in about or 'AboutCard("更新记录")' not in about:
        e.append('关于页运行日志/更新记录卡片被顺手削（R427 口径）')
    # r420 判据已迁移且没放宽
    if "if 'LogUploadCard(c)' not in s['settings']:" not in r420:
        e.append('r420 正向判据没迁移到设置页')
    if "if 'LogUploadCard(c)' in s['about']:" not in r420:
        e.append('r420 没加关于页回潮负空间')
    if '开发者工具摘上传卡片' not in r420 or '上传卡片回潮关于页' not in r420:
        e.append('r420 反向注入没同步换位置')

    # ② 仓库地址预填、令牌零明文
    if 'mutableStateOf(LogUpload.REPO_HINT)' not in ui:
        e.append('仓库地址没预填默认仓')
    if 'else LogUpload.REPO_HINT' not in ui:
        e.append('openConfig 未配置时没回填默认仓')
    if 'zjh1934/diagnostic-vault' not in ui and 'REPO_HINT' not in ui:
        e.append('默认仓常量丢了')
    # 地址可删可改：输入框仍是 onValueChange 写回，不是写死常量
    if 'onValueChange = { repoInput = it }' not in ui:
        e.append('仓库地址变成不可编辑')
    if 'PasswordVisualTransformation' not in ui:
        e.append('令牌输入框脱敏被摘')
    if 'LogUploadPrefs.hasToken(c)' not in ui:
        e.append('令牌「填一次即记住」机制被削')
    # 明文令牌绝不进代码：只查真实令牌形态，不误伤提示文案
    for name in ('uploadUi', 'settings', 'about'):
        if re.search(r'ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}', s[name]):
            e.append('%s 里出现明文令牌字面量' % name)

    # ③ 两球并存：原来制作中把朗读球 alpha 设 0
    if 'val want = Prefs.overlayAlpha(this)' not in svc:
        e.append('朗读球不再跟配置透明度（并存没落地）')
    if 'if (busy) 0f' in svc or 'Producer.isBusy()' in svc:
        e.append('制作中隐形互斥回潮')
    if 'NOTIF_ID = 20261204' not in svc or 'NOTIF_ID = 4711' not in psvc:
        e.append('两服务通知 ID 被改成同一个（前台服务会互相顶掉）')
    if 'OverlayLayoutPolicy.ballPx(this)' not in svc:
        e.append('朗读球尺寸没读统一配置')

    # ④ 外观四项配置，两球共用
    for tok in ('KEY_OVERLAY_ALPHA', 'KEY_OVERLAY_SIZE_DP', 'KEY_OVERLAY_SNAP',
                'KEY_OVERLAY_EDGE_HIDE', 'fun overlayAlpha(', 'fun setOverlayAlpha(',
                'fun overlaySizeDp(', 'fun setOverlaySizeDp(', 'fun overlaySnap(',
                'fun setOverlaySnap(', 'fun overlayEdgeHide(', 'fun setOverlayEdgeHide('):
        if tok not in prefs:
            e.append('Prefs 缺配置: ' + tok)
    if 'coerceIn(0.3f, 1f)' not in prefs or 'coerceIn(40, 88)' not in prefs:
        e.append('配置范围夹取被摘（坏值会把窗口画没）')
    for tok in ('fun ballPx(c: Context)', 'fun edgeX(', 'Prefs.overlaySnap(c)',
                'Prefs.overlayEdgeHide(c)'):
        if tok not in policy:
            e.append('OverlayLayoutPolicy 缺: ' + tok)
    if 'OverlayLayoutPolicy.ballPx(c)' not in ov or '(RING_DP * c.resources.displayMetrics.density)' not in ov:
        e.append('进度球尺寸没读配置 / R345 基准锚被摘')
    if 'Prefs.overlayAlpha(app)' not in ov or 'p.alpha = alphaNow' not in ov:
        e.append('进度球透明度没实时生效')
    if 'Prefs.overlaySnap(v.context)' not in ov or 'OverlayLayoutPolicy.edgeX(v.context' not in ov:
        e.append('进度球拖动没接贴边/半隐藏配置')
    if 'alpha = Prefs.overlayAlpha(this@ClipBallService)' not in svc:
        e.append('朗读球创建时没带透明度')
    for tok in ('悬浮窗外观（两枚球共用）', '不透明度 · 当前', '大小 · 当前',
                '松手贴边：', '贴边半隐藏：', 'setOverlayAlpha(c, v)',
                'setOverlaySizeDp(c, v)', 'setOverlaySnap(c, nv)',
                'setOverlayEdgeHide(c, nv)'):
        if tok not in settings:
            e.append('设置页外观控件缺: ' + tok[:36])
    # R430 两级封顶：从 ClipBallRow 到图例注释整段都不许出现第三级入口行。
    # 只从标题往后截会漏掉「插在标题前面」的注入，按上一轮 r427/r433 的老坑改严。
    i0 = settings.find('ClipBallRow(c)')
    i1 = settings.find('// R320', i0) if i0 >= 0 else -1
    seg = settings[i0:i1] if i0 >= 0 and i1 > i0 else ''
    if not seg or 'SettingsEntry(' in seg:
        e.append('外观控件里混进了第三级入口行')

    # ⑤ 守恒：老锚点 / 唯一上传发起点 / 计数基线
    if "private const val RING_DP = 56f" not in ov or '(RING_DP * dm.density)' not in ov:
        e.append('R345 圆球锚点被削')
    if 'OverlayLayoutPolicy.snap(this@ClipBallService' not in svc:
        e.append('朗读球松手贴边链被削')
    if 'fun doUpload()' not in ui or 'openConfig(' not in ui:
        e.append('上传唯一发起点被改')
    try:
        bl = json.loads(s['baseline'])['files']['SettingsUi.kt']
        if bl.get('TextButton') != 9 or bl.get('onClick') != 21:
            e.append('UI 守恒基线没跟着外观控件维护')
    except Exception as ex:
        e.append('UI 守恒基线不可读: %s' % ex)

    # ⑥ 挂载与文档
    if not re.search(r'run: python3 scripts/r436_verify\.py\s*$', ci, re.M):
        e.append('CI 漏挂正向 r436')
    if 'python3 scripts/r436_verify.py --selftest' not in ci:
        e.append('CI 漏挂反向 r436')
    if '"r436_verify.py"' not in r135:
        e.append('现行清单漏登记 r436')
    if 'R436' not in s['status'] or 'R436' not in s['map'] or 'R436' not in s['code']:
        e.append('STATUS / 地图 / 认知索引没登记 R436')
    return e


def _break_baseline(t):
    """精确改 SettingsUi.kt 那一段计数，避免同名串在别的文件里顶替成假绿。"""
    i = t.find('"SettingsUi.kt": {')
    j = t.find('}', i)
    if i < 0 or j < 0:
        return t
    return t[:i] + t[i:j].replace('"TextButton": 9', '"TextButton": 5', 1) + t[j:]


BAD = [
    ('上传卡片从导出区摘掉', lambda d: d.__setitem__('settings', d['settings'].replace('LogUploadCard(c)', '', 1)), '开发者工具导出区没挂'),
    ('上传卡片回潮关于页', lambda d: d.__setitem__('about', d['about'] + '\nLogUploadCard(c)\n'), '回潮到关于页'),
    ('卡片挪到设置页别处', lambda d: d.__setitem__('settings', d['settings'].replace('LogUploadCard(c)', '', 1) + '\nLogUploadCard(c)\n'), '没紧跟导出日志按钮'),
    ('关于页去处指引被删', lambda d: d.__setitem__('about', d['about'].replace('设置 → 开发者工具', '')), '去处指引'),
    ('运行日志卡片被摘', lambda d: d.__setitem__('about', d['about'].replace('AboutCard("运行日志")', 'AboutCard("别的")')), '运行日志/更新记录卡片'),
    ('r420 正向判据没迁移', lambda d: d.__setitem__('r420', d['r420'].replace("if 'LogUploadCard(c)' not in s['settings']:", "if False:", 1)), 'r420 正向判据没迁移'),
    ('r420 回潮负空间被摘', lambda d: d.__setitem__('r420', d['r420'].replace("if 'LogUploadCard(c)' in s['about']:", "if False:", 1)), 'r420 没加关于页回潮'),
    ('r420 反向注入被摘', lambda d: d.__setitem__('r420', d['r420'].replace('开发者工具摘上传卡片', '', 1)), 'r420 反向注入没同步'),
    ('仓库地址不再预填', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('mutableStateOf(LogUpload.REPO_HINT)', 'mutableStateOf("")', 1)), '仓库地址没预填'),
    ('openConfig 不回填', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('else LogUpload.REPO_HINT', 'else ""', 1)), 'openConfig 未配置时没回填'),
    ('地址不可编辑', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('onValueChange = { repoInput = it }', 'readOnly = true', 1)), '不可编辑'),
    ('令牌脱敏被摘', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('PasswordVisualTransformation', 'PlainVisualTransformation')), '令牌输入框脱敏'),
    ('令牌明文写进代码', lambda d: d.__setitem__('uploadUi', d['uploadUi'] + '\n// ghp_abcdefghijklmnopqrstuvwxyz0123456789\n'), '明文令牌字面量'),
    ('令牌免填机制被削', lambda d: d.__setitem__('uploadUi', d['uploadUi'].replace('LogUploadPrefs.hasToken(c)', 'false')), '填一次即记住'),
    ('制作中重新隐形互斥', lambda d: d.__setitem__('service', d['service'].replace('val want = Prefs.overlayAlpha(this)', 'val want = if (Producer.isBusy()) 0f else 1f', 1)), '制作中隐形互斥回潮'),
    ('两服务通知 ID 撞车', lambda d: d.__setitem__('service', d['service'].replace('NOTIF_ID = 20261204', 'NOTIF_ID = 4711', 1)), '通知 ID'),
    ('朗读球尺寸写死', lambda d: d.__setitem__('service', d['service'].replace('OverlayLayoutPolicy.ballPx(this)', '(56 * resources.displayMetrics.density).toInt()', 1)), '朗读球尺寸没读统一配置'),
    ('Prefs 透明度被摘', lambda d: d.__setitem__('prefs', d['prefs'].replace('fun overlayAlpha(', 'fun goneAlpha(', 1)), 'Prefs 缺配置'),
    ('Prefs 半隐藏被摘', lambda d: d.__setitem__('prefs', d['prefs'].replace('KEY_OVERLAY_EDGE_HIDE', 'KEY_GONE')), 'Prefs 缺配置'),
    ('范围夹取被摘', lambda d: d.__setitem__('prefs', d['prefs'].replace('coerceIn(0.3f, 1f)', '')), '配置范围夹取'),
    ('policy 不再读贴边配置', lambda d: d.__setitem__('policy', d['policy'].replace('Prefs.overlaySnap(c)', 'true', 1)), 'OverlayLayoutPolicy 缺'),
    ('policy 丢 ballPx', lambda d: d.__setitem__('policy', d['policy'].replace('fun ballPx(c: Context)', 'fun gone(', 1)), 'OverlayLayoutPolicy 缺'),
    ('进度球尺寸写死', lambda d: d.__setitem__('ov', d['ov'].replace('OverlayLayoutPolicy.ballPx(c)', '(RING_DP * c.resources.displayMetrics.density).toInt()', 1)), '进度球尺寸没读配置'),
    ('R345 基准锚被摘', lambda d: d.__setitem__('ov', d['ov'].replace('(RING_DP * c.resources.displayMetrics.density)', '', 1)), 'R345 基准锚'),
    ('进度球透明度校正被摘', lambda d: d.__setitem__('ov', d['ov'].replace('p.alpha = alphaNow', '', 1)), '进度球透明度没实时生效'),
    ('进度球拖动没接配置', lambda d: d.__setitem__('ov', d['ov'].replace('Prefs.overlaySnap(v.context)', 'true', 1)), '进度球拖动没接'),
    ('朗读球创建不带透明度', lambda d: d.__setitem__('service', d['service'].replace('alpha = Prefs.overlayAlpha(this@ClipBallService)', '', 1)), '朗读球创建时没带透明度'),
    ('设置页外观整块被摘', lambda d: d.__setitem__('settings', d['settings'].replace('悬浮窗外观（两枚球共用）', '', 1)), '设置页外观控件缺'),
    ('大小 setter 被摘', lambda d: d.__setitem__('settings', d['settings'].replace('setOverlaySizeDp(c, v)', '', 1)), '设置页外观控件缺'),
    ('半隐藏 setter 被摘', lambda d: d.__setitem__('settings', d['settings'].replace('setOverlayEdgeHide(c, nv)', '', 1)), '设置页外观控件缺'),
    ('外观里混入第三级入口', lambda d: d.__setitem__('settings', d['settings'].replace('Text("悬浮窗外观（两枚球共用）"', 'SettingsEntry(UiIcon.PALETTE, "外观", "") { }\n            Text("悬浮窗外观（两枚球共用）"', 1)), '第三级入口行'),
    ('UI 守恒基线被改回旧值', lambda d: d.__setitem__('baseline', _break_baseline(d['baseline'])), 'UI 守恒基线没跟着'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace('run: python3 scripts/r436_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r436_verify.py --selftest', 'python3 scripts/r436_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace('"r436_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R436', 'R000')), 'STATUS'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R436', 'R000')), '地图'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R436', 'R000')), '认知索引'),
]


def selftest():
    base = sources()
    errs = check(base)
    assert not errs, '基线自己就红了，先修：\n' + '\n'.join(errs)
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        ok = any(expect in g for g in got)
        print(('  OK   ' if ok else '  FAIL ') + name)
        if not ok:
            failed.append(name)
    print('R436 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R436 FAIL %d 项' % len(e))
        return 1
    print('R436 PASS · 上传归导出区 / 仓库预填可删改 / 两球并存 / 外观四项两球共用 / 老锚点守恒')
    return 0


if __name__ == '__main__':
    sys.exit(main())
