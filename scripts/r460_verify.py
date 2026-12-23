#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R460 · 1.1.96：多选重做「按序优先做完」+ 转圈只给真在做那一格。

12-23 用户接着 1.1.95 真机提的两条，逐条对码精密推演：

【问题一 · 后台调度交替】
「我选中了多个音频小块，选择重做，它是往后面推一个小块，然后再回去重做一个
小块，再往后推一个小块，再回去重做一个小块。多选了重做的小块，它应该按序、
优先把这些小块做完，再回去往前面推。」

读 Producer.kt 段收尾：R459 把 nextRedo 改成「同章内最早的标记段，无论前后」，
但那段仍是 `if (nextRedo != null)` 只做**一个**，做完 emit 回主阶段，控制权交还
`for ((i, a) in toSpeak.withIndex())`；主循环前进一格、那段收尾再挑下一个标记。
于是主循环新段与重做段严格交替：N 个标记 = 穿插 N 个新段，每段 2~3 分钟。
R297 当年禁的是「一段收尾里整批同步跑完、进度钉住、通知不刷、唤醒锁 30 分钟
不 touch」；R459 之后每段都有独立阶段帧 / 锚点 / touch / 完成节点，连续跑不会
再变成卡死。所以 R460 改成**批**：段边界起一个 while，每轮重新读 pending 挑同章
最早的可做标记，一段一段按段号顺序做完（每段 markBusy / emit / touch / DONE），
中途不把控制权交还主循环；批完（或失败打断）才统一切回主阶段一次。

【问题二 · 前端全部转圈】
「点了重做的小块变黄是对的，但它没在做，它就不需要再转圈。现在是点了重做的
小块变黄转圈，所有的都变黄转圈。」

读 ChapterHub.kt 格子渲染：旧条件 `sg.pendingRedo || sg.index == busyIndex` 进
CircularProgressIndicator。pendingRedo 来自 redoKeys（待办标记），同章多选 N 段就
有 N 个琥珀圈一起转，看着像 N 段同时在推理，实际后台一段一段按序做。
改成只认 `sg.index == busyIndex`（真值锚点，R459 批内每段 markBusy 会把它移到
正在重做的那一段），圈色仍按这一格是不是 pendingRedo 决定；其余黄格显数字。
变黄 = 已标记待重做；转圈 = 正在做。两种语义分开。

本脚本 = 逻辑测试：批调度行为复刻（含旧交替口径对拍）+ 转圈渲染判定复刻 +
阶段序列与源码声明顺序核对 + 反向注入。只读核对，不写回任何代码。
刻意不动：网格头「重做中 N 段」文案与图例、segBusyIndex / liveChapter 判定链、
2s 心跳、skip / covered / chapterSealed / R444 / 复活链 / 拼章登记、归档还原、
9 个发热方向。

能力边界：逻辑测试证「按序批调度」与「转圈落点」口径自洽，不等于 Kotlin
运行时 / 真机手感。
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sources():
    def rd(p):
        return (ROOT / p).read_text(encoding='utf-8')
    return {
        'producer': rd('app/src/main/java/com/tingben/app/core/Producer.kt'),
        'hub': rd('app/src/main/java/com/tingben/app/ChapterHub.kt'),
        'segplan': rd('app/src/main/java/com/tingben/app/core/SegPlan.kt'),
        'ci': rd('.github/workflows/ci.yml'),
        'r135': rd('scripts/r135_verify.py'),
        'status': rd('STATUS.md'),
        'changelog': rd('CHANGELOG.md'),
        'readme': rd('README.md'),
        'roadmap': rd('ROADMAP.md'),
        'map': rd('工程文件地图.md'),
        'aoci': rd('aoci.code.txt'),
        'version': rd('version.txt'),
    }


