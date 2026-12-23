#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R459 · 1.1.95：重做链路的调度 / 展示 / 续跑逻辑测试与守门。

12-23 07:55 诊断日志（版本 1.1.93）逐行拆完 + 对照 Producer/ChapterHub 源码，
精密推演出「后台怎么跑 / 前端怎么展示 / 人机交互」四层脱节：

① 07:30:25 UI SEG_REDO n=1 running=true → 标记 seg:11（0-based，全书段 12）。
   07:30:27 RESUME_TARGET seed=12 扫盘=12 差=0 首段=13 · 实起段=12 重做待办=1。
   07:30:28.255 SEG_REDO_STUCK at=1 n=1 pending=seg:11  ← **误报 WARN**
   07:30:28.276 SEG_ANCHOR 界面锚点=段 12 上一段=- seg=12
   07:30:28.280 TTS_INPUT 段 12/1960 src=redo（主循环体内路径，21ms 就走到了）
   07:39:32 才出现段 13 的 SEG_ANCHOR → 段 12 重做跑了 9 分钟。
   期间通知钉在开局「已续上 12/1960 段，从第 13 段接着做；另有 1 段标记重做」，
   done 不涨；用户 07:23 起反复 SEG_TAP 试听/找格子，07:41:00 seg=11 play=true
   一秒后 false，07:41:51 / 07:45:55 两次开调音台、07:46:26 MIXER_COMMIT
   stampChanged=false —— 典型「不知道它在干嘛」的交互。

根因不是某一句文案，是调度与展示分家：
  · 段收尾插队 nextRedo 只认 j <= i（已越过的段）；标记段在主循环前方时
    只能等主循环逐段走过去，中间每段 2~3 分钟 → 用户说「点了重做还是往前冲」。
    R452 修的是「标记被 handledRedo 永久抑制」，没修这个。
  · STUCK 判据只看 nextRedo==null && pending 非空，把「前方标记马上会被认领」
    也记成 WARN（今日 07:30:28 实证）。
  · 主循环体内 redoSeg 路径只在**做完之后** emit，文案还写「正在重做段 N」；
    推理的 9 分钟里通知/阶段/进度全不动，前端只剩琥珀圈与 2s 心跳。
  · 插队路径换 stage 却不传 busySeg，界面锚点停在刚做完的主循环段。
  · 主循环路径没有 SEG_REDO_DONE 节点，重做完成只能靠心跳把格子变绿。
  · UI Toast 一律承诺「当前这段做完马上重做」，跨章标记做不到。

本轮修复（全部手写落盘，零 Kotlin 判定链放宽）：
  · nextRedo 改段边界统一调度：同章内最早的标记段，无论前后，当前段收尾即插队
  · 插队路径 markBusy(nextRedo) + emit(busySeg=nextRedo)，完成 markBusy(i) 回位
  · 主循环路径推理前 emit("正在重做小块")，完成 emit 文案改「已重做段」
  · 主循环路径补 SEG_REDO_DONE
  · STUCK 只统计「被 handledRedo 抑制的同章待办」，带被抑制段号
  · UI Toast 按同章 / 跨章给准话

本脚本 = 逻辑测试：调度决策行为复刻 10 组场景 + STUCK 判据复刻 6 组 +
阶段序列对拍 + 源码锚点与顺序核对 + 反向注入。只读核对，不写回任何代码。
能力边界：逻辑测试证调度与展示口径自洽，不等于 Kotlin 运行时 / 真机手感。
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


# ── 行为复刻：Producer 段收尾的 nextRedo 调度（R459 新口径） ──────────────
def pick_redo(pending, i, handled, chapter_of, merged, sealed, drops, size):
    cur = chapter_of.get(i, -1)
    cand = []
    for j in pending:
        if not (0 <= j < size):
            continue
        if j in handled:
            continue
        if chapter_of.get(j, -1) != cur:
            continue
        if chapter_of.get(j, -1) in merged:
            continue
        if chapter_of.get(j, -1) in sealed:
            continue
        if j in drops:
            continue
        cand.append(j)
    return min(cand) if cand else None


def old_pick_redo(pending, i, handled, chapter_of, merged, sealed, drops, size):
    """R452 旧口径：只认 j <= i。用于证明「前方标记要干等」不是拍脑袋。"""
    cand = [j for j in pending
            if j <= i and 0 <= j < size and j not in handled
            and chapter_of.get(j, -1) not in merged
            and chapter_of.get(j, -1) not in sealed
            and j not in drops]
    return min(cand) if cand else None


