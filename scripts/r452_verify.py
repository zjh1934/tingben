#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R452 · 1.1.86 真机日志「点重做没去重做、还往前冲、这章没法拼」修复守门。

用户 2026-12-20 02:47:41 诊断日志（Xiaomi 24117RK2CC / Android 17）+ 两张截图：
  · 01:01:26 SEG_REDO n=1 → 01:02:43「重做段 95」→ 01:04:55 SEG_REDO_DONE seg=95
    这一次是好的（0-based 94 进 handledRedo）。
  · 01:05:09 又点 seg=95 / seg=94，01:05:12 SEG_REDO n=1 running=true
    → 此后 1 小时 42 分、段 99→136 全无「重做段」/SEG_REDO_DONE，
    02:46:23 CHAPTER_MAKING_TRACE 选中第 152 章。
  · 截图：151 章「还有 1 段待重做，先重做完再拼」、25 号格橙色转圈，
    152 章已 18/50「正在往下做」，拼接并转码按钮是灰的；
    29 图里 151 章仍写「待重做 1 段 · 展开」。

**根因（代码可证，链路闭合）**：
  ChapterHub 的 SEG_REDO → SegPlan.markSegs 写 "seg:J" 到 redo.json。
  Producer 的 nextRedo 用 `j !in handledRedo` 排除；handledRedo 是
  R266/R346 立的「本次运行别反复重试同一段」抑制集，按段号永久记住且
  成功重做后不移除。用户对「本轮已重做过、主循环已越过」的段再点一次，
  新标记同样被永久排除 → 标记永不消费；chapterRedoLeft 按 R329
  「认标记不认 handledRedo」永远为真 → tryMergeChapter 每次
  `deferredChapters.add(ci); return`，151 章永不拼章/转码；主循环不受阻，
  99→136 一路冲进 152 章。日志里除了「还有 1 段待重做」再无痕迹。

**修法（只动「新标记能否覆盖抑制集」，老口径一字不放宽）**：
  A SegPlan 增 markSeq（单调代数）与 lastMarked（本批段号），
    markSeg/markSegs 写盘成功后记一次；clearRedo/clearSegs 不动它。
  B Producer 开局记 seenMarkSeq，每段收尾算 nextRedo 前若代数变了，
    只把 lastMarked 里的段从 handledRedo 移出，记 SEG_REDO_REVIVED。
    失败段重做失败后仍被 add 回抑制集，R266「进度钉住」口径不破。
  C 孤儿标记清理扩到 mergedThisRun（本轮已拼章），仍只清不重做。
  D 标记还在却挑不动时按 R400 节流记 SEG_REDO_STUCK，留可查真值。

**能力边界**：本脚本是纯内存复刻「标记代数 / 抑制集 / 章 defer」三态，
不是 Kotlin 运行时；真机不再卡要等装上 1.1.88 再点一次重做，
看 SEG_REDO_REVIVED → SEG_REDO_DONE → 该章拼章。静态绿 != 编译过。

用法：python3 scripts/r452_verify.py [--selftest]
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'service': APP / 'ProduceService.kt',
    'segplan': APP / 'core/SegPlan.kt',
    'hub': APP / 'ChapterHub.kt',
    'version': ROOT / 'version.txt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'aoci': ROOT / 'aoci.code.txt',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'readme': ROOT / 'README.md',
    'changelog': ROOT / 'CHANGELOG.md',
    'map': ROOT / '工程文件地图.md',
    'guide': ROOT / 'docs/使用指南.md',
    'fixlist': ROOT / 'docs/修复清单_按优先级.md',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# 12-20 真机日志的关键节点（相对秒，只留节点名与时刻）
EVIDENCE = [
    ('SEG_REDO_1', 0), ('REDO_DONE_95', 206), ('SEG_REDO_2', 223),
    ('SEG_99', 226), ('SEG_136', 6120), ('CHAPTER_152', 6360),
    ('DIAG_EXPORT', 6427),
]
BLOCKED_HINT = '还有 1 段待重做，先重做完再拼'


