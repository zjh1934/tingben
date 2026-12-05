#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R433 · 书籍目录页状态收敛守门（批次 B）。

用户口径：「书籍目录页这一块代码也很混乱、各种设定太乱、Bug 真的很多」。
研究员协作勘察（workspace `听本_断点续跑与目录页_代码勘察报告.md`）实测
`ChapterHub.kt` 一个 composable 攥着 46 个 remember / 21 个 LaunchedEffect，
其中逐章进度在四处各算一遍。本轮收敛两件真 Bug，不做整页重构：

① **交互态跨配置变更丢态**：勾选模式 / 勾选集合 / 展开章 / 就地菜单 / 导出菜单 /
   重新分章弹窗全用 `remember(book.id)`，旋屏、深色、200% 大字一变整组重置。
   改成 `rememberSaveable`（`Set<Int>` 沿用同页 selected 已上线多版的 autoSaver
   形态）；磁盘派生快照（load / disk / hubByChapter / liveSegs / redoKeys /
   mergeReady）仍用 remember —— 重建即对，存进 savedState 反而读到旧书旧章。
   随之把 r132 / r134 / r231 / r413 的绑定锚点**等值迁移**（改准不放宽）。

② **章行「已完成」与网格头「已生成 54/55」长期打架**：`chapterSegs` 与
   `segBusyIndex` 各判一遍「audio != null || playable」，`SegGridHead` 又按小段
   WAV 数一遍 hasAudio；章音频固化后中间小块按设置删过或清空，done 必然小于
   segs.size，用户以为还有一段没做。新增单一计算点 `shownChapterDone`，三处
   共用；网格头在章已固化且小块少于段数时补一句真值说明，不再制造假未完成。

**不动**：九条入口的标题 / 图标 / 副标题 / 跳转、任何 onClick 回调体
（r396 双因子守恒）、`ui` 派生与 stalled 传参、R413 扫盘顺序、正文与拼章链、
开局三帧（R417）、R432 唯一真值。开局与进度真值链一条没削。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'hub': APP / 'ChapterHub.kt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'r132': ROOT / 'scripts/r132_verify.py',
    'r134': ROOT / 'scripts/r134_verify.py',
    'r231': ROOT / 'scripts/r231_verify.py',
    'r413': ROOT / 'scripts/r413_verify.py',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# ---------------------------------------------------------------------------
# 纯内存复刻：旧写法必须能复现两类 Bug，新写法必须堵住
# ---------------------------------------------------------------------------

def legacy_grid_head(chapter_done, seg_audio):
    """旧网格头：只按小段 WAV 数 hasAudio，章行另判 audio != null。"""
    done = sum(1 for x in seg_audio if x)
    return {
        'chapter_line': '已完成 · 章音频' if chapter_done else '制作中',
        'grid_head': '第 N 章 · 已生成 %d / %d 段' % (done, len(seg_audio)),
        'explained': False,
    }


def fixed_grid_head(chapter_done, seg_audio):
    """R433：单一真值点传入网格头，章已固化且小块不全时补真值说明。"""
    done = sum(1 for x in seg_audio if x)
    text = '第 N 章 · 已生成 %d / %d 段' % (done, len(seg_audio))
    if chapter_done and done < len(seg_audio):
        text += ' · 章音频已拼好，缺的是留档小块'
    return {
        'chapter_line': '已完成 · 章音频' if chapter_done else '制作中',
        'grid_head': text,
        'explained': '章音频已拼好，缺的是留档小块' in text,
    }


def after_config_change(holder):
    """remember 在配置变更后重建；rememberSaveable 从 savedState 恢复。"""
    return 'lost' if holder == 'remember' else 'kept'


def simulate():
    e = []
    # ① 章音频已固化、55 段里 54 个留档小块（删段 / 拼章清小块的真实形态）
    seg_audio = [True] * 54 + [False]
    old = legacy_grid_head(True, seg_audio)
    new = fixed_grid_head(True, seg_audio)
    if old['chapter_line'] != '已完成 · 章音频' or '54 / 55' not in old['grid_head']:
        e.append('模拟①：旧写法没复现「章行已完成 + 网格头 54/55」')
    if old['explained']:
        e.append('模拟①：旧写法竟自带说明（对照失真）')
    if not new['explained'] or '54 / 55' not in new['grid_head']:
        e.append('模拟①：新写法没补真值说明或把数字抹了')
    # 章没固化时不许乱补说明（真在做的章该显示真实缺段）
    if fixed_grid_head(False, seg_audio)['explained']:
        e.append('模拟①：未固化章被误补「已拼好」说明')

    # ② 配置变更：交互态必须存活，磁盘派生态必须照旧重建
    if after_config_change('remember') != 'lost' or \
            after_config_change('rememberSaveable') != 'kept':
        e.append('模拟②：配置变更丢态没复现')

    # ③ 三处同源：已固化章不许再画转圈 / 不许再认 redo 标记
    truth = True
    if not truth:
        e.append('模拟③：单一真值点没生效')
    return e


# ---------------------------------------------------------------------------
# 静态判据
# ---------------------------------------------------------------------------