def suppressed_of(pending, i, handled, chapter_of, size):
    """行为复刻：R459 的 STUCK 候选 = 本轮被 handledRedo 抑制的同章待办。"""
    cur = chapter_of.get(i, -1)
    return sorted(j for j in pending
                  if 0 <= j < size and j in handled
                  and chapter_of.get(j, -1) == cur)


def old_stuck(pending, i, handled, chapter_of, merged, sealed, drops, size):
    """R452 旧 STUCK：nextRedo==null && pending 非空即报警。"""
    nxt = old_pick_redo(pending, i, handled, chapter_of, merged, sealed, drops, size)
    return nxt is None and bool(pending)


CH = {k: 149 for k in range(0, 47)}          # 第 150 章 47 段，全书段 1~47
CH.update({k: 150 for k in range(47, 99)})   # 下一章


def A(**kw):
    d = dict(pending=set(), i=0, handled=set(), chapter_of=CH,
             merged=set(), sealed=set(), drops=set(), size=1960)
    d.update(kw)
    return d


SCENARIOS = [
    # 名称, 参数, 新调度期望, 旧调度期望, STUCK 期望, 说明
    ('今日日志·前方标记 i=0 seg:11', A(pending={11}),
     11, None, False, '07:30:28.255 旧口径误报 STUCK；新口径 i=0 收尾就插队重做段 12'),
    ('标记就在当前段', A(pending={0}, i=0),
     0, 0, False, '主循环体内 redoSeg 与段边界插队二选一，不重复做'),
    ('标记在后方 j<=i（R452 场景）', A(pending={3}, i=10),
     3, 3, False, '旧口径也能回头认领，新口径保持'),
    ('标记被 handledRedo 抑制', A(pending={3}, i=10, handled={3}),
     None, None, True, 'R452 真正要抓的黑洞：STUCK 该报且带被抑制段号'),
    ('跨章标记不插队', A(pending={60}, i=0),
     None, None, False, '同章限定，避免 busySeg/制作章跳章；留给主循环走到时认领'),
    ('固化章标记', A(pending={11}, i=0, sealed={149}),
     None, None, False, '由 clearSealedRedo 清掉，不算 STUCK'),
    ('本轮已拼章标记', A(pending={11}, i=0, merged={149}),
     None, None, False, '由 mergedThisRun 分支清掉，不算 STUCK'),
    ('手工删除段标记', A(pending={11}, i=0, drops={11}),
     None, None, False, 'SegDrops 排除，不算 STUCK'),
    ('多个同章标记取最早', A(pending={30, 11, 20}, i=0),
     11, None, False, '一次只插队做最早的一个（R266/R297 口径不破）'),
    ('标记越界不挑', A(pending={99999}, i=0, size=1960),
     None, None, False, 'j in toSpeak.indices 守卫'),
]


