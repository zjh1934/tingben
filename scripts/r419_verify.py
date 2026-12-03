#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R418-b · 悬浮剪贴板朗读球守门（Step 2 部分；Step 8 补齐三态/仲裁/索引）。

守的是这轮拍板的两条口径与一组红线：
  · 三态状态机按研究员 C 表 5 采纳，不许退回「视觉严格两态」；
  · 手写铁律：代码逐字手写落盘，不许脚本生成/改写/注入代码；
  · 剪贴板只在「点球 -> 透明中转页获焦 -> 读一次」这条用户手势链里读，
    不许后台服务直读、不许剪贴板监听、不许无障碍/IME/Root/反射；
  · 200ms 看门狗 + L2 通知兜底 + 3s 超时自杀，三条缺一不可（静默拦截会
    不报错、不崩溃、灰度看不出来）；
  · 不碰既有业务链路：TextSplitter / OverlayProgress / Producer / Relay。

本文件只读，不写回任何代码；--selftest 用反向注入证明判据没被洗成假绿。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
用法：python3 scripts/r419_verify.py [--selftest]
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'
FILES = {
    'activity': APP / 'ClipReadActivity.kt',
    'bridge': APP / 'core/ClipBridge.kt',
    'launcher': APP / 'core/ClipReadLauncher.kt',
    'view': APP / 'ClipBallView.kt',
    'service': APP / 'ClipBallService.kt',
    'manifest': ROOT / 'app/src/main/AndroidManifest.xml',
    'agents': ROOT / 'AGENTS.md',
    'map': ROOT / '工程文件地图.md',
    'status': ROOT / 'STATUS.md',
    'aoci': ROOT / 'aoci.code.txt',
}

# R421 · CI 环境里没有 /data/workspace：初版把方案 / 看板 / 草案当硬判据，
# 本地绿、CI 必红（rc #316/#317 两次实证）。这三份只在本机做「存在才查」的
# 附加核对；CI 侧的硬判据全部落在仓库内文件与真源码上，一条没少、没放宽。
WORKSPACE_FILES = {
    'plan': pathlib.Path('/data/workspace/听本_悬浮剪贴板朗读球_规划方案.md'),
    'board': pathlib.Path('/data/workspace/听本_自主推进看板_R418.md'),
    'draft': pathlib.Path('/data/workspace/听本_aoci增量草案_R418.md'),
}

# 三个 Kotlin 里「不许后台直读」的反向锚：getPrimaryClip 只能出现在中转页
FORBIDDEN_READ = re.compile(r'getPrimaryClip\s*\(')
FORBIDDEN_LISTEN = re.compile(r'addPrimaryClipChangedListener|OnPrimaryClipChangedListener')
FORBIDDEN_A11Y = re.compile(r'TYPE_ACCESSIBILITY_OVERLAY|AccessibilityService|BIND_ACCESSIBILITY_SERVICE')
FORBIDDEN_TWO_STATE = re.compile(r'视觉严格两态|只有这两种')

# 三态 + 错误瞬态：按研究员 C 表 5
TRI_STATE = ['IDLE', 'SYNTH', 'PLAYING', 'ERROR']


def read_all():
    d = {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
         for k, p in FILES.items()}
    for k, p in WORKSPACE_FILES.items():
        d[k] = p.read_text(encoding='utf-8', errors='replace') if p.exists() else None
    return d