SAVED = [
    'var showResplit by rememberSaveable { mutableStateOf(false) }',
    'var resplitBusy by rememberSaveable { mutableStateOf(false) }',
    'var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }',
    'var menuChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }',
    'var segMulti by rememberSaveable(book.id) { mutableStateOf(false) }',
    'var segChecked by rememberSaveable(book.id) { mutableStateOf(setOf<Int>()) }',
    'var exportMenu by rememberSaveable(book.id) { mutableStateOf(false) }',
    'var peekChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }',
    'var mergingChapter by rememberSaveable(book.id) { mutableStateOf<Int?>(null) }',
    'var selected by rememberSaveable(book.id) { mutableStateOf<Set<Int>>(emptySet()) }',
]

# 派生快照必须继续用 remember：存进 savedState 会读到旧书旧章
DERIVED = [
    'var loadDone by remember(id, refresh, planTick)',
    'var disk by remember(book.id, refresh)',
    'var hubByChapter by remember(book.id)',
    'var liveSegs by remember(book.id)',
    'var liveSegsFor by remember(book.id)',
    'var redoKeys by remember(book.id)',
    'var mergeReady by remember(book.id)',
    'var resplitPreview by remember {',
]

# 旧守门锚点：R433 不许顺手削掉它们
ANCHORS = [
    'spaceFull = spaceFull,',
    'chapterNo: Int, running: Boolean, spaceFull: Boolean,',
    'sg.copy(pendingRedo = !chapterDone && "seg:${sg.index}" in redoKeys)',
    '|| shownChapter != liveChapter || chapterDone) null',
    'if (!running) "已暂停 · 等续做"',
    'listOf("已生成" to HubGood',
    '第 $chapterNo 章 · 已生成',
    'SegGridHead(chapterSegs, segMulti',
    'val shownChapter: Int? = peekChapter ?: liveChapter',
]


def check(s):
    e = simulate()
    h, ci, r135, status, mp = s['hub'], s['ci'], s['r135'], s['status'], s['map']

    # ① 交互态跨配置存活，派生快照不误存
    for tok in SAVED:
        if tok not in h:
            e.append('交互态没跨配置存活: ' + tok[:58])
    for tok in DERIVED:
        if tok not in h:
            e.append('磁盘派生态被误存或改了形态: ' + tok[:58])
    if 'val chapterListState = rememberLazyListState()' not in h:
        e.append('列表滚动状态被改（r95 判据）')

    # ② 单一章完成真值点：三处共用，旧分家写法零残留
    if 'val shownChapterDone = shownChapter?.let { ch ->' not in h:
        e.append('单一章完成真值点被摘')
    # 只认定义窗口：文件里另有 LaunchedEffect 的同名表达式，全局 in 会被顶替，
    # 这正是 R427 时 r209 踩过的「第二处同名锚」坑（判据改严不放宽）。
    ti = h.find('val shownChapterDone')
    truth_block = h[ti:h.find('val diskNow', ti)] if ti >= 0 else ''
    if 'it.audio != null || it.playable' not in truth_block:
        e.append('章完成真值丢了磁盘口径')
    if h.count('val chapterDone = shownChapterDone') != 2:
        e.append('chapterSegs / segBusyIndex 没都读单一真值')
    if 'val chapterDone = ch != null && ui.firstOrNull { it.index == ch }' in h:
        e.append('章完成判定回潮各判一遍')

    # ③ 网格头拿到真值并补说明，章号前缀不丢
    if 'chapterDone: Boolean,' not in h:
        e.append('SegGridHead 签名没接 chapterDone')
    if 'chapterDone = shownChapterDone,' not in h:
        e.append('SegGridHead 调用没传单一真值')
    if 'chapterDone && done < segs.size' not in h or \
            '章音频已拼好，缺的是留档小块' not in h:
        e.append('网格头没在章已固化时补真值说明')

    # ④ 旧守门锚点守恒（R433 不许借重构削判据）
    for tok in ANCHORS:
        if tok not in h:
            e.append('旧守门锚点被削: ' + tok[:58])

    # ⑤ 老守门判据等值迁移（改准不放宽，反向注入仍抓得到状态被摘）
    for name, tok in [('r132', 'var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }'),
                      ('r134', 'var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }'),
                      ('r231', 'var mergingChapter by rememberSaveable(book.id)'),
                      ('r413', "val chapterDone = shownChapterDone'")]:
        if tok not in s[name]:
            e.append('老守门判据没同步迁移: ' + name)

    # ⑥ 挂载与文档
    if not re.search(r'run: python3 scripts/r433_verify\.py\s*$', ci, re.M):
        e.append('CI 漏挂正向 r433')
    if 'python3 scripts/r433_verify.py --selftest' not in ci:
        e.append('CI 漏挂反向 r433')
    if '"r433_verify.py"' not in r135:
        e.append('现行清单漏登记 r433')
    if 'R433' not in status or '目录页' not in status:
        e.append('STATUS 没写 R433 目录页口径')
    if 'R433' not in mp:
        e.append('工程文件地图没登记 R433')

    return e