def simulate(mark_seq_visible=True, revive=True, drop_orphan=True):
    """复刻三态：用户标记 / handledRedo 抑制 / 章 defer。

    返回 (被消费的段, 章是否拼成, 是否进了下一章)。
    mark_seq_visible=False 即修法 A 被摘（UI 写盘不记代数）。
    revive=False 即修法 B 被摘（代数变了也不移出抑制集）。
    drop_orphan=False 即修法 C 被摘（已拼章的孤儿标记不清）。
    """
    handled = {94}                  # 01:04:55 成功重做 seg=95（0-based 94）
    marked = {94}                   # 01:05:12 用户对同一段再点一次
    seq = 1 if mark_seq_visible else 0
    seen = 0
    consumed = []
    merged_chapter = False
    next_chapter = False
    # 主循环段收尾：99→136
    for i in range(98, 136):
        if revive and mark_seq_visible and seq != seen:
            seen = seq
            for j in list(marked):
                handled.discard(j)
        pending = set(marked)
        cand = [j for j in pending if j <= i and j not in handled]
        if cand:
            j = min(cand)
            handled.add(j)
            marked.discard(j)       # 成功 → SegPlan.clearRedo
            consumed.append(j + 1)
        # chapterRedoLeft 认标记不认 handledRedo
        if not marked:
            merged_chapter = True
    if drop_orphan and merged_chapter:
        marked.clear()
    if not merged_chapter:
        next_chapter = True         # 主循环不受阻，冲进 152 章
    return consumed, merged_chapter, next_chapter


def logic_cases(s):
    bad = []
    c, m, n = simulate()
    if c != [95] or not m or n:
        bad.append('修复后复刻错了：新标记该被消费且章该拼成')
    c2, m2, n2 = simulate(revive=False)
    if c2 or m2 or not n2:
        bad.append('根因复刻错了：不 revive 就该永久 defer 并冲进下一章')
    if simulate(mark_seq_visible=False)[1]:
        bad.append('代数不可见时不该误判为已修好')
    c4, m4, n4 = simulate(drop_orphan=False)
    if not m4:
        bad.append('孤儿清理复刻错了')
    t = {n: ms for n, ms in EVIDENCE}
    if not (t['SEG_REDO_2'] < t['SEG_99'] < t['SEG_136'] < t['CHAPTER_152']):
        bad.append('证据时序被改')
    if BLOCKED_HINT not in s['self']:
        bad.append('界面提示证据被删')
    return bad



