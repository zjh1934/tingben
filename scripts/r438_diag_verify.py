#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R438 前置 · 跳章诊断真值的纯内存复刻与判据预备（不改任何 Kotlin）。

用户 2026-12-05 口述「点继续制作，之前在做的那一章还没制作完，程序把那章
已有的音频小块合成一块，然后跳到下一章转圈」。R437 已确证机制（Producer 的
covered 跳过该章剩余段 + ChapterHub 把章音频当 diskDone=1f），并埋好只读诊断：
  · AudioTree.chapter_done.json 增写 segments/planned 元数据（旧记录按未知）；
  · AudioOps 两条拼章路径留「拼入块数 vs 计划段数」对照日志；
  · Producer 的 covered 跳过按章汇总 CHAPTER_COVERED_SKIP。

但「那份章音频是不是半成品、谁生成的」仍没有真机日志。按 R432 的教训
（停机出口各写各的），主循环这一轮一字不动；本脚本只把**下一轮要用的判据**
做成纯内存复刻：日志怎么解析、什么情况能下「半成品」结论、什么情况必须
老老实实说「未知、按旧口径」。
**R444（2026-12-06）已按这套判据落地主循环**：用户明确「跳章必须解决掉」，
不再等真机日志，改成 Producer 开局用磁盘真值自证半成品章（`S<P` 精确 /
旧记录只认散 wav 部分残留），covered 与 chapterSealed 对它失效。本脚本的
JSON 语义与结论口径判据原样保留，供 R444 与后续复核继续对拍。

**能力边界（别拿它当真机证据）**：纯 Python 复刻的是 JSON 语义、日志格式与
结论口径，不是 Kotlin 运行时行为；它证明的是「判据本身不漏放、不误判」，
不能证明用户那台机器上真的发生了半成品拼章。

只读、不写回任何代码。--selftest 用源码注入 + 逻辑用例变异证明判据被真拦下。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'tree': APP / 'core/AudioTree.kt',
    'ops': APP / 'core/AudioOps.kt',
    'producer': APP / 'core/Producer.kt',
    'self': pathlib.Path(__file__),
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# ── 纯内存复刻：AudioTree 的 JSON 语义 ────────────────────────────────
def opt_int(o, key, default=-1):
    """org.json 的 optInt：缺字段 / 非整数一律给默认值。"""
    v = o.get(key, default)
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def read_done_meta(records):
    """复刻 readDoneMeta：旧记录无 segments/planned → 不进表（＝未知）。"""
    out = {}
    for o in records:
        ch = opt_int(o, 'index', -1)
        if ch < 0:
            continue
        seg = opt_int(o, 'segments', -1)
        plan = opt_int(o, 'planned', -1)
        if seg < 0 or plan < 0:
            continue
        out[ch] = (seg, plan)
    return out


def write_done(cur, meta):
    """复刻 writeDone：按章号升序，别的章的元数据一个都不许丢。"""
    return [
        dict({'index': k, 'file': cur[k]},
             **({'segments': meta[k][0], 'planned': meta[k][1]} if k in meta else {}))
        for k in sorted(cur)
    ]


def mark_done(records, chapter, path, segments=-1, planned=-1):
    """复刻 markDone：默认 -1/-1 不写元数据，也绝不抹掉已有的真值。"""
    cur = {}
    for o in records:
        ch = opt_int(o, 'index', -1)
        f = o.get('file', '')
        if ch >= 0 and f:
            cur[ch] = f
    cur[chapter] = path
    meta = read_done_meta(records)
    if segments >= 0 and planned >= 0:
        meta[chapter] = (segments, planned)
    return write_done(cur, meta)


def planned_segments_of(seg_chapters, chapter):
    """复刻 AudioOps.plannedSegmentsOf：读不到 / 坏值一律 -1。"""
    if seg_chapters is None:
        return -1
    return sum(1 for x in seg_chapters if x == chapter)


# ── 纯内存复刻：日志格式与结论口径 ────────────────────────────────────
def covered_detail(covered_counts, meta):
    """复刻 Producer 的 detail 组装，格式 ch=N:跳X/拼S计划P。"""
    parts = []
    for ch in sorted(covered_counts):
        m = meta.get(ch)
        tail = ('/拼%d计划%d' % m) if m else '/旧记录无元数据'
        parts.append('ch=%d:跳%d%s' % (ch + 1, covered_counts[ch], tail))
    return ' '.join(parts)


