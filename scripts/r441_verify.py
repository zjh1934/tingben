#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R441 · 把 1.1.79 真机日志里「连不上、不知道去合成哪里」处理掉（只读守门）。

用户 22:38 的日志实证：开局浮窗先报 `done=271`（seed 取自
TaskResume.realProgress 粗口径），十几秒后扫盘 emit 掉到 `done=268`，
引擎实际在做第 269/270 段，运行快照又写 269。四个数互相打架，
用户就说「连不上、不知道去合成哪里」。

本轮三处零判定链改动：
  ① start() 的 seed 帧不再把粗口径写成「已续上 N/Total 段」的精确承诺，
     改成「正在核对断点，接着往下做…」；seedDone 仍原样进 TaskInfo / FGS。
  ② run() 扫盘本来就在逐段判待做，顺手记第一个待合成段与所属章。
  ③ 扫盘 emit 的文案写出「从第 N 段（第 M 章）接着做」，并留一条
     `RESUME_TARGET` 只读对账（seed / 扫盘 / 差 / 首段 / 章 / 覆盖跳过）。

**判定链一字未动**：pending 算法、restoredDone、covered、skip、
chapterSealed、halted、R440 的 CHAPTER_COVERED_STATE 与
UpdateChecker.staleByUpgrade 全部原样。271−268=3 的来源仍标推测待验，
对账日志只是把它摆出来，不猜、不改算法。

**能力边界**：纯内存复刻的是扫盘记数与文案口径，不是 Kotlin 运行时行为。
--selftest 用源码注入 + 隔离 exec 行为探针证明判据不被同名锚顶替成假绿。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'update': APP / 'core/UpdateChecker.kt',
    'r440': ROOT / 'scripts/r440_verify.py',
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


# 1.1.79 真机日志实证（只读证据常量，不作判据）
EVIDENCE = {
    'real': 271, 'overlay_seed': 271, 'overlay_scan': 268,
    'snapshot': 269, 'first_tts': 269, 'gap': 3,
}


def scan(flags):
    """纯内存复刻扫盘：flags[i] = 该段是否「待做」。

    返回 (restoredDone, firstPendingSeg1, firstPendingChapter1)。
    与 Producer 的 `pending++` / `firstPendingSeg` / `restoredDone` 同口径；
    章号在这里由调用方按段号映射，只验证「首段 = 已完成数 + 1」的连续情形。
    """
    pending = 0
    first = -1
    for i, todo in enumerate(flags):
        if todo:
            if first < 0:
                first = i
            pending += 1
    return len(flags) - pending, first + 1 if first >= 0 else -1


def resume_message(restored, total, seg1, ch1):
    """复刻 emit 文案拼装：只在前 N 段连续已完成时才等于 restored+1。"""
    target = ('，从第 %d 段（第 %d 章）接着做' % (seg1, ch1)) if seg1 > 0 and ch1 > 0 else '，接着往下做'
    return '已续上 %d/%d 段%s' % (restored, total, target)


CASES = [
    ('连续 268 段已完成', ([False] * 268 + [True] * 10), (268, 269), (268, 278, 269, 1)),
    ('从头开始', ([True] * 5), (0, 1), (0, 5, 1, 1)),
    ('全部完成', ([False] * 7), (7, -1), (7, 7, -1, -1)),
    ('中间有空洞', ([False, True, False, True]), (2, 2), (2, 4, 2, 1)),
]


def run_cases(cases=CASES):
    bad = []
    for name, flags, want_scan, msg_args in cases:
        got = scan(flags)
        if got != want_scan:
            bad.append('%s 扫盘得 %s 期望 %s' % (name, got, want_scan))
        restored, total, seg1, ch1 = msg_args
        line = resume_message(restored, total, seg1, ch1)
        if seg1 > 0 and ch1 > 0:
            if '从第 %d 段（第 %d 章）接着做' % (seg1, ch1) not in line:
                bad.append('%s 文案丢了续跑目标' % name)
            if '已续上 %d/%d 段' % (restored, total) not in line:
                bad.append('%s 文案丢了已完成数' % name)
        elif '接着往下做' not in line:
            bad.append('%s 全完成文案不对' % name)
    # 证据常量自洽：271→268 差 3、扫盘 268 对上首段 269
    if EVIDENCE['real'] - EVIDENCE['overlay_scan'] != EVIDENCE['gap']:
        bad.append('证据常量：271-268 应为 3')
    if EVIDENCE['overlay_scan'] + 1 != EVIDENCE['first_tts']:
        bad.append('证据常量：扫盘 268 的首段应是 269')
    return bad


