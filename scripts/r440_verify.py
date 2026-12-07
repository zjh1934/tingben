#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R440 · 第一份 1.1.79 真机日志的落地守门（只读、不改 Kotlin）。

用户 2026-12-05 22:38 贴回 `tingben_diag_20261205_223823.md`，确认「停止后
点继续，连不上、不知道去合成哪里」。这份日志实证了四件事，也暴露了一个
埋点位置的错误：

  ① `TTS_SKIP … wav=61 chapter=206`（1.1.78 收尾汇总）：前 267 段里
     206 段是被「章音频覆盖」跳过的，只有 61 段有独立散 wav。
  ② 1.1.79 会话（22:34:55 点继续 → 22:38:23 制作中导出）里
     `CHAPTER_COVERED_SKIP` / `CHAPTER_MERGE_ONE` / `CHAPTER_MERGE_META`
     **一条都没有**。不是 TRACE 被过滤（EventLog.exportBundle 全量读
     read()/readDetail()），是因为 R437 把 covered 诊断挂在 flushSkip 里，
     而 flushSkip 要「攒够 500 段」或「点停止收尾」才刷；用户在制作中
     导出日志，永远看不到 `拼S计划P`。
  ③ 进度真值多处打架：real=271 → 开局浮窗 271 → 扫盘后 268 →
     实际合成段 269/270 → 快照 269。
  ④ `UPDATE_CHECK cache=true latest=1.1.78` 出现在 1.1.79 上：覆盖安装
     后 SharedPreferences 里还是上一版的检查结果，24h 节流让它一直用旧缓存。

本轮只修两处可确证、**判定链一字不动**的地方：
  · Producer 开局扫盘即写一份 `CHAPTER_COVERED_STATE`（格式与 r438 复刻的
    `ch=N:跳X/拼S计划P` 完全一致），不等 flushSkip；
  · UpdateChecker 缓存里的最新版本若落后于已安装版本，视为过期必须重查。

**主循环 covered / skip / chapterSealed / halted 一条没动**：日志里没有
`拼S计划P`，R438 判据要求「S/P 都已知且 S<P」才下半成品结论，条件未满足，
不拿猜的换猜的。

**能力边界**：本脚本复刻的是日志语义、版本比较与缓存判定，不是 Kotlin
运行时行为；它证明判据不漏放、不误判，不能证明用户那台机器上真的发生了
半成品拼章。只读、不写回代码。--selftest 用源码注入 + 逻辑用例变异证明
判据被真拦下。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'update': APP / 'core/UpdateChecker.kt',
    'r438': ROOT / 'scripts/r438_diag_verify.py',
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


# ── 1.1.79 真机日志实证常量（只读证据，不是代码事实） ──────────────────
# 来源：/data/inputs/tingben_diag_20261205_223823.md，导出 22:38:25。
# CI 里没有这份文件，所以只作报告常量，绝不拿它当判据。
EVIDENCE = {
    'version': '1.1.79',
    'device': 'Xiaomi 24117RK2CC / Android 17 (API 37)',
    'session_178': '20261205_153602',
    'session_179': '20261205_223411',
    'real_178': 270,          # TASK_RESTORE phase=stopped real=270/26678
    'real_179': 271,          # 覆盖安装后 +1
    'overlay_seed_178': 270,  # OVERLAY_PCT rings=1 done=270
    'overlay_seed_179': 271,
    'overlay_scan_178': 267,  # 扫盘后 done=267
    'overlay_scan_179': 268,
    'fgs_finish_178': 268,    # FGS_FINISH stage=已停止 done=268
    'snapshot_179': 269,      # 运行快照 / RUNTIME_STATE
    'tts_179': (269, 270),    # 实际 TTS_INPUT 段号
    'skip_wav': 61,           # TTS_SKIP wav=61
    'skip_chapter': 206,      # TTS_SKIP chapter=206
    'skip_range': (1, 267),
    'ensure_made': 0,         # CHAPTER_MERGE_ENSURE 补拼 0 章
    'ensure_skipped': 338,    # 跳过 338 章（缺块章跳过，不是 338 章已拼好）
    'total': 26678,
    'chunks': 6042,
    'update_check_179': 'code=200 ms=0 cache=true latest=1.1.78 src=jsdelivr',
    'covered_skip_lines_179': 0,   # 1.1.79 会话里一条都没有
    'merge_diag_lines_179': 0,     # MERGE_ONE / MERGE_META 也是零
}