# ── 行为复刻：段边界挑「同章内最早的可做标记」 ────────────────────────────
def pick(pending, handled, cur_chapter, chapter_of, merged, sealed, drops, size):
    cand = [j for j in pending
            if 0 <= j < size and j not in handled
            and chapter_of.get(j, -1) == cur_chapter
            and chapter_of.get(j, -1) not in merged
            and chapter_of.get(j, -1) not in sealed
            and j not in drops]
    return min(cand) if cand else None


def batch_run(pending, i, handled, chapter_of, merged, sealed, drops, size,
              fail_at=None, cancel_after=None):
    """R460 新口径：段边界连续做完这批，再回主循环。

    返回 (执行顺序, 切回主阶段次数, 是否报 STUCK, 本批完成数, 打断原因)。
    执行顺序里 `('redo', j)` 与 `('main', k)` 混排即为交替（不允许）。
    """
    pending = set(pending)
    handled = set(handled)
    cur = chapter_of.get(i, -1)
    seq, done, last, picked, stopped = [], 0, -1, False, ''
    steps = 0
    while True:
        steps += 1
        if steps > 100:
            raise RuntimeError('批没有收敛')
        if cancel_after is not None and len(seq) >= cancel_after:
            stopped = 'cancel'
            break
        j = pick(pending, handled, cur, chapter_of, merged, sealed, drops, size)
        if j is None:
            break
        picked = True
        handled.add(j)
        seq.append(('redo', j))
        if fail_at is not None and j == fail_at:
            stopped = 'fail'
            break
        pending.discard(j)          # SegPlan.clearRedo
        done += 1
        last = j
    # 批完 / 被失败或取消打断，才统一切回主阶段一次
    back = 1 if (done > 0 or stopped) else 0
    suppressed = sorted(k for k in pending
                        if 0 <= k < size and k in handled
                        and chapter_of.get(k, -1) == cur)
    stuck = (not picked) and bool(suppressed)
    return seq, back, stuck, done, stopped, last


def old_alternating(pending, i, handled, chapter_of, merged, sealed, drops, size,
                    main_steps=6):
    """R459 旧口径对拍：每段收尾只做一个标记，中间夹一个主循环新段。"""
    pending = set(pending)
    handled = set(handled)
    cur = chapter_of.get(i, -1)
    seq = []
    for k in range(main_steps):
        seq.append(('main', i + k))
        j = pick(pending, handled, cur, chapter_of, merged, sealed, drops, size)
        if j is not None:
            handled.add(j)
            seq.append(('redo', j))
            pending.discard(j)
    return seq


# ── 行为复刻：格子转圈落点 ──────────────────────────────────────────────
def new_spinners(segs, busy_index):
    """新口径：只有真值锚点那一格转圈；返回 [(seg, 圈色)]。"""
    return [(sg, 'warn' if pending else 'primary')
            for sg, pending, _ in segs if sg == busy_index]


def old_spinners(segs, busy_index):
    """旧口径：所有 pendingRedo + busyIndex 都转圈。"""
    return [(sg, 'warn' if pending else 'primary')
            for sg, pending, _ in segs if pending or sg == busy_index]


CH = {k: 149 for k in range(0, 47)}          # 第 150 章 47 段
CH.update({k: 150 for k in range(47, 99)})   # 第 151 章


def A(**kw):
    d = dict(pending=set(), i=0, handled=set(), chapter_of=CH,
             merged=set(), sealed=set(), drops=set(), size=1960)
    d.update(kw)
    return d