def parse_covered_skip(line):
    """解析一行 CHAPTER_COVERED_SKIP 正文，返回 [(章号1基, 跳过数, S, P)]。
    S/P 为 None 表示「旧记录无元数据」。非本类日志返回空表。"""
    if '章音频覆盖跳过' not in line:
        return []
    out = []
    for m in re.finditer(r'ch=(\d+):跳(\d+)(/拼(\d+)计划(\d+)|/旧记录无元数据)', line):
        out.append((int(m.group(1)), int(m.group(2)),
                    int(m.group(4)) if m.group(4) is not None else None,
                    int(m.group(5)) if m.group(5) is not None else None))
    return out


def verdict(segments, planned):
    """R438 判据：只有 segments/planned 都已知且 S<P 才下「半成品」结论。
    未知、异常（S>P）、坏值一律不下结论，沿用旧口径等真机证据。"""
    if segments is None or planned is None or segments < 0 or planned <= 0:
        return 'unknown'
    if segments < planned:
        return 'partial'
    if segments == planned:
        return 'complete'
    return 'anomaly'


# 逻辑用例：每条都是「真机日志/磁盘记录可能出现的形态 → 该下的结论」。
CASES = [
    ('旧记录无字段', None, None, 'unknown'),
    ('只有 segments 缺 planned', 7, None, 'unknown'),
    ('segments 为 -1 坏值', -1, 10, 'unknown'),
    ('planned 为 0 坏值', 0, 0, 'unknown'),
    ('拼 3 块 计划 10 块', 3, 10, 'partial'),
    ('拼 10 块 计划 10 块', 10, 10, 'complete'),
    ('拼 12 块 计划 10 块（异常也不误判）', 12, 10, 'anomaly'),
    ('拼 0 块 计划 10 块', 0, 10, 'partial'),
]


def run_cases(cases=CASES):
    bad = []
    for name, s, p, want in cases:
        got = verdict(s, p)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    # 旧记录兼容：无字段绝不进元数据表；writeDone 保住别的章
    old = [{'index': 0, 'file': '/a/ch0.m4a'}, {'index': 1, 'file': '/a/ch1.m4a'}]
    if read_done_meta(old):
        bad.append('旧记录被当成已知元数据（零回归破了）')
    mixed = [{'index': 0, 'file': '/a/ch0.m4a', 'segments': 5, 'planned': 8},
             {'index': 1, 'file': '/a/ch1.m4a'}]
    after = mark_done(mixed, 2, '/a/ch2.m4a', 8, 8)
    if read_done_meta(after) != {0: (5, 8), 2: (8, 8)}:
        bad.append('markDone 抹掉了别的章元数据')
    if any('segments' in o for o in after if o['index'] == 1):
        bad.append('旧章被凭空补了元数据')
    # 默认 -1/-1 不覆盖已有真值
    keep = mark_done(mixed, 0, '/a/ch0b.m4a')
    if read_done_meta(keep).get(0) != (5, 8):
        bad.append('markDone 默认参数抹掉了已有真值')
    # plannedSegmentsOf 读不到必须 -1，不能当 0
    if planned_segments_of(None, 0) != -1 or planned_segments_of([0, 0, 1, 2], 0) != 2:
        bad.append('plannedSegmentsOf 口径错')
    # 日志行解析与汇总
    line = '章音频覆盖跳过 12 段 · ' + covered_detail({0: 5, 1: 7},
                                                    {0: (3, 10), 1: (8, 8)})
    parsed = parse_covered_skip(line)
    if parsed != [(1, 5, 3, 10), (2, 7, 8, 8)]:
        bad.append('日志行解析错: %s' % parsed)
    if verdict(*parsed[0][2:]) != 'partial' or verdict(*parsed[1][2:]) != 'complete':
        bad.append('解析后 verdict 错')
    unknown_line = '章音频覆盖跳过 3 段 · ' + covered_detail({4: 3}, {})
    if parse_covered_skip(unknown_line) != [(5, 3, None, None)]:
        bad.append('旧记录日志标记解析错')
    if verdict(None, None) != 'unknown':
        bad.append('旧记录被下了结论')
    # 只有 wav 跳过（skipChapter=0）时不该有这类日志
    if covered_detail({}, {}) != '':
        bad.append('零 covered 却产出汇总正文')
    return bad