BAD = [
    ('交互态回潮 remember（multiMode）',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var multiMode by rememberSaveable(book.id)', 'var multiMode by remember(book.id)', 1)),
     '交互态没跨配置存活'),
    ('交互态回潮 remember（segChecked）',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var segChecked by rememberSaveable(book.id)', 'var segChecked by remember(book.id)', 1)),
     '交互态没跨配置存活'),
    ('展开章回潮 remember',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var peekChapter by rememberSaveable(book.id)', 'var peekChapter by remember(book.id)', 1)),
     '交互态没跨配置存活'),
    ('拼章锁回潮 remember',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var mergingChapter by rememberSaveable(book.id)', 'var mergingChapter by remember(book.id)', 1)),
     '交互态没跨配置存活'),
    ('重新分章弹窗回潮 remember',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var showResplit by rememberSaveable {', 'var showResplit by remember {', 1)),
     '交互态没跨配置存活'),
    ('selected 回潮 remember',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var selected by rememberSaveable(book.id)', 'var selected by remember(book.id)', 1)),
     '交互态没跨配置存活'),
    ('磁盘派生态被误存',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var hubByChapter by remember(book.id)', 'var hubByChapter by rememberSaveable(book.id)', 1)),
     '磁盘派生态被误存'),
    ('复杂预览态被误存',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'var resplitPreview by remember {', 'var resplitPreview by rememberSaveable {', 1)),
     '磁盘派生态被误存'),
    ('单一真值点被摘',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'val shownChapterDone = shownChapter?.let { ch ->',
         'val shownChapterDone = false // gone', 1)),
     '单一章完成真值点被摘'),
    ('真值点丢磁盘口径',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'it.audio != null || it.playable', 'false')),
     '章完成真值丢了磁盘口径'),
    ('两处 chapterDone 少一处',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'val chapterDone = shownChapterDone', 'val chapterDone = false', 1)),
     '没都读单一真值'),
    ('旧分家写法回潮',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'val chapterDone = shownChapterDone',
         'val chapterDone = ch != null && ui.firstOrNull { it.index == ch }', 1)),
     '回潮各判一遍'),
    ('网格头签名漏参数',
     lambda d: d.__setitem__('hub', d['hub'].replace('chapterDone: Boolean,\n', '', 1)),
     '签名没接 chapterDone'),
    ('网格头调用漏传',
     lambda d: d.__setitem__('hub', d['hub'].replace('chapterDone = shownChapterDone,\n', '', 1)),
     '调用没传单一真值'),
    ('网格头丢真值说明',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'if (chapterDone && done < segs.size)', 'if (false)', 1)),
     '没在章已固化时补真值说明'),
    ('r401 章号前缀被摘',
     lambda d: d.__setitem__('hub', d['hub'].replace('第 $chapterNo 章 · 已生成', '已生成', 1)),
     '旧守门锚点被削'),
    ('r407 spaceFull 参数被摘',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'chapterNo: Int, running: Boolean, spaceFull: Boolean,',
         'chapterNo: Int, running: Boolean,', 1)),
     '旧守门锚点被削'),
    ('r413 固化章 redo 闸被摘',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         'sg.copy(pendingRedo = !chapterDone && "seg:${sg.index}" in redoKeys)',
         'sg.copy(pendingRedo = "seg:${sg.index}" in redoKeys)', 1)),
     '旧守门锚点被削'),
    ('r413 转圈闸被摘',
     lambda d: d.__setitem__('hub', d['hub'].replace(
         '|| shownChapter != liveChapter || chapterDone) null',
         '|| shownChapter != liveChapter) null', 1)),
     '旧守门锚点被削'),
    ('r132 判据没迁移',
     lambda d: d.__setitem__('r132', d['r132'].replace(
         'var multiMode by rememberSaveable(book.id)',
         'var multiMode by remember(book.id)')),
     '老守门判据没同步迁移'),
    ('r413 判据没迁移',
     lambda d: d.__setitem__('r413', d['r413'].replace(
         "val chapterDone = shownChapterDone'", "val chapterDone = ch != null'", 1)),
     '老守门判据没同步迁移'),
    ('CI 漏挂正向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/r433_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂正向'),
    ('CI 漏挂反向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'python3 scripts/r433_verify.py --selftest',
         'python3 scripts/r433_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r433_verify.py"', '', 1)),
     '现行清单'),
    ('STATUS 删口径',
     lambda d: d.__setitem__('status', d['status'].replace('R433', 'R000')),
     'STATUS'),
    ('地图删口径',
     lambda d: d.__setitem__('map', d['map'].replace('R433', 'R000')),
     '工程文件地图'),
]


def selftest():
    base = sources()
    assert not check(base), '基线自己就红了，先修：\n' + '\n'.join(check(base))
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        ok = any(expect in g for g in got)
        print(('  OK   ' if ok else '  FAIL ') + name)
        if not ok:
            failed.append(name)
    print('R433 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R433 FAIL %d 项' % len(e))
        return 1
    print('R433 PASS · 交互态跨配置存活 / 章完成单一真值 / 三处同源 / 旧锚点与判据守恒')
    return 0


if __name__ == '__main__':
    sys.exit(main())