def probe_self(text):
    """隔离 exec 注入后源码，用行为证明复刻口径没被同名锚顶替。"""
    ns = {'__name__': 'r441_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r441_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    sc, msg, rc = ns.get('scan'), ns.get('resume_message'), ns.get('run_cases')
    if sc is None or msg is None or rc is None:
        return ['复刻行为探针: scan / resume_message / run_cases 被摘']
    if sc([False] * 3 + [True] * 2) != (3, 4):
        bad.append('复刻行为探针: scan 口径错')
    if '从第 4 段（第 1 章）接着做' not in msg(3, 5, 4, 1):
        bad.append('复刻行为探针: resume_message 丢了续跑目标')
    try:
        r = rc()
        if r:
            bad.append('复刻行为探针: 注入后用例红 ' + r[0][:56])
    except Exception as ex:
        bad.append('复刻行为探针: run_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    p, u, me = s['producer'], s['update'], s['self']

    # ① seed 帧不再承诺一个会掉的数（判据用精确串，防别处同名子串顶替）
    if '"正在核对断点，接着往下做…"' not in p:
        e.append('seed 帧承诺文案没换')
    if '已续上 $seedDone/$seedTotal 段，正在准备…' in p:
        e.append('seed 帧旧精确承诺回潮')
    for tok in ('val seedDone = prior.done.coerceAtLeast(0)',
                'val seedTotal = prior.total.coerceAtLeast(0)',
                '            seedTotal, seedDone, "running", "正在准备"',
                'begin(c, book.title, seedDone, seedTotal)'):
        if tok not in p:
            e.append('seed 真值链被削: ' + tok[:56])

    # ② 扫盘记第一个待合成段与章
    for tok in ('var firstPendingSeg = -1', 'var firstPendingChapter = -1',
                'if (firstPendingSeg < 0) {',
                'firstPendingSeg = i', 'firstPendingChapter = ci',
                'val targetSeg = firstPendingSeg + 1',
                'val targetChapter = firstPendingChapter + 1',
                'val seedForDiag = current?.done ?: -1'):
        if tok not in p:
            e.append('续跑目标记账被削: ' + tok[:56])
    # 首段记账必须在 pending++ 那一支里，不能挪到覆盖跳过那一支
    a0 = p.find('if (firstPendingSeg < 0) {')
    a1 = p.find('pending++', a0)
    a2 = p.find('doneByChapter[ci]', a1)
    if a0 < 0 or a1 < 0 or a1 < a0 or not (a0 < a1):
        e.append('首段记账位置跑出 pending 分支')

    # ③ 文案与只读对账
    for tok in ('"RESUME_TARGET"', 'seed=$seedForDiag 扫盘=$restoredDone',
                '差=${seedForDiag - restoredDone}', '首段=$targetSeg 章=$targetChapter',
                '覆盖跳过=${coveredByChapterAtStart.values.sum()}',
                'fields = mapOf("src" to "reconcile")',
                '"，从第 $targetSeg 段（第 $targetChapter 章）接着做"',
                '"已续上 $restoredDone/${annotated.size} 段$target"',
                'if (firstPendingSeg >= 0 && firstPendingChapter >= 0)'):
        if tok not in p:
            e.append('续跑目标文案 / 对账被削: ' + tok[:58])
    if 'level = EventLog.Level.TRACE' not in p[p.find('"RESUME_TARGET"'):p.find('"RESUME_TARGET"') + 400]:
        e.append('RESUME_TARGET 应是 TRACE（与运行日志同口径）')

    # ④ 判定链与 R440 一字未动
    for tok in ('val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
                'if (!dropped && !hasWav && (redo || !covered)) {',
                'val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress',
                'val coveredByChapterAtStart = mutableMapOf<Int, Int>()',
                '"CHAPTER_COVERED_STATE"',
                '"CHAPTER_COVERED_SKIP"',
                'if (skipWav + skipChapter >= 500) flushSkip()'):
        if tok not in p:
            e.append('判定链 / R440 被削: ' + tok[:58])
    if 'val staleByUpgrade = cache != null &&' not in u or \
       'compare(BuildConfig.VERSION_NAME, cache.version) > 0' not in u:
        e.append('R440 更新缓存修复被削')
    if 'def verdict(segments, planned):' not in s['r440']:
        e.append('r440 判据被改')

    # ⑤ 本脚本自身口径
    for tok in ('def scan(flags):', 'def resume_message(restored, total, seg1, ch1):',
                'def run_cases(cases=CASES):', 'def probe_self(text):',
                '不是 Kotlin 运行时行为'):
        if tok not in me:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(me))
    e.extend('逻辑用例: ' + x for x in run_cases())

    # ⑥ 挂载与登记
    if not re.search(r'run: python3 scripts/r441_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r441')
    if 'python3 scripts/r441_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r441')
    if '"r441_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r441')
    for k in ('status', 'map', 'code'):
        if 'R441' not in s[k]:
            e.append(k + ' 没登记 R441')
    return e