def probe_self(text):
    """隔离 exec 一份脚本文本，用**行为**证明复刻口径没被改。

    为什么需要它：脚本文本里既有真实现，也有判据字符串与注入字面量，
    光查子串会被「同名锚」顶替成假绿（R427 / R433 反复踩过的坑）——
    改掉 verdict 的 return，别处那句字符串还在，文本判据照样绿。
    这里把注入后的源码编译成一份独立 namespace，直接调它的 verdict /
    run_cases，行为变了就红。只 exec 不落盘，不碰当前进程的实现。
    """
    ns = {'__name__': 'r438_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r438_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后脚本不可执行 %s' % type(ex).__name__]
    bad = []
    v = ns.get('verdict')
    if v is None:
        return ['复刻行为探针: verdict 被摘']
    for args, want in [((None, None), 'unknown'), ((3, 10), 'partial'),
                       ((10, 10), 'complete'), ((12, 10), 'anomaly'),
                       ((-1, 10), 'unknown')]:
        try:
            got = v(*args)
        except Exception as ex:
            got = 'EXC:' + type(ex).__name__
        if got != want:
            bad.append('复刻行为探针: verdict%s 得 %s 期望 %s' % (args, got, want))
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
    tree, ops, prod, me = s['tree'], s['ops'], s['producer'], s['self']

    # ① Kotlin 侧诊断真值仍在，判定链一字未动
    for tok in ('data class DoneMeta(val segments: Int, val planned: Int)',
                'fun readDoneMeta(dir: File): Map<Int, DoneMeta>',
                'o.optInt("segments", -1)', 'o.optInt("planned", -1)',
                'if (seg < 0 || plan < 0) return@mapNotNull null',
                'meta: Map<Int, DoneMeta> = readDoneMeta(dir)',
                'meta[k]?.let { o.put("segments", it.segments).put("planned", it.planned) }',
                'if (segments >= 0 && planned >= 0) meta[chapter] = DoneMeta(segments, planned)',
                'return writeDone(dir, cur, meta)'):
        if tok not in tree:
            e.append('AudioTree 诊断真值被削: ' + tok[:58])
    for tok in ('fun plannedSegmentsOf(work: File, chapter: Int): Int',
                'seg_chapters.json', 'catch (_: Throwable) { -1 }',
                '"CHAPTER_MERGE_META"', '"CHAPTER_MERGE_ONE"',
                '计划 $planned 块', '拼入 ${parts.size} 块'):
        if tok not in ops:
            e.append('AudioOps 对照日志被削: ' + tok[:56])
    for tok in ('val coveredByChapter = mutableMapOf<Int, Int>()',
                'if (skipChapter > 0) {', 'AudioTree.readDoneMeta(work)',
                '"CHAPTER_COVERED_SKIP"', '章音频覆盖跳过 $skipChapter 段 · $detail',
                'coveredByChapter[cci] = (coveredByChapter[cci] ?: 0) + 1',
                '旧记录无元数据'):
        if tok not in prod:
            e.append('Producer 汇总诊断被削: ' + tok[:56])
    for tok in ('val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress'):
        if tok not in prod:
            e.append('R438 前置不该动主循环判定链: ' + tok[:54])

    # ② 复刻脚本自身的口径不许被顺手改
    for tok in ('def read_done_meta(records):', 'if seg < 0 or plan < 0:',
                'def planned_segments_of(seg_chapters, chapter):',
                'return -1', "r'ch=(\\d+):跳(\\d+)(/拼(\\d+)计划(\\d+)|/旧记录无元数据)'",
                "return 'unknown'", "return 'partial'", "return 'complete'",
                "return 'anomaly'", 'def run_cases(cases=CASES):'):
        if tok not in me:
            e.append('复刻口径被改: ' + tok[:56])
    if '不是 Kotlin 运行时行为' not in me:
        e.append('能力边界声明被摘（不许拿纯内存复刻当真机证据）')
    e.extend(probe_self(me))
    case_bad = run_cases()
    if case_bad:
        e.extend('逻辑用例: ' + x for x in case_bad)

    # ③ 挂载与文档
    if not re.search(r'run: python3 scripts/r438_diag_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r438_diag')
    if 'python3 scripts/r438_diag_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r438_diag')
    if '"r438_diag_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r438_diag')
    for k in ('status', 'map', 'code'):
        if 'R438' not in s[k]:
            e.append(k + ' 没登记 R438')
    return e