# 名称, 参数, 期望重做顺序, 期望批完成数, 期望 STUCK
BATCH_CASES = [
    ('多选 3 段·主循环在第 0 段', A(pending={11, 20, 30}),
     [11, 20, 30], 3, False),
    ('多选 3 段·标记含当前段', A(pending={0, 11, 20}, i=0),
     [0, 11, 20], 3, False),
    ('乱序标记也按段号做', A(pending={30, 5, 20, 11}),
     [5, 11, 20, 30], 4, False),
    ('单标记（R459 今日场景）', A(pending={11}),
     [11], 1, False),
    ('无标记', A(), [], 0, False),
    ('全被抑制集挡住', A(pending={11, 20}, handled={11, 20}),
     [], 0, True),
    ('跨章标记不进本批', A(pending={11, 60}, i=0),
     [11], 1, False),
    ('固化章标记不进本批', A(pending={11}, i=0, sealed={149}),
     [], 0, False),
    ('本轮已拼章标记不进本批', A(pending={11}, i=0, merged={149}),
     [], 0, False),
    ('手工删除段不进本批', A(pending={11}, i=0, drops={11}),
     [], 0, False),
    ('越界标记不进本批', A(pending={99999}, i=0, size=1960),
     [], 0, False),
    ('中途失败即收批', dict(A(pending={11, 20, 30}), fail_at=20),
     [11, 20], 1, False),
]


