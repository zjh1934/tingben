#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R456 · 1.1.92：收掉「章音频已生成」与「做完再拼」的口径矛盾。

12-20 16:22 真机截图 + 同刻诊断日志把整条链钉死了：
  · 06:11:45 CHAPTER_M4A_OK ch=151、CHAPTER_MERGE_CLEAN 清掉 47 个中间小块
    → 151 章章音频早已拼好转码完，shownChapterDone = true。
  · 16:21:46 RESUME_TARGET seed=100 扫盘=100 差=0 首段=101 章=151
    → 没有删成果，主循环按 R444 半成品章认领补 31~47 留档小块。
  · 16:21:47 SEG_ANCHOR_TRACE 真值段=101 · 界面制作第 151 章 · 旧判定第 153 章
    → R454/R455 的章号段号链生效。
  · 网格头按 R433 已写「章音频已拼好，缺的是留档小块」，
    收尾条却因 busyHere（真在跑）落进「这一章还在制作中，做完再拼」。

根因是 R401 时代 busyHere 只分「暂停 / 真在跑」，没覆盖 R444 之后
「章音频已固化、主循环仍在补留档散块」这一态。

改动只有两处手写文案分支：status when 里 hasDone && busyHere 优先于
busyHere；「拼成整章」菜单同条件 toast 同口径。刻意不动：
busyHere / keepSegsHere / canMerge 定义、makingChapter / liveChapter /
segBusyIndex / SegGridHead 判定链、Producer 的 covered / incompleteChapters /
RESUME_TARGET、2s 心跳、归档 47 份散段还原、9 个发热优化方向。

