#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R443 · 两张真机截图「看截图找问题」落地守门（只读、不改 Kotlin）。

用户 2026-12-06 01:34 贴回两张目录页截图（CMP_20261206013400301.jpeg /
CMP_20261206013400801.jpeg），时间晚于 1.1.80 发版但**截图里看不到版本号**，
所以「用户装的是 1.1.80」只作推测待验，不进结论。

截图实证（逐块放大核对过）：
  · 顶部「正在制作第 6 章 · 已做 271/26678 段」；
  · 章列表第 3/4 章「已完成」、第 5 章「本次待做 · 待拼 61 段」、
    第 6 章「制作中」；
  · 回看第 5 章网格「第 5 章 · 已生成 61/82 段 · 正在往下做」，
    1~61 绿、62~82 灰，收尾条「61 段就绪 · 拼接并转码」；
  · 展开第 6 章网格「第 6 章 · 已生成 0/33 段」，格子 1 蓝圈转圈；
  · 右侧两个白色圆球（1% / 0%）垂直叠成 8 字，压住最右一列段号；
  · 右下红色半圆球是朗读球贴边半隐藏形态，不在网格区、不挡段号。

本轮三处**零判定链改动**：
  ① `SegGridHead` 加 `isLive`，只有当前制作章才写「正在往下做」，
     回看章写「这章待续做」。旧实现只接全局 `bookRunning`，与顶部
     「正在制作第 N 章」长期打架（代码可证 + 截图实证）。
  ② `OverlayProgress.update` 新建窗口时让初始落点也读
     `Prefs.overlaySnap / overlayEdgeHide / overlaySizeDp`，走
     `OverlayLayoutPolicy`。R436 只把设置接到「松手拖动」与「新建尺寸」，
     漏了初始落点——开了半隐藏不拖一下球也不生效，两球就压在段号上。
     `lp()` 本体与 R313/R345 默认落点一字不动。
  ③ 新增只读 `CHAPTER_MAKING_TRACE`：把 `makingChapter` 的逐章判定
     （磁盘固化态 / 内存逐章表 / 最靠前未固化章 / 选中章）写进日志。
     截图里「第 5 章 61/82 没做完却在第 6 章转圈」是用户反复说的跳章，
     但钉死是哪一章被判 1f 需要逐章真值，日志里没有；**不猜着改**。

**明确没动**：`makingChapter` 算法、`busyHere`、`covered` / `skip` /
`chapterSealed` / `halted` / `restoredDone` 主循环判定链、R440 开局诊断、
R441 续跑目标与对账、`lp()` 默认位置、R436 拖动链。

**能力边界**：纯内存复刻的是网格头文案判定与初始落点坐标，不是 Kotlin
运行时行为；它证明判据不漏放，不证明用户那台机器上跳章的根因。
--selftest 用源码注入 + 隔离 exec 行为探针证明判据不被同名锚顶替成假绿。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'hub': APP / 'ChapterHub.kt',
    'ov': APP / 'OverlayProgress.kt',
    'policy': APP / 'OverlayLayoutPolicy.kt',
    'producer': APP / 'core/Producer.kt',
    'r440': ROOT / 'scripts/r440_verify.py',
    'r441': ROOT / 'scripts/r441_verify.py',
    'r436': ROOT / 'scripts/r436_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# 截图实证常量（只读证据，不作代码判据）
EVIDENCE = {
    'screenshots': ('CMP_20261206013400301.jpeg', 'CMP_20261206013400801.jpeg'),
    'captured_at': '2026-12-06 01:34',
    'version_visible': False,          # 截图里看不到版本号，不假定 1.1.80
    'top_making_chapter': 6,
    'top_done': 271,
    'ch5_done': 61, 'ch5_total': 82, 'ch5_pending': 21,
    'ch5_peek_hint': '待拼 61 段',
    'ch6_done': 0, 'ch6_total': 33,
    'ch3_ch4': '已完成',
    'overlay_rings': ('1%', '0%'),
    'red_ball': '朗读球贴边半隐藏，不挡段号',
}