def probe_self(text):
    """复刻行为探针：执行注入后的脚本文本，用它的 simulate/EVIDENCE 复核三态。"""
    ns = {'__name__': 'r452_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r452_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    sim, ev, hint = ns.get('simulate'), ns.get('EVIDENCE'), ns.get('BLOCKED_HINT')
    if sim is None or ev is None or hint is None:
        return ['复刻行为探针: 复刻函数/证据被摘']
    c, m, n = sim()
    if c != [95] or not m or n:
        bad.append('复刻行为探针: 修复后三态复刻错了')
    c2, m2, n2 = sim(revive=False)
    if c2 or m2 or not n2:
        bad.append('复刻行为探针: 不 revive 就该永久 defer 并冲进下一章')
    if not hint:
        bad.append('界面提示证据被删')
    tt = {k: v for k, v in ev}
    if not (tt.get('SEG_REDO_2', 0) < tt.get('SEG_99', 0) <
            tt.get('SEG_136', 0) < tt.get('CHAPTER_152', 0)):
        bad.append('复刻行为探针: 证据时序不再成立')
    try:
        if ns.get('logic_cases') and not ns['logic_cases']({'self': ''}):
            bad.append('复刻行为探针: 注入后逻辑用例恒绿')
    except Exception as ex:
        bad.append('复刻行为探针: logic_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    pr, sp, hub, sv = s['producer'], s['segplan'], s['hub'], s['service']

    # ① SegPlan：代数与最后一批段号，写入侧记、清理侧不动
    for tok in ('@Volatile var markSeq: Long = 0L',
                '@Volatile var lastMarked: Set<Int> = emptySet()',
                'private fun noted(segs: Collection<Int>)',
                'lastMarked = segs.toSet()', 'markSeq++',
                'noted(listOf(seg))', 'noted(segs)'):
        if tok not in sp:
            e.append('SegPlan 代数口径被削: ' + tok[:60])
    if 'fun markSegs(work: File, segs: Collection<Int>)' not in sp:
        e.append('markSegs 签名被改')
    if 'fun clearRedo(work: File, key: String)' not in sp or \
            'fun clearSegs(work: File, segs: Collection<Int>)' not in sp:
        e.append('清理侧被摘')
    # 代数只能由 mark* 递增（清理分支不许出现 markSeq++）
    clear_body = sp[sp.find('fun clearRedo'):sp.find('fun pending')]
    if 'markSeq++' in clear_body or 'noted(' in clear_body:
        e.append('清理侧也改了代数，代数语义被污染')

    # ② Producer：游标、revive、孤儿清理、STUCK 节流
    for tok in ('var seenMarkSeq = SegPlan.markSeq', 'var stuckRedoCount = 0',
                'val markSeq = SegPlan.markSeq', 'if (markSeq != seenMarkSeq) {',
                'seenMarkSeq = markSeq',
                'val revived = SegPlan.lastMarked.count { handledRedo.remove(it) }',
                '"SEG_REDO_REVIVED"', '(失败段仍按 R266 抑制)',
                '"SEG_REDO_STUCK"', 'level = EventLog.Level.WARN',
                'stuckRedoCount == 1 || stuckRedoCount % 12 == 0',
                'val pendingAfter = SegPlan.pending(work)',
                'else if (segChapter.getOrElse(j) { -1 } in mergedThisRun)',
                'SegPlan.clearRedo(work, key)'):
        if tok not in pr:
            e.append('Producer 修复口径被削: ' + tok[:62])
    # revive 必须在 nextRedo 之前
    rv = pr.find('val markSeq = SegPlan.markSeq')
    nx = pr.find('val nextRedo = SegPlan.pending(work)')
    if rv < 0 or nx < 0 or rv > nx:
        e.append('revive 没排在 nextRedo 之前（修法失效）')
    # 老口径一个都不许动
    for tok in ('val handledRedo = mutableSetOf<Int>()', 'j !in handledRedo &&',
                'if (redoSeg) handledRedo.add(i)', 'handledRedo.add(nextRedo)',
                'fun chapterRedoLeft(ci: Int): Boolean =',
                'if (chapterRedoLeft(ci)) { deferredChapters.add(ci); return }',
                'SegPlan.clearRedo(work, "seg:$nextRedo")', '"SEG_REDO_DONE"',
                '"SEG_REDO_FAIL"', '"SEG_REDO_CANCELLED"',
                'fun clearSealedRedo(ci: Int)',
                'if (app == null || !Prefs.autoMergeChapter(app))',
                'chapterAtBoundary[i]?.let { tryMergeChapter(it, i) }',
                'deferredChapters.toList().forEach { tryMergeChapter(it, i) }'):
        if tok not in pr:
            e.append('老口径被削: ' + tok[:62])
    if 'val wasForeground = foreground' not in sv:
        e.append('R451 前台服务顺序老口径被削')
    if 'SEG_REDO_STUCK' in pr and 'R400 口径首行 + 每 12 次汇总' not in pr:
        e.append('STUCK 节流注释被删')
    if 'SegPlan.markSegs(w, idxs)' not in hub:
        e.append('UI 标记入口被改')

    # ③ 本脚本自身与能力边界
    for tok in ('def simulate(', 'def logic_cases(s):', 'def probe_self(text):', 'EVIDENCE = [',
                '不是 Kotlin 运行时', 'BLOCKED_HINT'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:58])
    e.extend('逻辑用例: ' + x for x in logic_cases(s))
    e.extend(probe_self(s['self']))

    # ④ CI / 现行清单 / AOCI / 文档 / 版本
    if not re.search(r'run: python3 scripts/r452_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r452')
    if 'python3 scripts/r452_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r452')
    if '"r452_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r452')
    if 'r452_verify.py[' not in s['aoci'] or 'R452' not in s['aoci']:
        e.append('AOCI 漏登记 R452')
    try:
        v = tuple(int(x) for x in s['version'].strip().split('.'))
    except ValueError:
        v = (0, 0, 0)
    if v < (1, 1, 88):
        e.append('版本真值低于本轮 1.1.88')
    for k in ('status', 'roadmap', 'readme', 'changelog', 'map', 'guide', 'fixlist'):
        if 'R452' not in s[k]:
            e.append(k + ' 没登记 R452')
    for k in ('status', 'roadmap'):
        if '用户真机基线 `1.1.93`' not in s[k]:
            e.append(k + ' 真机基线被借本轮改掉（日志仍是 1.1.86，用户未升级 1.1.87）')
    return e