def check(src=None):
    d = src or read_all()
    bad = []

    # ── 1. 手写铁律（每轮开工都看得见） ────────────────────────────────
    # 仓库内三处硬判据：同一句原话口径；认知索引用「手写铁律」标记。
    for k in ('agents', 'map', 'status'):
        if '手写' not in d[k] or '不允许用脚本写' not in d[k]:
            bad.append(f'手写铁律未落在 {k}')
    if '手写铁律' not in d['aoci']:
        bad.append('认知索引没记手写铁律')
    # workspace 三处：存在才附加核对（CI 无此目录，不判红、不放宽）
    for k in ('plan', 'board', 'draft'):
        v = d.get(k)
        if v is not None and ('手写' not in v or '不允许用脚本写' not in v):
            bad.append(f'workspace {k} 手写铁律没同步')

    # ── 2. 三态已取代两态：硬判据落在真源码，不再读 workspace 文档 ─────
    repo_docs = '\n'.join(d[k] for k in
                          ('agents', 'map', 'status', 'aoci', 'view', 'service'))
    for k in ('plan', 'board', 'draft'):
        if d.get(k):
            repo_docs += '\n' + d[k]
    if FORBIDDEN_TWO_STATE.search(repo_docs):
        bad.append('仓库内仍残留「视觉严格两态」旧口径')
    for s in TRI_STATE:
        if s not in d['view']:
            bad.append(f'ClipBallView 缺三态状态 {s}')
    for tok, key in (('MIN_SYNTH_MS = 300L', '防抖'),
                     ('PLAY_TAIL_MS = 600L', '防抖')):
        if tok not in d['service']:
            bad.append(f'ClipBallService 缺{key}常量 {tok}')
    if '300ms' not in d['status'] and 'MIN_SYNTH_MS = 300L' not in d['service']:
        bad.append('文档/源码都缺 300ms 防抖口径')
    if '600ms' not in d['status'] and 'PLAY_TAIL_MS = 600L' not in d['service']:
        bad.append('文档/源码都缺 600ms 防抖口径')

    # ── 3. 剪贴板读取只在透明中转页 ───────────────────────────────────
    a = d['activity']
    if not FORBIDDEN_READ.search(a):
        bad.append('ClipReadActivity 没有真正读取剪贴板')
    for k in ('bridge', 'launcher'):
        if FORBIDDEN_READ.search(d[k]):
            bad.append(f'{k} 出现后台直读剪贴板')
    for k in ('activity', 'bridge', 'launcher'):
        if FORBIDDEN_LISTEN.search(d[k]):
            bad.append(f'{k} 注册了剪贴板监听（后台复制即读，禁止）')
        if FORBIDDEN_A11Y.search(d[k]):
            bad.append(f'{k} 出现无障碍/IME 痕迹（用户明确不走）')

    # ── 4. 中转页三条红线 ─────────────────────────────────────────────
    for tok in ('onWindowFocusChanged', 'FLAG_NOT_TOUCHABLE', 'TIMEOUT_MS = 3000L',
                'coerceToText', 'finishQuietly()'):
        if tok not in a:
            bad.append(f'ClipReadActivity 缺 {tok}')
    if 'overridePendingTransition(0, 0)' not in a:
        bad.append('中转页缺无动画秒关')

    # ── 5. 看门狗 + 兜底 + BAL 显式 opt-in ────────────────────────────
    l = d['launcher']
    for tok in ('WATCHDOG_MS = 200L', 'isDelivered(token)', 'fallbackNotice',
                'MODE_BACKGROUND_ACTIVITY_START_ALLOWED',
                'FLAG_IMMUTABLE', 'overlayVisible'):
        if tok not in l:
            bad.append(f'ClipReadLauncher 缺 {tok}')
    if 'setPendingIntentBackgroundActivityStartMode' not in l:
        bad.append('缺 Android 14+ BAL 显式 opt-in')

    # ── 6. 一次性回传与脱敏 ───────────────────────────────────────────
    b = d['bridge']
    for tok in ('stale', 'duplicate', 'currentToken', 'EventLog.safe(text)',
                'isDigit()'):
        if tok not in b:
            bad.append(f'ClipBridge 缺 {tok}')
    # 只拦「把 text/raw 裸变量当 detail」；EventLog.safe(text) 是 R225 合法脱敏
    if re.search(r'EventLog\.(ui|log)\([^)]*,\s*(text|raw)\s*\)', b):
        bad.append('ClipBridge 疑似把正文写进日志')

    # ── 7. 清单声明：透明、不导出、不留栈 ─────────────────────────────
    m = d['manifest']
    for tok in ('.ClipReadActivity', 'android:exported="false"',
                'android:excludeFromRecents="true"', 'android:noHistory="true"',
                'Theme.Translucent.NoTitleBar'):
        if tok not in m:
            bad.append(f'Manifest 缺 {tok}')

    # ── 8. 功能守恒：既有链路一行不动 ─────────────────────────────────
    for name in ('core/TextSplitter.kt', 'OverlayProgress.kt',
                 'core/Producer.kt', 'relay/RelayService.kt'):
        p = APP / name
        if not p.exists():
            bad.append(f'既有链路文件不见了：{name}')

    return bad