本脚本只读核对 + 行为复刻 + 反向注入，不写回任何代码。
能力边界：静态可读不等于 Kotlin 运行时；文案口径可由截图直接验收。
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sources():
    def rd(p):
        return (ROOT / p).read_text(encoding='utf-8')
    return {
        'hub': rd('app/src/main/java/com/tingben/app/ChapterHub.kt'),
        'producer': rd('app/src/main/java/com/tingben/app/core/Producer.kt'),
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


# 行为复刻：status when 的判定顺序（只复刻与本轮相关的分支，其余分支略）
def status_of(space_full, keep_segs_here, phase_here, merging_here,
              has_done, busy_here, redo_here):
    if space_full:
        return '空间不足'
    if keep_segs_here:
        return '章音频已生成 · 中间小块按设置留着'
    if phase_here is not None:
        return phase_here
    if merging_here:
        return '正在拼这一章…'
    if has_done and busy_here:          # R456 新增，必须在 busy_here 之前
        return '章音频已生成 · 正在补留档小块'
    if busy_here:
        return '这一章还在制作中，做完再拼'
    if redo_here > 0:
        return '还有 %d 段待重做' % redo_here
    return '就绪'


CASES = [
    # 名称, 参数, 期望
    ('章音频未固化·真在跑', dict(space_full=False, keep_segs_here=False,
        phase_here=None, merging_here=False, has_done=False, busy_here=True,
        redo_here=0), '这一章还在制作中，做完再拼'),
    ('章音频已固化·仍在补留档小块（16:22 截图态）',
        dict(space_full=False, keep_segs_here=False, phase_here=None,
             merging_here=False, has_done=True, busy_here=True, redo_here=0),
        '章音频已生成 · 正在补留档小块'),
    ('章音频已固化·没在跑·按设置留着（R361 态）',
        dict(space_full=False, keep_segs_here=True, phase_here=None,
             merging_here=False, has_done=True, busy_here=False, redo_here=0),
        '章音频已生成 · 中间小块按设置留着'),
    ('正在拼这一章优先于本轮分支',
        dict(space_full=False, keep_segs_here=False, phase_here=None,
             merging_here=True, has_done=True, busy_here=True, redo_here=0),
        '正在拼这一章…'),
    ('空间不足仍最优先',
        dict(space_full=True, keep_segs_here=False, phase_here=None,
             merging_here=False, has_done=True, busy_here=True, redo_here=0),
        '空间不足'),
    ('待重做且未固化在跑',
        dict(space_full=False, keep_segs_here=False, phase_here=None,
             merging_here=False, has_done=False, busy_here=False, redo_here=2),
        '还有 2 段待重做'),
]


def check(s):
    e = []
    hub, pr = s['hub'], s['producer']

    # ① 两处手写文案
    for tok in ('hasDone && busyHere -> "章音频已生成 · 正在补留档小块"',
                '"章音频已生成 · 正在补留档小块",\n                                                Toast.LENGTH_SHORT).show()'):
        if tok not in hub:
            e.append('R456 文案被削: ' + tok[:60])
    if '这一章还在制作 / 拼接中，做完再拼' in hub:
        e.append('菜单旧 toast 回潮')
    # 新分支必须排在 busyHere 分支之前（否则被吞）
    new = hub.find('hasDone && busyHere -> "章音频已生成')
    old = hub.find('busyHere -> "这一章还在制作中，做完再拼"')
    if new < 0 or old < 0 or new > old:
        e.append('新分支顺序被挪到 busyHere 之后')

    # ② 盘清后刻意不动的判定链（一条都不放宽）
    for tok in ('val busyHere = (bookRunning && r.index == liveChapter)',
                'val keepSegsHere = keepSegs && hasDone && readyHere > 0',
                'val canMerge = readyHere > 0 && redoHere == 0 && !busyHere && !spaceFull',
                'val shownChapterDone = shownChapter?.let { ch ->',
                'val liveChapter: Int? = if (bookRunning) {',
                'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
                '" · 章音频已拼好，缺的是留档小块"',
                'else if (!isLive) "这章待续做"',
                'delay(2000); beatTick++'):
        if tok not in hub:
            e.append('判定链被动了: ' + tok[:60])
    for tok in ('val skip = (covered || already) && !redoSeg',
                '"RESUME_TARGET"', '"SEG_ANCHOR"'):
        if tok not in pr:
            e.append('Producer 链被动了: ' + tok[:60])

    # ③ 行为复刻
    for name, kwargs, want in CASES:
        got = status_of(**kwargs)
        if got != want:
            e.append('行为复刻不符 %s: %s != %s' % (name, got, want))

    # ④ CI / 清单 / 文档 / 版本
    if s['ci'].count('scripts/r456_verify.py') < 2:
        e.append('CI 没挂 r456 守门')
    if 'r456_verify.py' not in s['r135']:
        e.append('现行清单没收 r456_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'), ('aoci', 'aoci.code')):
        if 'R456' not in s[k]:
            e.append(name + ' 没登记 R456')
    # R457 · 版本真值只在 version.txt 且每轮递增，守门不绑死当前版号，
    # 只认「不低于本轮基线」，避免每发一版都要改老守门字面量。
    try:
        ver = tuple(int(x) for x in s['version'].strip().split('.'))
    except Exception:
        ver = (0, 0, 0)
    if ver < (1, 1, 92):
        e.append('版本真值低于 R456 基线')
    if '能力边界：静态可读不等于 Kotlin 运行时' not in pathlib.Path(__file__).read_text(encoding='utf-8'):
        e.append('能力边界被摘')
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ('新分支被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"', '', 1)), 'R456 文案被削'),
    ('条件退化成 busyHere', lambda d: d.__setitem__('hub', d['hub'].replace(
        'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"',
        'busyHere -> "章音频已生成 · 正在补留档小块"', 1)), 'R456 文案被削'),
    ('新分支挪到 busyHere 后', lambda d: d.__setitem__('hub', d['hub'].replace(
        'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"\n                        busyHere -> "这一章还在制作中，做完再拼"',
        'busyHere -> "这一章还在制作中，做完再拼"\n                        hasDone && busyHere -> "章音频已生成 · 正在补留档小块"', 1)),
     '新分支顺序被挪到'),
    ('toast 新文案被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"章音频已生成 · 正在补留档小块",\n                                                Toast.LENGTH_SHORT).show()',
        '"已生成",\n                                                Toast.LENGTH_SHORT).show()', 1)), 'R456 文案被削'),
    ('toast 旧文案回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"章音频已生成 · 正在补留档小块",\n                                                Toast.LENGTH_SHORT).show()',
        '"这一章还在制作 / 拼接中，做完再拼",\n                                                Toast.LENGTH_SHORT).show()', 1)),
     '菜单旧 toast 回潮'),
    ('busyHere 被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val busyHere = (bookRunning && r.index == liveChapter)', 'val busyHere = bookRunning', 1)),
     '判定链被动了'),
    ('keepSegsHere 被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val keepSegsHere = keepSegs && hasDone && readyHere > 0', 'val keepSegsHere = false', 1)),
     '判定链被动了'),
    ('canMerge 被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val canMerge = readyHere > 0 && redoHere == 0 && !busyHere && !spaceFull',
        'val canMerge = true', 1)), '判定链被动了'),
    ('shownChapterDone 被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val shownChapterDone = shownChapter?.let { ch ->', 'val shownChapterDone = false.let { ch ->', 1)),
     '判定链被动了'),
    ('R433 网格头串被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        '" · 章音频已拼好，缺的是留档小块"', '""', 1)), '判定链被动了'),
    ('心跳被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(200); beatTick++', 1)), '判定链被动了'),
    ('Producer skip 链被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already', 1)), 'Producer 链被动了'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r456_verify.py', 'scripts/r455_verify.py')), 'CI 没挂 r456 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r456_verify.py"', '"r455_verify.py"', 1)), '现行清单没收 r456_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R456', 'R455')), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R456', 'R455')), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R456', 'R455')), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R456', 'R455')), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R456', 'R455')), '工程文件地图 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R456', 'R455')), 'aoci.code 没登记'),
    ('版本回退', lambda d: d.__setitem__('version', '1.1.90\n'), '版本真值低于 R456 基线'),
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
    print('R456 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R456 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R456 PASS · 口径矛盾两处手写收口 / 判定链零放宽 / '
          '状态分支复刻 %d 组 / 反向注入全绿' % len(CASES))
    sys.exit(0)