BAD = [
    ('markSeq 被摘', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        '@Volatile var markSeq: Long = 0L', '@Volatile var markSeq: Long = 0L // gone', 1)
        .replace('markSeq++', '', 1)), 'SegPlan 代数口径被削'),
    ('lastMarked 被摘', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        'lastMarked = segs.toSet()', '', 1)), 'SegPlan 代数口径被削'),
    ('markSegs 不记代数', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        'noted(segs)', '', 1)), 'SegPlan 代数口径被削'),
    ('markSeg 不记代数', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        'noted(listOf(seg))', '', 1)), 'SegPlan 代数口径被削'),
    ('清理侧改代数', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        'fun clearRedo(work: File, key: String) = synchronized(redoLock) {\n        val r = readRedo(work); if (r.remove(key)) writeRedo(work, r)',
        'fun clearRedo(work: File, key: String) = synchronized(redoLock) {\n        noted(emptyList())\n        val r = readRedo(work); if (r.remove(key)) writeRedo(work, r)', 1)),
     '清理侧也改了代数'),
    ('清理侧被摘', lambda d: d.__setitem__('segplan', d['segplan'].replace(
        'fun clearSegs(work: File, segs: Collection<Int>)', 'fun goneClearSegs(', 1)),
     '清理侧被摘'),
    ('seenMarkSeq 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'var seenMarkSeq = SegPlan.markSeq', 'var seenMarkSeq = 0L', 1)),
     'Producer 修复口径被削'),
    ('revive 整段被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '''                val markSeq = SegPlan.markSeq
                if (markSeq != seenMarkSeq) {
                    seenMarkSeq = markSeq
                    val revived = SegPlan.lastMarked.count { handledRedo.remove(it) }
''',
        '''                val markSeq = 0L
                if (false) {
                    val revived = 0
''', 1)), 'Producer 修复口径被削'),
    ('revive 不清抑制集', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val revived = SegPlan.lastMarked.count { handledRedo.remove(it) }',
        'val revived = SegPlan.lastMarked.count { handledRedo.contains(it) }', 1)),
     'Producer 修复口径被削'),
    ('revive 挪到 nextRedo 之后', lambda d: d.__setitem__('producer', d['producer'].replace(
        '                val markSeq = SegPlan.markSeq',
        '                val nextRedo = SegPlan.pending(work)\n                val markSeq = SegPlan.markSeq', 1)),
     'revive 没排在 nextRedo 之前'),
    ('REVIVED 日志被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_REVIVED"', '"SEG_REDO_DONE"', 1)), 'Producer 修复口径被削'),
    ('孤儿清理被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'else if (segChapter.getOrElse(j) { -1 } in mergedThisRun)',
        'else if (false)', 1)), 'Producer 修复口径被削'),
    ('STUCK 诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_STUCK"', '"SEG_REDO_DONE"', 1)), 'Producer 修复口径被削'),
    ('STUCK 节流被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'stuckRedoCount == 1 || stuckRedoCount % 12 == 0', 'true', 1)),
     'Producer 修复口径被削'),
    ('STUCK 注释被删', lambda d: d.__setitem__('producer', d['producer'].replace(
        'R400 口径首行 + 每 12 次汇总', '节流')), 'STUCK 节流注释被删'),
    ('handledRedo 抑制被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'j !in handledRedo &&', '', 1)), '老口径被削'),
    ('失败段重新 add 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'handledRedo.add(nextRedo)', '', 1)), '老口径被削'),
    ('chapterRedoLeft 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun chapterRedoLeft(ci: Int): Boolean =', 'fun goneRedoLeft(ci: Int): Boolean =', 1)),
     '老口径被削'),
    ('拼章 defer 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (chapterRedoLeft(ci)) { deferredChapters.add(ci); return }', '', 1)), '老口径被削'),
    ('主循环 redoSeg 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoSeg) handledRedo.add(i)', '', 1)), '老口径被削'),
    ('UI 标记入口被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'SegPlan.markSegs(w, idxs)', '', 1)), 'UI 标记入口被改'),
    ('复刻 revive 恒真', lambda d: d.__setitem__('self', d['self'].replace(
        'if revive and mark_seq_visible and seq != seen:', 'if True:')), '复刻行为探针'),
    ('复刻标记被改', lambda d: d.__setitem__('self', d['self'].replace(
        'marked = {94}                   #', 'marked = {93}                   #', 1)), '复刻行为探针'),
    ('证据时序被改', lambda d: d.__setitem__('self', d['self'].replace(
        "('SEG_136', 6120)", "('SEG_136', 100)")), '复刻行为探针'),
    ('界面提示证据被删', lambda d: d.__setitem__('self', d['self'].replace(
        "BLOCKED_HINT = '还有 1 段待重做，先重做完再拼'", "BLOCKED_HINT = ''")),
     '界面提示证据被删'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时', '已证明真机不再卡')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r452_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r452_verify.py --selftest', 'python3 scripts/r452_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r452_verify.py"', '', 1)), '现行清单漏登记'),
    ('AOCI 漏登记', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r452_verify.py[', 'gone452.py[', 1)), 'AOCI 漏登记'),
    ('版本号被改回', lambda d: d.__setitem__('version', '1.1.86\n'), '版本真值'),
    ('基线被偷改', lambda d: d.__setitem__('status', d['status'].replace(
        '用户真机基线 `1.1.93`', '用户真机基线 `1.1.86`', 1)), '真机基线被借本轮改掉'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R452', 'R000')), 'status'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R452', 'R000')), 'roadmap'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R452', 'R000')), 'readme'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R452', 'R000')), 'changelog'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R452', 'R000')), 'map'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R452', 'R000')), 'guide'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R452', 'R000')), 'fixlist'),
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
    print('R452 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R452 FAIL %d 项' % len(e))
        return 1
    print('R452 PASS · 新标记可覆盖 handledRedo 抑制 / 已拼章孤儿标记只清不重做 / '
          '卡住留可查真值 / 老口径零放宽 / 三态复刻与反向注入全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