# ── 纯内存复刻 ① 网格头文案判定 ────────────────────────────────────────
def grid_head_status(space_full, running, is_live, redoing):
    """复刻 SegGridHead 的 when 链：顺序一个字不能换。"""
    if space_full:
        return '空间不足'
    if not running:
        return '已暂停 · 等续做'
    if not is_live:
        return '这章待续做'
    if redoing > 0:
        return '重做中 %d 段' % redoing
    return '正在往下做'


# ── 纯内存复刻 ② 悬浮球初始落点 ────────────────────────────────────────
def initial_x(snap, edge_hide, ball, w, pad, base_x):
    """复刻 update() 新建窗口时对 lp().x 的覆盖。

    base_x 是 lp() 本体给的旧落点；吸附关时原样保留（R313 行为不变）。
    """
    if not snap:
        return base_x
    if edge_hide:
        return w - ball // 3
    return max(0, w - ball - pad)


def clamp_y(y, ball, top, bottom, h):
    """复刻 OverlayLayoutPolicy.clampY 的夹取口径。"""
    lo = top
    hi = max(lo, h - bottom - ball)
    return min(max(y, lo), hi)


CASES = [
    ('制作中·当前章', (False, True, True, 0), '正在往下做'),
    ('制作中·回看章（截图 A）', (False, True, False, 0), '这章待续做'),
    ('制作中·当前章有重做', (False, True, True, 3), '重做中 3 段'),
    ('制作中·回看章有重做', (False, True, False, 3), '这章待续做'),
    ('暂停态', (False, False, True, 0), '已暂停 · 等续做'),
    ('空间不足优先', (True, True, True, 0), '空间不足'),
    ('默认吸附·不半隐藏', (True, False, 160, 1080, 48, 872), 872),
    ('吸附+半隐藏', (True, True, 160, 1080, 48, 872), 1027),
    ('吸附关保留旧落点', (False, True, 160, 1080, 48, 872), 872),
    ('改大球后仍贴右', (True, False, 240, 1080, 48, 872), 792),
    ('clampY 不进手势条', (1280, 160, 120, 160, 3200), 1280),
    ('clampY 夹到安全区底', (3100, 160, 120, 160, 3200), 2880),
]


def run_cases(cases=CASES):
    bad = []
    for name, args, want in cases[:6]:
        got = grid_head_status(*args)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    for name, args, want in cases[6:10]:
        got = initial_x(*args)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    for name, args, want in cases[10:]:
        got = clamp_y(*args)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    # 证据常量自洽（只读核对，不拿截图当代码判据）
    if EVIDENCE['ch5_total'] - EVIDENCE['ch5_done'] != EVIDENCE['ch5_pending']:
        bad.append('证据常量：82-61 应等于待生成 21 段')
    if EVIDENCE['ch5_pending'] <= 0 or EVIDENCE['ch6_done'] != 0:
        bad.append('证据常量：第 5 章应剩 21 段、第 6 章应 0/33')
    if EVIDENCE['version_visible']:
        bad.append('证据常量：截图里看不到版本号，不许假定 1.1.80')
    return bad