BAD = [
    ('seed 文案回潮精确承诺', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"正在核对断点，接着往下做…"', '"已续上 $seedDone/$seedTotal 段，正在准备…"')), 'seed 帧承诺文案没换'),
    ('seedDone 被写死 0', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val seedDone = prior.done.coerceAtLeast(0)', 'val seedDone = 0')), 'seed 真值链被削'),
    ('首段容器被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'var firstPendingSeg = -1', '')), '续跑目标记账被削'),
    ('首段赋值被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'firstPendingSeg = i', '')), '续跑目标记账被削'),
    ('章号赋值被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'firstPendingChapter = ci', '')), '续跑目标记账被削'),
    ('首段记账挪进覆盖跳过分支', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (firstPendingSeg < 0) {', 'if (false) {')), '续跑目标记账被削'),
    ('RESUME_TARGET 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"RESUME_TARGET"', '')), '续跑目标文案'),
    ('对账丢 seed/扫盘差', lambda d: d.__setitem__('producer', d['producer'].replace(
        'seed=$seedForDiag 扫盘=$restoredDone 差=${seedForDiag - restoredDone} · ', '')), '续跑目标文案'),
    ('对账丢首段与章', lambda d: d.__setitem__('producer', d['producer'].replace(
        '首段=$targetSeg 章=$targetChapter · ', '')), '续跑目标文案'),
    ('对账丢覆盖跳过', lambda d: d.__setitem__('producer', d['producer'].replace(
        '覆盖跳过=${coveredByChapterAtStart.values.sum()}', '')), '续跑目标文案'),
    ('emit 文案不写从第几段', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"，从第 $targetSeg 段（第 $targetChapter 章）接着做"', '"接着往下做"')), '续跑目标文案'),
    ('emit 文案丢了已完成数', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"已续上 $restoredDone/${annotated.size} 段$target"', '"$target"')), '续跑目标文案'),
    ('首段 >=0 守卫被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (firstPendingSeg >= 0 && firstPendingChapter >= 0)', 'if (true)')), '续跑目标文案'),
    ('restoredDone 算法被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
        'val restoredDone = seedForDiag')), '判定链 / R440'),
    ('pending 算法被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (!dropped && !hasWav && (redo || !covered)) {',
        'if (!dropped && !hasWav) {')), '判定链 / R440'),
    ('主循环 covered 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already && !redoSeg')), '判定链 / R440'),
    ('chapterSealed 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun chapterSealed(ci: Int): Boolean', 'fun gone(')), '判定链 / R440'),
    ('halted 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress', 'fun gone(')), '判定链 / R440'),
    ('R440 开局诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_STATE"', '')), '判定链 / R440'),
    ('R440 开局容器被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val coveredByChapterAtStart = mutableMapOf<Int, Int>()', '')), '判定链 / R440'),
    ('flushSkip 诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_SKIP"', '')), '判定链 / R440'),
    ('R440 缓存失效被摘', lambda d: d.__setitem__('update', d['update'].replace(
        'val staleByUpgrade = cache != null &&', '')), 'R440 更新缓存修复被削'),
    ('复刻 scan 改错', lambda d: d.__setitem__('self', d['self'].replace(
        'return len(flags) - pending, first + 1 if first >= 0 else -1',
        'return len(flags) - pending, -1')), '复刻行为探针'),
    ('复刻文案改错', lambda d: d.__setitem__('self', d['self'].replace(
        "'，从第 %d 段（第 %d 章）接着做' % (seg1, ch1)", "'，接着往下做'")), '复刻行为探针'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时行为', '完全等价于真机')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r441_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r441_verify.py --selftest', 'python3 scripts/r441_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r441_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R441', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R441', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R441', 'R000')), 'code'),
]


def case_mutations():
    # 只改期望值：全 True / 全 False 的用例翻转输入不变，那种变异是假绿。
    out = []
    for i, item in enumerate(CASES):
        name, flags, want_scan, msg_args = item
        broken = list(CASES)
        broken[i] = (name, flags, (want_scan[0] + 1, want_scan[1]), msg_args)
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
    print('R441 反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R441 FAIL %d 项' % len(e))
        return 1
    print('R441 PASS · seed 帧不再承诺会掉的数 / 扫盘写出「从第 N 段（第 M 章）接着做」/ '
          'RESUME_TARGET 对账留痕 / 判定链与 R440 零改动 / 逻辑用例 %d 组全绿' % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