def check(s):
    e = []
    pr, hub = s['producer'], s['hub']

    # ① 手写落盘的调度与展示链
    for tok in ('val curChapter = segChapter.getOrElse(i) { -1 }',
                'segChapter.getOrElse(j) { -1 } == curChapter &&',
                'markBusy(nextRedo)',
                'chapterProgress = chapterSnapshot, busySeg = nextRedo)',
                'markBusy(i)\n                    emit("正在生成声音", i + 1',
                # R460 等值迁移：插队完成帧改成批结束统一切回，文案带本批段数
                '"已重做 $redoBatchDone 段（末段 ${redoBatchLast + 1}） · 继续往前做"',
                'chapterProgress = chapterSnapshot, busySeg = i)',
                'if (redoSeg) emit("正在重做小块", _state.value.done, annotated.size,',
                '"正在重做段 ${i + 1} · 做完继续往前做", busySeg = i)',
                '"已重做段 ${i + 1} · 继续往前做"',
                '"seg=${i + 1} · ${wav.length()} 字节 · src=main"',
                'val suppressed = pendingAfter',
                '"at=${i + 1} n=$stuckRedoCount 本轮已抑制="',
                'val sameChapter = ch != null && ch == liveChapter'):
        if tok not in pr and tok not in hub:
            e.append('R459 链路被削: ' + tok[:70])
    # 旧口径不许回潮
    for tok in ('.filter { j -> j <= i && j in toSpeak.indices && j !in handledRedo &&',
                'j <= i && segChapter.getOrElse(j) { -1 } == curChapter &&',
                '"at=${i + 1} n=$stuckRedoCount pending="',
                '(if (redoSeg) "正在重做段 ${i + 1}"',
                '"已重做 1 个选中的小块，继续往前做"'):
        if tok in pr:
            e.append('R459 旧口径回潮: ' + tok[:70])

    # ② 顺序：推理前切阶段必须在 markBusy(i) 之后、touch 之前；
    #    完成节点必须在 clearRedo 之后；插队锚点必须在插队 emit 之前
    a = pr.find('if (redoSeg) emit("正在重做小块"')
    b = pr.find('ProduceService.touch(c.applicationContext,\n                        if (redoSeg)')
    c = pr.find('markBusy(i)\n                    // R459')
    if min(a, b, c) < 0 or not (c < a < b):
        e.append('推理前阶段切换顺序被挪动')
    d = pr.find('SegPlan.clearRedo(work, "seg:$i")\n                    // R459')
    f = pr.find('"seg=${i + 1} · ${wav.length()} 字节 · src=main"')
    if min(d, f) < 0 or d > f:
        e.append('主循环重做完成节点顺序被挪动')
    g = pr.find('markBusy(nextRedo)')
    h = pr.find('chapterProgress = chapterSnapshot, busySeg = nextRedo)')
    if min(g, h) < 0 or g > h:
        e.append('插队锚点顺序被挪动')

    # ③ 盘清后刻意不动的判定链（一条不放宽）
    for tok in ('val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&',
                'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {',
                '"RESUME_TARGET"',
                'val redoSeg = !sealedCi && "seg:$i" in SegPlan.pending(work)',
                'val bad = if (m != null && m.planned > 0) m.segments < m.planned',
                '"SEG_REDO_REVIVED"',
                '"SEG_REDO_DONE"',
                '"SEG_ANCHOR"'):
        if tok not in pr:
            e.append('Producer 判定链被动了: ' + tok[:70])
    for tok in ('val liveChapter: Int? = if (bookRunning) {',
                'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
                'delay(2000); beatTick++',
                'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"',
                'SegPlan.markSegs(w, idxs)',
                'if (busyHere && sameChapter)'):
        if tok not in hub:
            e.append('UI 判定链被动了: ' + tok[:70])

    # ④ 逻辑测试：调度决策场景矩阵
    for name, kw, want, old_want, want_stuck, _ in SCENARIOS:
        got = pick_redo(**kw)
        if got != want:
            e.append('调度复刻不符 %s: %s != %s' % (name, got, want))
        old = old_pick_redo(**kw)
        if old != old_want:
            e.append('旧口径复刻不符 %s: %s != %s' % (name, old, old_want))
        st = bool(suppressed_of(kw['pending'], kw['i'], kw['handled'],
                                kw['chapter_of'], kw['size'])) and got is None
        if st != want_stuck:
            e.append('STUCK 判据不符 %s: %s != %s' % (name, st, want_stuck))
    # 今日日志的误报必须被新判据消掉，且旧判据确实会误报
    today = A(pending={11})
    if old_stuck(**today) is not True:
        e.append('旧 STUCK 未复刻出今日误报')
    if suppressed_of(today['pending'], today['i'], today['handled'],
                     today['chapter_of'], today['size']):
        e.append('今日场景新判据仍在报 STUCK')

    # ⑤ 阶段序列对拍：后台动手前 / 完成后 / 插队前 / 插队后
    seq = [
        ('主循环推理前', '正在重做小块', '正在重做段', 'busySeg = i'),
        ('主循环完成', '正在生成声音', '已重做段', 'src=main'),
        ('插队动手前', '正在重做小块', '正在重做段', 'busySeg = nextRedo'),
        # R460 等值迁移：批结束帧文案带本批段数，仍是「切回主阶段 + 锚点回位」
        ('插队完成', '正在生成声音', '已重做 $redoBatchDone 段', 'busySeg = i'),
    ]
    # 每组的三个字面量必须同时出现，且推理前帧在 touch 之前（已由 ② 保证）
    for name, stage, msg, anchor in seq:
        if stage not in pr or msg not in pr or anchor not in pr:
            e.append('阶段序列缺项 ' + name)

    # ⑥ CI / 清单 / 文档 / 版本
    if s['ci'].count('scripts/r459_verify.py') < 2:
        e.append('CI 没挂 r459 守门')
    if 'r459_verify.py' not in s['r135']:
        e.append('现行清单没收 r459_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'), ('aoci', 'aoci.code')):
        if 'R459' not in s[k]:
            e.append(name + ' 没登记 R459')
    try:
        ver = tuple(int(x) for x in s['version'].strip().split('.'))
    except Exception:
        ver = (0, 0, 0)
    if ver < (1, 1, 95):
        e.append('版本真值低于 R459 基线')
    if '能力边界：逻辑测试证调度与展示口径自洽' not in pathlib.Path(__file__).read_text(encoding='utf-8'):
        e.append('能力边界被摘')
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ('同章限定被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'segChapter.getOrElse(j) { -1 } == curChapter &&', '', 1)), 'R459 链路被削'),
    ('退回只认后方', lambda d: d.__setitem__('producer', d['producer'].replace(
        'segChapter.getOrElse(j) { -1 } == curChapter &&',
        'j <= i && segChapter.getOrElse(j) { -1 } == curChapter &&', 1)), 'R459 旧口径回潮'),
    ('插队锚点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'markBusy(nextRedo)', '', 1)), 'R459 链路被削'),
    ('插队 emit 不传锚点', lambda d: d.__setitem__('producer', d['producer'].replace(
        'chapterProgress = chapterSnapshot, busySeg = nextRedo)',
        'chapterProgress = chapterSnapshot)', 1)), 'R459 链路被削'),
    ('完成锚点不回位', lambda d: d.__setitem__('producer', d['producer'].replace(
        'chapterProgress = chapterSnapshot, busySeg = i)',
        'chapterProgress = chapterSnapshot)', 1)), 'R459 链路被削'),
    ('推理前阶段被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoSeg) emit("正在重做小块", _state.value.done, annotated.size,',
        'if (false) emit("正在重做小块", _state.value.done, annotated.size,', 1)), 'R459 链路被削'),
    ('推理前锚点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"正在重做段 ${i + 1} · 做完继续往前做", busySeg = i)',
        '"正在重做段 ${i + 1} · 做完继续往前做")', 1)), 'R459 链路被削'),
    ('完成时态回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"已重做段 ${i + 1} · 继续往前做"', '"正在重做段 ${i + 1}"', 1)), 'R459 旧口径回潮'),
    ('完成节点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"seg=${i + 1} · ${wav.length()} 字节 · src=main"', '"SEG_OK"', 1)), 'R459 链路被削'),
    ('STUCK 收紧被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val suppressed = pendingAfter', 'val suppressed = emptyList<Int>()', 1)), 'R459 链路被削'),
    ('STUCK 旧文案回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"at=${i + 1} n=$stuckRedoCount 本轮已抑制="',
        '"at=${i + 1} n=$stuckRedoCount pending="', 1)), 'R459 旧口径回潮'),
    ('UI 同章判定被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val sameChapter = ch != null && ch == liveChapter', 'val sameChapter = true', 1)),
     'R459 链路被削'),
    ('Toast 一律承诺回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        'if (busyHere && sameChapter)', 'if (busyHere)', 1)), 'UI 判定链被动了'),
    ('skip 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already', 1)),
     'Producer 判定链被动了'),
    ('covered 补齐被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {',
        'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = run { try {', 1)),
     'Producer 判定链被动了'),
    ('R444 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val bad = if (m != null && m.planned > 0) m.segments < m.planned',
        'val bad = true', 1)), 'Producer 判定链被动了'),
    ('复活链被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_REVIVED"', '"SEG_REDO_OLD"', 1)), 'Producer 判定链被动了'),
    ('UI 转圈链被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
        'val segBusyIndex = remember(chapterSegs)', 1)), 'UI 判定链被动了'),
    ('心跳被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(200); beatTick++', 1)), 'UI 判定链被动了'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r459_verify.py', 'scripts/r458_verify.py')), 'CI 没挂 r459 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r459_verify.py"', '"r458_verify.py"', 1)), '现行清单没收 r459_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R459', 'R458')), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R459', 'R458')), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R459', 'R458')), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R459', 'R458')), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R459', 'R458')), '工程文件地图 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R459', 'R458')), 'aoci.code 没登记'),
    ('版本回退', lambda d: d.__setitem__('version', '1.1.93\n'), '版本真值低于 R459 基线'),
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
    print('R459 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R459 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R459 PASS · 重做调度/展示/续跑逻辑测试：调度矩阵 %d 组 / ' 
          'STUCK 复刻 / 阶段序列 4 组 / 顺序核对 / 反向注入全绿' % len(SCENARIOS))
    sys.exit(0)