def probe_self(text):
    """隔离 exec 注入后源码，用行为证明复刻口径没被同名锚顶替成假绿。"""
    ns = {'__name__': 'r443_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r443_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    g, x, rc = ns.get('grid_head_status'), ns.get('initial_x'), ns.get('run_cases')
    if g is None or x is None or rc is None:
        return ['复刻行为探针: grid_head_status / initial_x / run_cases 被摘']
    for args, want in [((False, True, True, 0), '正在往下做'),
                       ((False, True, False, 0), '这章待续做'),
                       ((False, False, True, 0), '已暂停 · 等续做'),
                       ((True, True, True, 0), '空间不足')]:
        try:
            got = g(*args)
        except Exception as ex:
            got = 'EXC:' + type(ex).__name__
        if got != want:
            bad.append('复刻行为探针: grid_head_status%s 得 %s 期望 %s' % (args, got, want))
    if x(True, True, 160, 1080, 48, 872) != 1027 or \
       x(False, True, 160, 1080, 48, 872) != 872:
        bad.append('复刻行为探针: initial_x 口径错')
    try:
        r = rc()
        if r:
            bad.append('复刻行为探针: 注入后用例红 ' + r[0][:56])
    except Exception as ex:
        bad.append('复刻行为探针: run_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    h, ov, p = s['hub'], s['ov'], s['producer']

    # ① 网格头 isLive
    for tok in ('isLive: Boolean,',
                'else if (!isLive) "这章待续做"',
                'isLive = bookRunning && r.index == liveChapter',
                'else if (!running) "已暂停 · 等续做"',
                'else if (redoing > 0) "重做中 $redoing 段" else "正在往下做",',
                'Text(if (spaceFull) "空间不足"'):
        if tok not in h:
            e.append('网格头 isLive 修复被削: ' + tok[:58])
    # 参数必须在 SegGridHead 签名窗口里，别让别处同名串顶替
    a0 = h.find('private fun SegGridHead(')
    a1 = h.find(') {', a0)
    if a0 < 0 or a1 < 0 or 'isLive: Boolean' not in h[a0:a1]:
        e.append('isLive 不在 SegGridHead 签名里')

    # ② CHAPTER_MAKING_TRACE 只读诊断
    for tok in ('LaunchedEffect(book.id, bookRunning, makingChapter) {',
                'if (!bookRunning) return@LaunchedEffect',
                '"CHAPTER_MAKING_TRACE"',
                'val snap = st.chapterProgress',
                'val scope = task?.takeIf { it.bookId == book.id }?.only',
                'val firstUnmerged = ui.firstOrNull {',
                'val firstLabel = firstUnmerged?.let { (it + 1).toString() } ?: "-"',
                '"选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near"',
                '"ch${r.index + 1}:d$disk/l$live"',
                'fields = mapOf("src" to "ui")'):
        if tok not in h:
            e.append('makingChapter 诊断被削: ' + tok[:58])
    if 'EventLog.Level.TRACE' not in h[h.find('"CHAPTER_MAKING_TRACE"'):h.find('"CHAPTER_MAKING_TRACE"') + 400]:
        e.append('CHAPTER_MAKING_TRACE 应是 TRACE')

    # ③ 悬浮球初始落点读设置
    for tok in ('val ball = OverlayLayoutPolicy.ballPx(app)',
                'if (Prefs.overlaySnap(app)) {',
                'OverlayLayoutPolicy.edgeX(',
                'app, false, ball, Prefs.overlayEdgeHide(app))',
                'y = OverlayLayoutPolicy.clampY(app, y, ball)',
                'val params = lp().apply {',
                'alpha = alphaNow'):
        if tok not in ov:
            e.append('初始落点修复被削: ' + tok[:58])
    if 'private fun lp(): WindowManager.LayoutParams =' not in ov:
        e.append('lp() 本体被改（R313/R345 默认落点必须原样）')
    if 'y = (dm.heightPixels * 0.40f).toInt()' not in ov:
        e.append('R401 初始落点被改')
    if 'val (w, _) = screen(c)' not in s['policy'] or \
       'fun edgeX(c: Context, left: Boolean, ballPx: Int, edgeHide: Boolean)' not in s['policy']:
        e.append('OverlayLayoutPolicy 被削（R436 共用收口）')

    # ④ 判定链与前三轮零改动
    for tok in ('val diskDone = r.audio != null || r.playable',
                'for ((k, v) in merged) if (v < 1f && k < idx) idx = k',
                'val busyHere = (bookRunning && r.index == liveChapter)',
                'val liveChapter: Int? = if (bookRunning) makingChapter else null'):
        if tok not in h:
            e.append('目录页判定链被削: ' + tok[:58])
    for tok in ('val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress',
                'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
                '"CHAPTER_COVERED_STATE"',
                '"RESUME_TARGET"'):
        if tok not in p:
            e.append('Producer 判定链 / R440 / R441 被削: ' + tok[:58])
    for tok in ('def verdict(segments, planned):', '不是 Kotlin 运行时行为'):
        if tok not in s['r440']:
            e.append('r440 判据被改: ' + tok[:50])
    for tok in ('def scan(flags):', 'def resume_message(restored, total, seg1, ch1):'):
        if tok not in s['r441']:
            e.append('r441 判据被改: ' + tok[:50])
    if 'R436 PASS' not in s['r436'] and '外观四项两球共用' not in s['r436']:
        e.append('r436 守门本身被改')

    # ⑤ 本脚本自身口径
    for tok in ('def grid_head_status(space_full, running, is_live, redoing):',
                'def initial_x(snap, edge_hide, ball, w, pad, base_x):',
                'def clamp_y(y, ball, top, bottom, h):',
                'def run_cases(cases=CASES):', 'def probe_self(text):',
                '不是 Kotlin 运行时行为'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in run_cases())

    # ⑥ 挂载与登记
    if not re.search(r'run: python3 scripts/r443_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r443')
    if 'python3 scripts/r443_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r443')
    if '"r443_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r443')
    for k in ('status', 'map', 'code'):
        if 'R443' not in s[k]:
            e.append(k + ' 没登记 R443')
    return e