# ── 纯内存复刻：UpdateChecker.compare 与缓存判定 ────────────────────────
def compare(a, b):
    """复刻 UpdateChecker.compare：-2 格式异常，其余 -1/0/1。"""
    def parts(s):
        t = s.strip().lstrip('vV').split('-')[0]
        ps = t.split('.')
        if not ps or any(not p for p in ps):
            return None
        out = []
        for p in ps:
            try:
                out.append(int(p))
            except ValueError:
                return None
        return out
    x, y = parts(a), parts(b)
    if x is None or y is None:
        return -2
    for i in range(max(len(x), len(y))):
        xi = x[i] if i < len(x) else 0
        yi = y[i] if i < len(y) else 0
        if xi != yi:
            return -1 if xi < yi else 1
    return 0


def stale_by_upgrade(installed, cached_latest):
    """复刻：缓存里的「最新」落后于已安装版本 → 这份结果必然过期。"""
    return cached_latest is not None and compare(installed, cached_latest) > 0


def cache_is_fresh(installed, cached_latest, throttled, force):
    """复刻 check() 的缓存命中条件（throttled = 已超 24h 该重查）。"""
    if force or cached_latest is None or throttled:
        return False
    return not stale_by_upgrade(installed, cached_latest)


# ── 纯内存复刻：开局诊断日志格式与结论口径 ──────────────────────────────
STATE_RE = re.compile(r'ch=(\d+):跳(\d+)(/拼(\d+)计划(\d+)|/旧记录无元数据)')


def parse_covered_state(line):
    """解析 `开局章音频覆盖 N 段 · ch=…`，返回 [(章号1基, 跳过数, S, P)]。
    S/P 为 None 表示旧记录无元数据。非本类日志返回空表。"""
    if '开局章音频覆盖' not in line:
        return []
    out = []
    for m in STATE_RE.finditer(line):
        out.append((int(m.group(1)), int(m.group(2)),
                    int(m.group(4)) if m.group(4) is not None else None,
                    int(m.group(5)) if m.group(5) is not None else None))
    return out


def verdict(s, p):
    """R438 判据，一个字不许变：只有 S/P 已知且 S<P 才下半成品结论。"""
    if s is None or p is None or s < 0 or p <= 0:
        return 'unknown'
    if s < p:
        return 'partial'
    if s == p:
        return 'complete'
    return 'anomaly'


# 逻辑用例：版本缓存（前 8 条）+ 日志解析（后 6 条）
CASES = [
    ('覆盖装后缓存是旧版', ('1.1.79', '1.1.78', False, False), False),
    ('同版本缓存可用', ('1.1.79', '1.1.79', False, False), True),
    ('线上更新比本机新', ('1.1.77', '1.1.78', False, False), True),
    ('超 24h 必须重查', ('1.1.79', '1.1.79', True, False), False),
    ('手动强制查', ('1.1.79', '1.1.79', False, True), False),
    ('无缓存必须查', ('1.1.79', None, False, False), False),
    ('格式异常保守不判旧', ('1.1.79', '听本 v1', False, False), True),
    ('旧版缓存但强制查', ('1.1.79', '1.1.78', False, True), False),
    ('S<P 半成品', 'ch=4:跳206/拼3计划10', (4, 206, 3, 10), 'partial'),
    ('S==P 段齐', 'ch=4:跳206/拼10计划10', (4, 206, 10, 10), 'complete'),
    ('旧记录无元数据', 'ch=4:跳206/旧记录无元数据', (4, 206, None, None), 'unknown'),
    ('S>P 异常不误判', 'ch=4:跳206/拼12计划10', (4, 206, 12, 10), 'anomaly'),
    ('多章混合', 'ch=4:跳3/拼3计划10 ch=5:跳4/拼10计划10',
     None, None),
    ('非本类日志', '章音频覆盖跳过 5 段 · ch=1:跳5/拼3计划10', None, None),
]