BAD = [
    ('旧记录兼容被摘', lambda d: d.__setitem__('tree', d['tree'].replace(
        'if (seg < 0 || plan < 0) return@mapNotNull null', '')), 'AudioTree 诊断真值被削'),
    ('readDoneMeta 被摘', lambda d: d.__setitem__('tree', d['tree'].replace(
        'fun readDoneMeta(dir: File): Map<Int, DoneMeta>', 'fun gone(')), 'AudioTree 诊断真值被削'),
    ('writeDone 丢别的章元数据', lambda d: d.__setitem__('tree', d['tree'].replace(
        'meta[k]?.let { o.put("segments", it.segments).put("planned", it.planned) }', '')), 'AudioTree 诊断真值被削'),
    ('markDone 默认参数抹真值', lambda d: d.__setitem__('tree', d['tree'].replace(
        'if (segments >= 0 && planned >= 0) meta[chapter] = DoneMeta(segments, planned)',
        'meta[chapter] = DoneMeta(segments, planned)')), 'AudioTree 诊断真值被削'),
    ('markDone 不回写 meta', lambda d: d.__setitem__('tree', d['tree'].replace(
        'return writeDone(dir, cur, meta)', 'return writeDone(dir, cur)')), 'AudioTree 诊断真值被削'),
    ('plannedSegmentsOf 兜底改 0', lambda d: d.__setitem__('ops', d['ops'].replace(
        'catch (_: Throwable) { -1 }', 'catch (_: Throwable) { 0 }')), 'AudioOps 对照日志被削'),
    ('拼章日志丢计划段数', lambda d: d.__setitem__('ops', d['ops'].replace(
        '计划 $planned 块', '')), 'AudioOps 对照日志被削'),
    ('手动拼章对照日志被摘', lambda d: d.__setitem__('ops', d['ops'].replace(
        '"CHAPTER_MERGE_META"', '')), 'AudioOps 对照日志被削'),
    ('零 covered 门被摘（日志刷屏）', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (skipChapter > 0) {', 'if (true) {')), 'Producer 汇总诊断被削'),
    ('covered 汇总不读元数据', lambda d: d.__setitem__('producer', d['producer'].replace(
        'AudioTree.readDoneMeta(work)', 'emptyMap()')), 'Producer 汇总诊断被削'),
    ('旧记录日志标记被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '旧记录无元数据', '未知')), 'Producer 汇总诊断被削'),
    ('汇总日志被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_SKIP"', '')), 'Producer 汇总诊断被削'),
    ('主循环 covered 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already && !redoSeg')), '不该动主循环判定链'),
    ('halted 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress', 'fun gone(')), '不该动主循环判定链'),
    ('复刻旧记录兼容被摘', lambda d: d.__setitem__('self', d['self'].replace(
        'if seg < 0 or plan < 0:', 'if False:')), '复刻行为探针'),
    ('复刻兜底改 0', lambda d: d.__setitem__('self', d['self'].replace(
        '    if seg_chapters is None:\n        return -1',
        '    if seg_chapters is None:\n        return 0')), '复刻行为探针'),
    ('复刻 unknown 分支被摘', lambda d: d.__setitem__('self', d['self'].replace(
        "        return 'unknown'", "        return 'partial'")), '复刻行为探针'),
    ('复刻 partial 分支被摘', lambda d: d.__setitem__('self', d['self'].replace(
        "        return 'partial'", "        return 'complete'")), '复刻行为探针'),
    ('复刻 anomaly 分支被摘', lambda d: d.__setitem__('self', d['self'].replace(
        "    return 'anomaly'", "    return 'partial'")), '复刻行为探针'),
    ('日志解析正则被改', lambda d: d.__setitem__('self', d['self'].replace(
        'r\'ch=(\\d+):跳(\\d+)(/拼(\\d+)计划(\\d+)|/旧记录无元数据)\'',
        'r\'ch=(\\d+)\'')), '复刻行为探针'),
    ('能力边界声明被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时行为', '完全等价于真机')), '能力边界声明被摘'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r438_diag_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r438_diag_verify.py --selftest', 'python3 scripts/r438_diag_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r438_diag_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R438', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R438', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R438', 'R000')), 'code'),
]


def case_mutations():
    """逻辑用例变异：把预期改错，run_cases 必须红，证明判据不是摆设。"""
    out = []
    for i, (name, s, p, want) in enumerate(CASES):
        wrong = {'unknown': 'partial', 'partial': 'complete',
                 'complete': 'unknown', 'anomaly': 'partial'}[want]
        mutated = list(CASES)
        mutated[i] = (name, s, p, wrong)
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
    total = len(BAD) + len(CASES)
    print('R438 前置反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R438 前置 FAIL %d 项' % len(e))
        return 1
    print('R438 前置 PASS · 诊断真值口径复刻 %d 组用例全绿 / 判据已由 R444 落地主循环 / 口径不变'
          % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