BAD = [
    ('isLive 参数被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'isLive: Boolean,', '')), '网格头 isLive 修复被削'),
    ('isLive 签名整块被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'isLive: Boolean', '')), 'isLive 不在 SegGridHead 签名里'),
    ('回看章文案回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        'else if (!isLive) "这章待续做"', '')), '网格头 isLive 修复被削'),
    ('回看章仍写正在往下做', lambda d: d.__setitem__('hub', d['hub'].replace(
        'else if (!isLive) "这章待续做"', 'else if (!isLive) "正在往下做"')), '网格头 isLive 修复被削'),
    ('调用点不传 isLive', lambda d: d.__setitem__('hub', d['hub'].replace(
        'isLive = bookRunning && r.index == liveChapter', '')), '网格头 isLive 修复被削'),
    ('isLive 放宽成恒真', lambda d: d.__setitem__('hub', d['hub'].replace(
        'isLive = bookRunning && r.index == liveChapter', 'isLive = true')), '网格头 isLive 修复被削'),
    ('暂停态分支被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'else if (!running) "已暂停 · 等续做"', '')), '网格头 isLive 修复被削'),
    ('诊断整块被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"CHAPTER_MAKING_TRACE"', '')), 'makingChapter 诊断被削'),
    ('诊断丢逐章比例', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"ch${r.index + 1}:d$disk/l$live"', '"ch"')), 'makingChapter 诊断被削'),
    ('诊断丢最靠前未固化章', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near"', '"选中="')), 'makingChapter 诊断被削'),
    ('诊断丢逐章 near', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near"',
        '"选中第 ${makingChapter + 1} 章"')), 'makingChapter 诊断被削'),
    ('firstLabel 被写死', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val firstLabel = firstUnmerged?.let { (it + 1).toString() } ?: "-"',
        'val firstLabel = "-"')), 'makingChapter 诊断被削'),
    ('诊断丢 scope 同口径', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val scope = task?.takeIf { it.bookId == book.id }?.only', 'val scope = null')), 'makingChapter 诊断被削'),
    ('诊断只在非制作时写', lambda d: d.__setitem__('hub', d['hub'].replace(
        'if (!bookRunning) return@LaunchedEffect', 'if (bookRunning) return@LaunchedEffect')), 'makingChapter 诊断被削'),
    ('makingChapter 算法被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'for ((k, v) in merged) if (v < 1f && k < idx) idx = k',
        'for ((k, v) in merged) if (v < 1f && k > idx) idx = k')), '目录页判定链被削'),
    ('diskDone 被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val diskDone = r.audio != null || r.playable', 'val diskDone = false')), '目录页判定链被削'),
    ('busyHere 被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val busyHere = (bookRunning && r.index == liveChapter)', 'val busyHere = bookRunning')), '目录页判定链被削'),
    ('初始落点不读半隐藏', lambda d: d.__setitem__('ov', d['ov'].replace(
        'app, false, ball, Prefs.overlayEdgeHide(app))', 'app, false, ball, false)')), '初始落点修复被削'),
    ('初始落点不读吸附', lambda d: d.__setitem__('ov', d['ov'].replace(
        'if (Prefs.overlaySnap(app)) {', 'if (false) {')), '初始落点修复被削'),
    ('初始落点不读尺寸', lambda d: d.__setitem__('ov', d['ov'].replace(
        'val ball = OverlayLayoutPolicy.ballPx(app)', 'val ball = 160')), '初始落点修复被削'),
    ('初始落点不夹 y', lambda d: d.__setitem__('ov', d['ov'].replace(
        'y = OverlayLayoutPolicy.clampY(app, y, ball)', '')), '初始落点修复被削'),
    ('lp() 本体被改', lambda d: d.__setitem__('ov', d['ov'].replace(
        'private fun lp(): WindowManager.LayoutParams =', 'private fun lp(c: Context): WindowManager.LayoutParams =')), 'lp() 本体被改'),
    ('R401 默认 y 被改', lambda d: d.__setitem__('ov', d['ov'].replace(
        'y = (dm.heightPixels * 0.40f).toInt()', 'y = (dm.heightPixels * 0.25f).toInt()')), 'R401 初始落点被改'),
    ('policy.edgeX 被摘', lambda d: d.__setitem__('policy', d['policy'].replace(
        'fun edgeX(c: Context, left: Boolean, ballPx: Int, edgeHide: Boolean)', 'fun gone(')), 'OverlayLayoutPolicy 被削'),
    ('主循环 covered 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already && !redoSeg')), 'Producer 判定链'),
    ('R440 开局诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_STATE"', '')), 'Producer 判定链'),
    ('R441 对账被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"RESUME_TARGET"', '')), 'Producer 判定链'),
    ('复刻网格头改错', lambda d: d.__setitem__('self', d['self'].replace(
        "    if not is_live:\n        return '这章待续做'", "    if not is_live:\n        return '正在往下做'")), '复刻行为探针'),
    ('复刻落点改错', lambda d: d.__setitem__('self', d['self'].replace(
        '        return w - ball // 3', '        return w - ball')), '复刻行为探针'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时行为', '完全等价于真机')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r443_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r443_verify.py --selftest', 'python3 scripts/r443_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r443_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R443', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R443', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R443', 'R000')), 'code'),
]


def case_mutations():
    out = []
    for i, (name, args, want) in enumerate(CASES):
        broken = list(CASES)
        broken[i] = (name, args, (want + 1) if isinstance(want, int) else 'BROKEN')
        out.append(('用例期望被改: ' + name, broken))
    return out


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
    for name, cases in case_mutations():
        ok = bool(run_cases(cases))
        print(('  OK   ' if ok else '  FAIL ') + name)
        if not ok:
            failed.append(name)
    total = len(BAD) + len(case_mutations())
    print('R443 反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R443 FAIL %d 项' % len(e))
        return 1
    print('R443 PASS · 回看章不再写「正在往下做」/ 悬浮球初始落点读贴边半隐藏 / '
          'CHAPTER_MAKING_TRACE 留逐章判定 / 主循环判定链零改动 / 逻辑用例 %d 组全绿' % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