def check(s):
    e = []
    pr, hub = s['producer'], s['hub']

    # ① R460 手写落盘的批调度与转圈链
    for tok in ('var redoBatchDone = 0',
                'var redoBatchLast = -1',
                'var redoBatchPicked = false',
                'var redoBatchStopped = false',
                # 全文另有一处 while (!cancelRequested) 是让路等待循环（R405），
                # 只盯字面量会被它顶成假绿，锚点带上批内首行。
                'while (!cancelRequested) {\n                    val nextRedo = SegPlan.pending(work)',
                'redoBatchPicked = true',
                'val redoLeft = SegPlan.pending(work).size',
                '"正在重做段 ${nextRedo + 1} · 还剩 $redoLeft 个待重做"',
                'redoBatchDone++',
                'redoBatchLast = nextRedo',
                'redoBatchStopped = true',
                'if (redoBatchDone > 0 || redoBatchStopped) {',
                '"已重做 $redoBatchDone 段（末段 ${redoBatchLast + 1}） · 继续往前做"',
                'if (!redoBatchPicked && suppressed.isNotEmpty() && !cancelRequested) {'):
        if tok not in pr:
            e.append('R460 批调度被削: ' + tok[:70])
    for tok in ('} else if (sg.index == busyIndex) {',
                'color = if (sg.pendingRedo) HubWarn else HubPrimary)'):
        if tok not in pr and tok not in hub:
            e.append('R460 转圈链被削: ' + tok[:70])
    # 旧口径不许回潮
    for tok in ('} else if (sg.pendingRedo || sg.index == busyIndex) {',
                'if (nextRedo != null && !cancelRequested) {',
                '"正在重做段 ${nextRedo + 1} · 做完立刻接着往前做"',
                '"已重做段 ${nextRedo + 1} · 继续往前做"',
                'if (nextRedo == null && suppressed.isNotEmpty() && !cancelRequested) {'):
        if tok in pr or tok in hub:
            e.append('R460 旧口径回潮: ' + tok[:70])

    # ② R297 禁令不许破：批内每段必须有独立阶段帧 / 锚点 / touch / 完成节点
    # 全文 1511 行另有一个让路等待 while（R405），从它切会连带把主循环路径
    # 的 SEG_REDO_DONE 算进「批内反馈」，探针被顶成假绿。锚点带批内首行。
    batch_start = pr.find('while (!cancelRequested) {\n                    val nextRedo = SegPlan.pending(work)')
    body = pr[batch_start:pr.find('// 批做完（或被失败打断）')]
    if batch_start < 0:
        e.append('批循环起点找不到')
    for tok in ('markBusy(nextRedo)', 'emit("正在重做小块"',
                'ProduceService.touch(c.applicationContext, "重做段 ${nextRedo + 1}")',
                'SegPlan.clearRedo(work, "seg:$nextRedo")',
                '"SEG_REDO_DONE"', '"SEG_REDO_FAIL"', '"SEG_REDO_CANCELLED"',
                'chapterProgress = chapterSnapshot, busySeg = nextRedo)'):
        if tok not in body:
            e.append('R297 禁令被破·批内缺逐段反馈: ' + tok[:60])
    if 'val backlog = SegPlan.pending(work)' in pr:
        e.append('R297 整批同步重做回潮')

    # ③ 顺序：批结束统一回主阶段，且只有一次；复活检查在批之前；STUCK 在批之后
    a = pr.find('val markSeq = SegPlan.markSeq')
    b = pr.find('var redoBatchDone = 0')
    c = pr.find('if (redoBatchDone > 0 || redoBatchStopped) {')
    d = pr.find('if (!redoBatchPicked && suppressed.isNotEmpty()')
    if min(a, b, c, d) < 0 or not (a < b < c < d):
        e.append('批调度声明顺序被挪动')
    if pr.count('markBusy(i)\n                    emit("正在生成声音", i + 1') < 1:
        e.append('批后回位帧被摘')

    # ④ 盘清后刻意不动的判定链（一条不放宽）
    for tok in ('val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&',
                'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {',
                '"RESUME_TARGET"',
                'val redoSeg = !sealedCi && "seg:$i" in SegPlan.pending(work)',
                '"SEG_REDO_REVIVED"',
                '"SEG_ANCHOR"',
                'if (redoSeg) emit("正在重做小块", _state.value.done, annotated.size,',
                '"已重做段 ${i + 1} · 继续往前做"',
                '"seg=${i + 1} · ${wav.length()} 字节 · src=main"',
                'val suppressed = pendingAfter'):
        if tok not in pr:
            e.append('Producer 判定链被动了: ' + tok[:70])
    for tok in ('val liveChapter: Int? = if (bookRunning) {',
                'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
                'delay(2000); beatTick++',
                'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"',
                'SegPlan.markSegs(w, idxs)',
                'if (busyHere && sameChapter)',
                'else if (redoing > 0) "重做中 $redoing 段" else "正在往下做",',
                '"重做中" to HubWarn'):
        if tok not in hub:
            e.append('UI 判定链被动了: ' + tok[:70])

    # ⑤ 逻辑测试一：批调度场景矩阵
    for name, kw, want_seq, want_done, want_stuck in BATCH_CASES:
        seq, back, stuck, done, stopped, last = batch_run(**kw)
        got = [j for kind, j in seq if kind == 'redo']
        if got != want_seq:
            e.append('批调度复刻不符 %s: %s != %s' % (name, got, want_seq))
        if any(kind == 'main' for kind, _ in seq):
            e.append('批内混入主循环新段（交替回潮）: ' + name)
        if done != want_done:
            e.append('批完成数不符 %s: %s != %s' % (name, done, want_done))
        if stuck != want_stuck:
            e.append('STUCK 判据不符 %s: %s != %s' % (name, stuck, want_stuck))
        # 批做完 / 被失败打断才统一切回主阶段一次
        if back != (1 if (want_done > 0 or stopped) else 0):
            e.append('回主阶段帧数不符 %s' % name)
    # 旧口径确实交替，新口径不交替
    alt = old_alternating(pending={11, 20, 30}, i=0, handled=set(),
                          chapter_of=CH, merged=set(), sealed=set(),
                          drops=set(), size=1960, main_steps=3)
    kinds = [k for k, _ in alt]
    if kinds != ['main', 'redo', 'main', 'redo', 'main', 'redo']:
        e.append('旧交替口径未复刻')
    r460 = batch_run(**A(pending={11, 20, 30}))[0]
    if [k for k, _ in r460] != ['redo', 'redo', 'redo']:
        e.append('新口径仍在交替')

    # ⑥ 逻辑测试二：转圈渲染判定矩阵
    #  (名称, 段列表[(index, pendingRedo, hasAudio)], 真值锚点, 期望新转圈段号, 期望旧转圈段号)
    segs3 = [(5, True, True), (11, True, True), (20, True, True), (30, False, False)]
    SPIN_CASES = [
        ('多选 3 段·正在做中段', segs3, 11, [11], [5, 11, 20]),
        ('多选 3 段·正在做首段', segs3, 5, [5], [5, 11, 20]),
        ('多选 3 段·正在做末段', segs3, 20, [20], [5, 11, 20]),
        ('多选 3 段·锚点在非标记段', segs3, 30, [30], [5, 11, 20, 30]),
        ('无标记·正常合成', [(k, False, k < 3) for k in range(6)], 3, [3], [3]),
        ('单标记·正在做它', [(5, True, True)], 5, [5], [5]),
        ('单标记·还没轮到', [(5, True, True), (6, False, False)], 6, [6], [5, 6]),
        ('锚点不在本章', segs3, 999, [], [5, 11, 20]),
    ]
    for name, segs, busy, want_new, want_old in SPIN_CASES:
        got_new = [x for x, _ in new_spinners(segs, busy)]
        got_old = [x for x, _ in old_spinners(segs, busy)]
        if got_new != want_new:
            e.append('转圈新口径不符 %s: %s != %s' % (name, got_new, want_new))
        if got_old != want_old:
            e.append('转圈旧口径复刻不符 %s: %s != %s' % (name, got_old, want_old))
    # 圈色：正在重做的标记段用琥珀，正常合成段用主色
    if new_spinners(segs3, 11)[0][1] != 'warn':
        e.append('重做圈色不是琥珀')
    if new_spinners([(30, False, False)], 30)[0][1] != 'primary':
        e.append('正常合成圈色不是主色')
    # 变黄的格子数不变（颜色语义没被吞）
    if sum(1 for _, p, _ in segs3 if p) != 3:
        e.append('黄格计数复刻错')

    # ⑦ CI / 清单 / 文档 / 版本
    if s['ci'].count('scripts/r460_verify.py') < 2:
        e.append('CI 没挂 r460 守门')
    if 'r460_verify.py' not in s['r135']:
        e.append('现行清单没收 r460_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'), ('aoci', 'aoci.code')):
        if 'R460' not in s[k]:
            e.append(name + ' 没登记 R460')
    try:
        ver = tuple(int(x) for x in s['version'].strip().split('.'))
    except Exception:
        ver = (0, 0, 0)
    if ver < (1, 1, 96):
        e.append('版本真值低于 R460 基线')
    if '能力边界：逻辑测试证「按序批调度」与「转圈落点」口径自洽' not in \
            pathlib.Path(__file__).read_text(encoding='utf-8'):
        e.append('能力边界被摘')
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ('退回单段 if', lambda d: d.__setitem__('producer', d['producer'].replace(
        'while (!cancelRequested) {\n                    val nextRedo = SegPlan.pending(work)',
        'if (!cancelRequested) {\n                    val nextRedo = SegPlan.pending(work)', 1)), 'R460 批调度被削'),
    ('批完成计数被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'redoBatchDone++', '', 1)), 'R460 批调度被削'),
    ('批末段记录被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'redoBatchLast = nextRedo', '', 1)), 'R460 批调度被削'),
    ('失败即收批被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'redoBatchStopped = true', '', 1)), 'R460 批调度被削'),
    ('批后回位帧被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoBatchDone > 0 || redoBatchStopped) {', 'if (false) {', 1)),
     'R460 批调度被削'),
    ('批内剩余数被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val redoLeft = SegPlan.pending(work).size', 'val redoLeft = 0', 1)),
     'R460 批调度被削'),
    ('批内文案回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"正在重做段 ${nextRedo + 1} · 还剩 $redoLeft 个待重做"',
        '"正在重做段 ${nextRedo + 1} · 做完立刻接着往前做"', 1)),
     'R460 旧口径回潮'),
    ('STUCK 退回 nextRedo', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (!redoBatchPicked && suppressed.isNotEmpty() && !cancelRequested) {',
        'if (nextRedo == null && suppressed.isNotEmpty() && !cancelRequested) {', 1)),
     'R460 旧口径回潮'),
    ('批内逐段锚点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'markBusy(nextRedo)', '', 1)), 'R297 禁令被破'),
    ('批内逐段 touch 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'ProduceService.touch(c.applicationContext, "重做段 ${nextRedo + 1}")', '', 1)),
     'R297 禁令被破'),
    ('批内完成节点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'EventLog.log(EventLog.Kind.PIPELINE, "SEG_REDO_DONE",\n                            "seg=${nextRedo + 1} · ${wj.length()} 字节")',
        'EventLog.log(EventLog.Kind.PIPELINE, "SEG_OK", "")', 1)), 'R297 禁令被破'),
    ('R297 整批同步回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val curChapter = segChapter.getOrElse(i) { -1 }',
        'val backlog = SegPlan.pending(work)\n                val curChapter = segChapter.getOrElse(i) { -1 }', 1)),
     'R297 整批同步重做回潮'),
    ('转圈退回全黄', lambda d: d.__setitem__('hub', d['hub'].replace(
        '} else if (sg.index == busyIndex) {', '} else if (sg.pendingRedo || sg.index == busyIndex) {', 1)),
     'R460 旧口径回潮'),
    ('转圈只认标记', lambda d: d.__setitem__('hub', d['hub'].replace(
        '} else if (sg.index == busyIndex) {', '} else if (sg.pendingRedo) {', 1)),
     'R460 转圈链被削'),
    ('圈色判定被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'color = if (sg.pendingRedo) HubWarn else HubPrimary)', 'color = HubPrimary)', 1)),
     'R460 转圈链被削'),
    ('网格头文案被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'else if (redoing > 0) "重做中 $redoing 段" else "正在往下做",',
        'else "正在往下做",', 1)), 'UI 判定链被动了'),
    ('图例被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"重做中" to HubWarn', '"待重做" to HubWarn', 1)), 'UI 判定链被动了'),
    ('skip 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already', 1)),
     'Producer 判定链被动了'),
    ('复活链被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_REVIVED"', '"SEG_REDO_OLD"', 1)), 'Producer 判定链被动了'),
    ('主循环完成文案被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"已重做段 ${i + 1} · 继续往前做"', '"正在重做段 ${i + 1}"', 1)),
     'Producer 判定链被动了'),
    ('推理前阶段被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoSeg) emit("正在重做小块", _state.value.done, annotated.size,',
        'if (false) emit("正在重做小块", _state.value.done, annotated.size,', 1)),
     'Producer 判定链被动了'),
    ('转圈判定链被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
        'val segBusyIndex = remember(chapterSegs)', 1)), 'UI 判定链被动了'),
    ('心跳被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(200); beatTick++', 1)), 'UI 判定链被动了'),
    ('同章提示被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'if (busyHere && sameChapter)', 'if (busyHere)', 1)), 'UI 判定链被动了'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r460_verify.py', 'scripts/r459_verify.py')), 'CI 没挂 r460 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r460_verify.py"', '"r459_verify.py"', 1)), '现行清单没收 r460_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R460', 'R000')), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R460', 'R000')), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R460', 'R000')), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R460', 'R000')), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R460', 'R000')), '工程文件地图 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R460', 'R000')), 'aoci.code 没登记'),
    ('版本回退', lambda d: d.__setitem__('version', '1.1.94\n'), '版本真值低于 R460 基线'),
]


def selftest():
    base = sources()
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        if not any(expect in x for x in got):
            failed.append((name, expect, got[:3]))
        else:
            print('  OK  ', name)
    print('R460 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R460 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R460 PASS · 多选重做逻辑测试：批调度 %d 组（含旧交替对拍）/ '
          '转圈判定 %d 组 / R297 逐段反馈 / 顺序核对 / 反向注入全绿' %
          (len(BATCH_CASES), 8))
    sys.exit(0)