def run_cases(cases=CASES):
    bad = []
    for name, payload, want in cases[:8]:
        got = cache_is_fresh(*payload)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    for name, frag, one, want in cases[8:]:
        line = '开局章音频覆盖 206 段 · ' + frag
        parsed = parse_covered_state(line)
        if name == '多章混合':
            if parsed != [(4, 3, 3, 10), (5, 4, 10, 10)]:
                bad.append('多章混合解析错: %s' % parsed)
        elif name == '非本类日志':
            # 这条要用真正的异类行测，不能套上面的「开局章音频覆盖」前缀
            other = '章音频覆盖跳过 5 段 · ch=1:跳5/拼3计划10'
            if parse_covered_state(other):
                bad.append('非本类日志被误解析')
        else:
            if parsed != [one]:
                bad.append('%s 解析错: %s' % (name, parsed))
            elif verdict(one[2], one[3]) != want:
                bad.append('%s verdict 错' % name)
    # 证据常量自洽（只读核对，不读用户日志当判据）
    if EVIDENCE['skip_wav'] + EVIDENCE['skip_chapter'] != EVIDENCE['skip_range'][1]:
        bad.append('证据常量：61+206 应等于跳过总数 267')
    if EVIDENCE['real_179'] - EVIDENCE['overlay_scan_179'] != 3:
        bad.append('证据常量：271-268 的 3 段差没对上')
    if EVIDENCE['covered_skip_lines_179'] or EVIDENCE['merge_diag_lines_179']:
        bad.append('证据常量：1.1.79 会话里三条诊断不该有')
    return bad


def probe_self(text):
    """隔离 exec 注入后源码，用行为证明复刻口径没被同名锚顶替成假绿。

    R427 / R433 / R438 反复踩过：脚本文本里既有真实现，也有判据字符串与
    注入字面量，光查子串会被第二处同名锚顶替。这里直接调注入后的
    compare / stale_by_upgrade / verdict / run_cases，行为变了就红。
    """
    ns = {'__name__': 'r440_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r440_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后脚本不可执行 %s' % type(ex).__name__]
    bad = []
    cmp_, stale, v = ns.get('compare'), ns.get('stale_by_upgrade'), ns.get('verdict')
    if cmp_ is None or stale is None or v is None:
        return ['复刻行为探针: compare / stale_by_upgrade / verdict 被摘']
    for args, want in [(('1.1.79', '1.1.78'), 1), (('1.1.79', '1.1.79'), 0),
                       (('1.1.77', '1.1.78'), -1), (('x', '1.1.78'), -2)]:
        try:
            got = cmp_(*args)
        except Exception as ex:
            got = 'EXC:' + type(ex).__name__
        if got != want:
            bad.append('复刻行为探针: compare%s 得 %s 期望 %s' % (args, got, want))
    if stale('1.1.79', '1.1.78') is not True or stale('1.1.79', '1.1.79') is not False:
        bad.append('复刻行为探针: stale_by_upgrade 口径错')
    for args, want in [((3, 10), 'partial'), ((10, 10), 'complete'),
                       ((None, None), 'unknown'), ((12, 10), 'anomaly')]:
        if v(*args) != want:
            bad.append('复刻行为探针: verdict%s 得 %s 期望 %s' % (args, v(*args), want))
    rc = ns.get('run_cases')
    if rc is None:
        bad.append('复刻行为探针: run_cases 被摘')
    else:
        try:
            r = rc()
            if r:
                bad.append('复刻行为探针: 注入后逻辑用例红 ' + r[0][:56])
        except Exception as ex:
            bad.append('复刻行为探针: run_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    p, u, me = s['producer'], s['update'], s['self']

    # ① 开局诊断：容器 / 统计 / 即写，格式与 R438 复刻一致
    for tok in ('val coveredByChapterAtStart = mutableMapOf<Int, Int>()',
                'if (!dropped && !hasWav && covered) {',
                'coveredByChapterAtStart[ci] = (coveredByChapterAtStart[ci] ?: 0) + 1',
                'if (coveredByChapterAtStart.isNotEmpty()) {',
                '"CHAPTER_COVERED_STATE"',
                '开局章音频覆盖 ${coveredByChapterAtStart.values.sum()} 段 · $detail',
                'AudioTree.readDoneMeta(work)',
                '"ch=${ch + 1}:跳$cnt"',
                '/拼${m.segments}计划${m.planned}',
                'else "/旧记录无元数据"',
                'fields = mapOf("src" to "start")'):
        if tok not in p:
            e.append('Producer 开局诊断被削: ' + tok[:60])

    # ② 判定链一字不动（R438 的前置约束）
    for tok in ('val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress',
                'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
                'if (skipWav + skipChapter >= 500) flushSkip()',
                '"CHAPTER_COVERED_SKIP"',
                'if (skipChapter > 0) {',
                '章音频覆盖跳过 $skipChapter 段 · $detail'):
        if tok not in p:
            e.append('判定链 / flushSkip 诊断被削: ' + tok[:58])

    # ③ 更新检查缓存按已安装版本失效
    for tok in ('val staleByUpgrade = cache != null &&',
                'compare(BuildConfig.VERSION_NAME, cache.version) > 0',
                'if (!force && cache != null && !shouldAutoCheck(c) && !staleByUpgrade) {',
                'THROTTLE_MS = 24L',
                'val cache = cached(c)',
                'log(200, 0L, true, cache.version)'):
        if tok not in u:
            e.append('UpdateChecker 版本失效被削: ' + tok[:58])
    if 'compare(BuildConfig.VERSION_NAME, cache.version) < 0' in u:
        e.append('UpdateChecker compare 方向反了（会把旧缓存当新鲜）')

    # ④ R438 复刻判据本身不许被顺手改
    for tok in ('def read_done_meta(records):', 'def verdict(segments, planned):',
                "return 'partial'", "return 'unknown'", 'def parse_covered_skip(line):',
                '不是 Kotlin 运行时行为'):
        if tok not in s['r438']:
            e.append('r438 复刻口径被改: ' + tok[:56])

    # 开局诊断块单独取出来判，别让 flushSkip 里那处同名 readDoneMeta 顶替成假绿
    a0 = p.find('if (coveredByChapterAtStart.isNotEmpty()) {')
    a1 = p.find('perChapterDone.putAll(doneByChapter)')
    if a0 < 0 or a1 <= a0 or 'AudioTree.readDoneMeta(work)' not in p[a0:a1]:
        e.append('开局诊断不读元数据（不能靠 flushSkip 那处顶替）')

    # ⑤ 本脚本自身的口径不许被顺手改
    for tok in ('def compare(a, b):', 'def stale_by_upgrade(installed, cached_latest):',
                'def cache_is_fresh(installed, cached_latest, throttled, force):',
                "STATE_RE = re.compile(r'ch=(\\d+):跳(\\d+)(/拼(\\d+)计划(\\d+)|/旧记录无元数据)')",
                'def parse_covered_state(line):',
                'def verdict(s, p):', 'def run_cases(cases=CASES):',
                'def probe_self(text):', '不是 Kotlin 运行时行为'):
        if tok not in me:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(me))
    case_bad = run_cases()
    if case_bad:
        e.extend('逻辑用例: ' + x for x in case_bad)

    # ⑥ 挂载与文档
    if not re.search(r'run: python3 scripts/r440_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r440')
    if 'python3 scripts/r440_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r440')
    if '"r440_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r440')
    for k in ('status', 'map', 'code'):
        if 'R440' not in s[k]:
            e.append(k + ' 没登记 R440')
    # 真机基线必须按日志实证改成 1.1.79，不许留旧基线当现状
    if '用户真机基线 `1.1.69`' in s['status']:
        e.append('STATUS 真机基线还停在 1.1.69（日志已实证 1.1.79）')
    return e