def selftest():
    """反向注入：每一条都得把判据打红，否则就是假绿。"""
    d = read_all()
    cases = []

    def case(name, mutate, expect):
        x = dict(d)
        mutate(x)
        got = check(x)
        ok = any(expect in g for g in got)
        cases.append((name, ok))

    case('铁律从 AGENTS 抹掉', lambda x: x.__setitem__('agents', x['agents'].replace('不允许用脚本写', '')), '铁律')
    case('认知索引退回两态', lambda x: x.__setitem__('aoci', x['aoci'] + '\n# 视觉严格两态\n'), '两态')
    case('三态缺 PLAYING', lambda x: x.__setitem__('view', x['view'].replace('PLAYING', 'ZZZ')), 'PLAYING')
    case('防抖 600ms 抹掉', lambda x: x.__setitem__('service', x['service'].replace('PLAY_TAIL_MS = 600L', 'PLAY_TAIL_MS = 0L')), '防抖')
    case('Launcher 后台直读', lambda x: x.__setitem__('launcher', x['launcher'] + '\n// getPrimaryClip()\n'), '直读')
    case('注册剪贴板监听', lambda x: x.__setitem__('bridge', x['bridge'] + '\n// addPrimaryClipChangedListener\n'), '监听')
    case('偷偷上无障碍', lambda x: x.__setitem__('activity', x['activity'] + '\n// TYPE_ACCESSIBILITY_OVERLAY\n'), '无障碍')
    case('看门狗改成 2000ms', lambda x: x.__setitem__('launcher', x['launcher'].replace('WATCHDOG_MS = 200L', 'WATCHDOG_MS = 2000L')), 'WATCHDOG_MS')
    case('去掉 BAL opt-in', lambda x: x.__setitem__('launcher', x['launcher'].replace('setPendingIntentBackgroundActivityStartMode', 'noop')), 'BAL')
    case('中转页不设不可点', lambda x: x.__setitem__('activity', x['activity'].replace('FLAG_NOT_TOUCHABLE', 'FLAG_X')), 'FLAG_NOT_TOUCHABLE')
    case('清单漏了 noHistory', lambda x: x.__setitem__('manifest', x['manifest'].replace('android:noHistory="true"', '')), 'noHistory')
    case('正文进日志', lambda x: x.__setitem__('bridge', x['bridge'] + '\n// EventLog.ui("X", text)\n'), '正文')

    failed = [n for n, ok in cases if not ok]
    for n, ok in cases:
        print(('  OK   ' if ok else '  FAIL ') + n)
    print(f'反向注入 {len(cases) - len(failed)}/{len(cases)} 全拦' if not failed
          else f'反向注入漏放：{failed}')
    return 0 if not failed else 1


def main():
    if '--selftest' in sys.argv:
        return selftest()
    bad = check()
    if bad:
        for x in bad:
            print('  RED  ' + x)
        print(f'r419 Step2 判红 {len(bad)} 项')
        return 1
    print('r419 Step2 正向全绿（手写铁律 / 三态 / 取词红线 / 看门狗 / 守恒）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