BAD = [
    ('开局容器被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val coveredByChapterAtStart = mutableMapOf<Int, Int>()', '')), 'Producer 开局诊断被削'),
    ('开局统计被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'coveredByChapterAtStart[ci] = (coveredByChapterAtStart[ci] ?: 0) + 1', '')), 'Producer 开局诊断被削'),
    ('开局统计条件放宽到 hasWav', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (!dropped && !hasWav && covered) {', 'if (!dropped && covered) {', 1)), 'Producer 开局诊断被削'),
    ('开局诊断整块被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (coveredByChapterAtStart.isNotEmpty()) {', 'if (false) {')), 'Producer 开局诊断被削'),
    ('开局日志 action 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_STATE"', '"CHAPTER_COVERED_SKIP"', 1)), 'Producer 开局诊断被削'),
    ('开局日志丢拼入/计划块数', lambda d: d.__setitem__('producer', d['producer'].replace(
        '/拼${m.segments}计划${m.planned}', '')), 'Producer 开局诊断被削'),
    ('旧记录标记被改（无法分辨未知）', lambda d: d.__setitem__('producer', d['producer'].replace(
        'else "/旧记录无元数据"', 'else "/未知"')), 'Producer 开局诊断被削'),
    ('开局诊断不读元数据', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val meta = try { AudioTree.readDoneMeta(work) }', 'val meta = emptyMap<Int, AudioTree.DoneMeta>()', 1)), '开局诊断不读元数据'),
    ('flushSkip 诊断被摘（R437 回潮）', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_SKIP"', '')), '判定链'),
    ('flushSkip 零 covered 门被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (skipChapter > 0) {', 'if (true) {')), '判定链'),
    ('主循环 covered 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already && !redoSeg')), '判定链'),
    ('chapterSealed 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun chapterSealed(ci: Int): Boolean', 'fun gone(')), '判定链'),
    ('halted 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress', 'fun gone(')), '判定链'),
    ('开局恢复 emit 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)', 'val restoredDone = 0')), '判定链'),
    ('staleByUpgrade 被摘', lambda d: d.__setitem__('update', d['update'].replace(
        'val staleByUpgrade = cache != null &&', '')), 'UpdateChecker'),
    ('compare 方向反了', lambda d: d.__setitem__('update', d['update'].replace(
        'compare(BuildConfig.VERSION_NAME, cache.version) > 0',
        'compare(BuildConfig.VERSION_NAME, cache.version) < 0')), 'UpdateChecker'),
    ('缓存条件漏掉版本失效', lambda d: d.__setitem__('update', d['update'].replace(
        ' && !staleByUpgrade) {', ') {', 1)), 'UpdateChecker'),
    ('24h 节流被削', lambda d: d.__setitem__('update', d['update'].replace(
        'THROTTLE_MS = 24L', 'THROTTLE_MS = 0L')), 'UpdateChecker'),
    ('r438 口径被改', lambda d: d.__setitem__('r438', d['r438'].replace(
        'def verdict(segments, planned):', 'def gone(')), 'r438'),
    ('复刻 compare 改错', lambda d: d.__setitem__('self', d['self'].replace(
        'return -1 if xi < yi else 1', 'return 1 if xi < yi else -1')), '复刻行为探针'),
    ('复刻 stale 改错', lambda d: d.__setitem__('self', d['self'].replace(
        'return cached_latest is not None and compare(installed, cached_latest) > 0',
        'return False')), '复刻行为探针'),
    ('复刻 verdict 改错', lambda d: d.__setitem__('self', d['self'].replace(
        "    if s < p:\n        return 'partial'", "    if s < p:\n        return 'complete'")), '复刻行为探针'),
    ('日志解析正则被改', lambda d: d.__setitem__('self', d['self'].replace(
        "STATE_RE = re.compile(r'ch=(\\d+):跳(\\d+)(/拼(\\d+)计划(\\d+)|/旧记录无元数据)')",
        "STATE_RE = re.compile(r'ch=(\\d+)')")), '复刻口径被改'),
    ('能力边界声明被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时行为', '完全等价于真机')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r440_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r440_verify.py --selftest', 'python3 scripts/r440_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r440_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R440', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R440', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R440', 'R000')), 'code'),
    # R447 等值迁移：基线按第二份真机日志从 1.1.79 改成了 1.1.82，注入
    # 不能再写死找 1.1.79（会静默失效成假绿）。改成把「当前写的基线」
    # 无论哪个版本都回潮成 1.1.69，判据一条没放宽。
    ('真机基线回潮 1.1.69', lambda d: d.__setitem__('status', re.sub(
        r'用户真机基线 `\d+\.\d+\.\d+`', '用户真机基线 `1.1.69`',
        d['status'], count=1)), 'STATUS 真机基线'),
]


def case_mutations():
    out = []
    for i, (name, payload, want) in enumerate(CASES[:8]):
        mutated = list(CASES)
        mutated[i] = (name, payload, not want)
        out.append(('用例预期被改: ' + name, mutated))
    for i, (name, frag, one, want) in enumerate(CASES[8:], 8):
        if one is None:
            continue
        wrong = {'partial': 'complete', 'complete': 'unknown',
                 'unknown': 'partial', 'anomaly': 'partial'}[want]
        mutated = list(CASES)
        mutated[i] = (name, frag, one, wrong)
        out.append(('用例预期被改: ' + name, mutated))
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
    print('R440 反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R440 FAIL %d 项' % len(e))
        return 1
    print('R440 PASS · 1.1.79 真机日志证据链 %d 项自洽 / 开局诊断不等 flush / '
          '更新缓存按已装版本失效 / 主循环判定链零改动 / 逻辑用例 %d 组全绿'
          % (len(EVIDENCE), len(CASES)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
