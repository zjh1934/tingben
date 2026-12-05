#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R434 · 目录页断点态单一真值守门（批次 C）。

用户口径：「书籍目录页这一块代码也很混乱、Bug 真的很多，要仔细改好」。
研究员协作勘察报告第 4 章把「`ui` 的 derivedStateOf 把展示文案集合当状态机
枚举」列为 P2 风险。本轮逐行复核后确认它是**真 Bug，而且是 R403 漏掉的半边**：

R403（1.1.57 覆盖安装冷启动）修的是主按钮 `stalledTask` —— 断点真值是档案
`phase`，不是内存 `st.stage`，所以加了 `task?.phase in listOf(...)` 并保留
旧 stage 集合兜底。但**同一页 `ui` 派生里的 `stalled` 没跟上**，仍只认
`st.stage in listOf("没完成", "已停止", "出错了")`。于是冷启 `restore()` 把
stage 写成「上次中断」时：主按钮已是「继续制作」，章行却还显示「等待中」；
「空间用完」也只被 `stalledTask` 认、不被章行认。同一个概念两处判定分家。

本轮把 `ui` 的 stalled 收敛到与 `stalledTask` 同一口径（phase 真值优先 +
旧 stage 集合兜底 + 「空间用完」），两处 `task?.phase in listOf(...)` 同源。
**不动** `ui` 的 remember key（R112 高频进度与章节列表分开订阅）、任何 onClick
回调体（r396 双因子）、`ui` 的其余传参、R432 / R433 的单一真值、正文与拼章链。

判据改准不放宽：`r403` 从「phase 串存在」升级为「恰好两处同源」，反向注入
改全量替换并新增「只删一处」的分家用例 —— 这是 R427 的 r209 / R433 反复踩过
的「第二处同名锚」坑，不这么改就是假绿。r113 / r74 / r150 / r404 / r407 /
r401 的锚点一字未动。

**复核结论（写进守门，防顺手削）**：批次 C 初稿另列了「resumePos 与已暂停
文案」「心跳与通知」两条。打开代码确认 R401 已给断点标注「断点 2:13」来源、
R407 已把让路态页内文案改成「远端请求优先 · 书在段边界等着」，没有可确证的
Bug；本轮不为凑批次改没坏的代码，只锁住这两条口径仍在。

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
    'r403': ROOT / 'scripts/r403_verify.py',
    'r113': ROOT / 'scripts/r113_verify.py',
    'r74': ROOT / 'scripts/r74_verify.py',
    'r404': ROOT / 'scripts/r404_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


PHASE = 'task?.phase in listOf("stopped", "interrupted", "blocked", "reconfirm")'
THREE = 'listOf("没完成", "已停止", "出错了")'
FOUR = 'listOf("没完成", "已停止", "出错了", "空间用完")'


# ---------------------------------------------------------------------------
# 纯内存复刻：旧 ui 判定 vs R434 新判定
# ---------------------------------------------------------------------------

def legacy_ui_stalled(running, task_book, book_id, stage):
    """R403 之后 ui 的旧写法：只认内存 stage 三态，不认档案 phase / 空间用完。"""
    return (not running) and task_book == book_id and stage in ("没完成", "已停止", "出错了")


def stalled_task(running, task_book, book_id, phase, stage):
    """R403 起主按钮口径（本轮一字未动）。"""
    return (not running) and task_book == book_id and (
        phase in ("stopped", "interrupted", "blocked", "reconfirm") or
        stage in ("没完成", "已停止", "出错了", "空间用完"))


def fixed_ui_stalled(running, task_book, book_id, phase, stage):
    """R434：ui 与 stalledTask 同口径。"""
    return (not running) and task_book == book_id and (
        phase in ("stopped", "interrupted", "blocked", "reconfirm") or
        stage in ("没完成", "已停止", "出错了") or stage == "空间用完")


def simulate():
    e = []
    book = 'b1'
    cases = [
        # (说明, running, phase, stage, 期望: 旧ui, 新ui, stalledTask)
        ('冷启 restore 写「上次中断」', False, 'stopped', '上次中断', False, True, True),
        ('意外中断 stage 还是「正在准备」', False, 'interrupted', '正在准备', False, True, True),
        ('空间用完但档案仍是 running', False, 'running', '空间用完', False, True, True),
        ('待重认', False, 'reconfirm', '上次中断', False, True, True),
        ('没开始成功', False, 'blocked', '没开始', False, True, True),
        ('正常停止', False, 'stopped', '已停止', True, True, True),
        ('正在制作不许误报', True, 'running', '正在生成声音', False, False, False),
        ('别的书在制作不许串', False, 'running', '已停止', False, False, False),
    ]
    for name, running, phase, stage, old_want, new_want, task_want in cases:
        task_book = 'b2' if name.startswith('别的书') else book
        old = legacy_ui_stalled(running, task_book, book, stage)
        new = fixed_ui_stalled(running, task_book, book, phase, stage)
        task = stalled_task(running, task_book, book, phase, stage)
        if old != old_want or new != new_want or task != task_want:
            e.append('模拟：%s 对照失真 old=%s new=%s task=%s' % (name, old, new, task))
        # 新 ui 与主按钮必须处处一致 —— 本轮要根治的正是分家
        if new != task:
            e.append('模拟：%s 章行与主按钮又分家' % name)
    # 旧写法必须至少在一个真机场景里复现「按钮认、章行不认」
    if legacy_ui_stalled(False, book, book, '上次中断') == \
            stalled_task(False, book, book, 'stopped', '上次中断'):
        e.append('模拟：旧分家没复现出来')
    return e


# ---------------------------------------------------------------------------
# 静态判据
# ---------------------------------------------------------------------------

def check(s):
    e = simulate()
    h, r403, r113, r74, r404 = (s['hub'], s['r403'], s['r113'],
                                s['r74'], s['r404'])
    ci, r135, status, mp = s['ci'], s['r135'], s['status'], s['map']

    # ① 两处同源：ui 的章行 stalled 与下方 stalledTask 都认档案 phase
    if h.count(PHASE) != 2:
        e.append('断点 phase 判定不是恰好两处同源')
    if 'val stalledTask = !st.running && task?.bookId == book.id &&' not in h:
        e.append('主按钮 stalledTask 声明被改（r150 锚点）')
    if FOUR not in h:
        e.append('stalledTask 丢了含「空间用完」的四态集合（r403/r407 口径）')

    # ② ui 段内：补 phase + 补空间用完 + 保留旧三态兜底，且旧分家写法零残留
    ui_at = h.find('val ui by remember(chapters, disk, task) {')
    ui_end = h.find('val bookRunning', ui_at) if ui_at >= 0 else -1
    ui_block = h[ui_at:ui_end] if ui_at >= 0 and ui_end > ui_at else ''
    if PHASE not in ui_block:
        e.append('ui 的 stalled 没接档案 phase 真值')
    if THREE not in ui_block:
        e.append('ui 丢了旧 stage 三态兜底（r113 / r74 口径）')
    if 'st.stage == "空间用完"' not in ui_block:
        e.append('ui 不认「空间用完」（章行与主按钮继续分家）')
    if 'val stalled = !st.running && task?.bookId == book.id &&\n                st.stage in ' + THREE in h:
        e.append('旧分家写法回潮')
    # derivedStateOf 体内直接读 st / task，State 跟踪不丢（R112）
    if 'chapterStates(d?.first ?: emptyMap(), d?.second ?: emptySet(), chapters,' not in ui_block:
        e.append('ui 的 chapterStates 传参被改')
    if 'val ui by remember(chapters, disk, task) {' not in h:
        e.append('ui 的 remember key 被改（R112 高频订阅分离）')

    # ③ 老守门判据改准不放宽，且锚点一字未削
    if "h.count(phase_tok) != 2" not in r403:
        e.append('r403 判据没升级为两处同源')
    if "listOf(\"没完成\", \"已停止\", \"出错了\")' not in h" not in r403:
        e.append('r403 丢了旧 stage 集合兜底判据')
    # 全量替换（不带 , 1）+ 分家注入（带 , 1）两条都在
    if r403.count(PHASE + " ||', ''))),") != 1 or \
            r403.count(PHASE + " ||', '', 1))),") != 1:
        e.append('r403 注入没改全量替换 / 缺「只删一处」分家用例')
    if '两处断点判定分家' not in r403:
        e.append('r403 分家注入被摘')
    # 每份老守门各自守住，不许靠别处的同名串顶替（R427 / R433 的老坑）。
    if 'st.stage in ' + THREE not in r113:
        e.append('r113 终态派生判据被削')
    if '停滞态集合' not in r74 or THREE not in r74:
        e.append('r74 停滞态集合判据被削')
    if 'task?.phase in listOf(' not in r404 or 'HUB_START_GUARD' not in r404:
        e.append('r404 防覆盖闸链路线被削')

    # ④ 本轮明确不动的两条口径仍在（防顺手削没坏的代码）
    if '断点 %d:%02d' not in h or 'R401' not in h:
        e.append('R401 断点来源标注被削')
    if '远端请求优先 · 书在段边界等着' not in h or 'Producer.isYielding()' not in h:
        e.append('R407 心跳让路口径被削')
    if 'val spaceFull = st.stage == "空间用完" || task?.stage == "空间用完"' not in h:
        e.append('R407 空间态三处统一口径被削')

    # ⑤ 挂载与文档
    if not re.search(r'run: python3 scripts/r434_verify\.py\s*$', ci, re.M):
        e.append('CI 漏挂正向 r434')
    if 'python3 scripts/r434_verify.py --selftest' not in ci:
        e.append('CI 漏挂反向 r434')
    if '"r434_verify.py"' not in r135:
        e.append('现行清单漏登记 r434')
    if 'R434' not in status or '目录页' not in status:
        e.append('STATUS 没写 R434 断点态口径')
    if 'R434' not in mp:
        e.append('工程文件地图没登记 R434')

    return e


BAD = [
    ('ui 退回只认 stage', lambda d: d.__setitem__('hub', d['hub'].replace(
        PHASE + ' ||\n                    ', '', 1)), 'ui 的 stalled 没接档案 phase'),
    ('两处判定分家（只删一处）', lambda d: d.__setitem__('hub', d['hub'].replace(
        PHASE, '', 1)), '不是恰好两处同源'),
    ('两处 phase 全摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        PHASE + ' ||', '')), '不是恰好两处同源'),
    ('ui 丢空间用完', lambda d: d.__setitem__('hub', d['hub'].replace(
        'st.stage == "空间用完")', 'false)', 1)), 'ui 不认「空间用完」'),
    ('ui 丢旧三态兜底', lambda d: d.__setitem__('hub', d['hub'].replace(
        'st.stage in ' + THREE + ' ||\n', '', 1)), 'ui 丢了旧 stage 三态兜底'),
    ('stalledTask 丢 phase', lambda d: d.__setitem__('hub', d['hub'].replace(
        PHASE + ' ||\n            st.stage in ' + FOUR,
        'st.stage in ' + FOUR, 1)), '不是恰好两处同源'),
    ('stalledTask 丢空间用完', lambda d: d.__setitem__('hub', d['hub'].replace(
        FOUR, THREE, 1)), 'stalledTask 丢了含「空间用完」的四态集合'),
    ('旧分家写法回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val stalled = !st.running && task?.bookId == book.id &&\n                (' +
        PHASE + ' ||\n                    st.stage in ' + THREE +
        ' ||\n                    st.stage == "空间用完")',
        'val stalled = !st.running && task?.bookId == book.id &&\n                st.stage in ' + THREE,
        1)), '旧分家写法回潮'),
    ('ui remember key 被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val ui by remember(chapters, disk, task) {',
        'val ui by remember(chapters, disk, task, st) {', 1)), 'remember key 被改'),
    ('chapterStates 传参被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'chapterStates(d?.first ?: emptyMap(), d?.second ?: emptySet(), chapters,', '', 1)),
     'chapterStates 传参被改'),
    ('r403 判据退回只认存在', lambda d: d.__setitem__('r403', d['r403'].replace(
        'h.count(phase_tok) != 2', 'phase_tok not in h', 1)), 'r403 判据没升级'),
    ('r403 旧集合兜底判据被摘', lambda d: d.__setitem__('r403', d['r403'].replace(
        "listOf(\"没完成\", \"已停止\", \"出错了\")' not in h", 'False', 1)),
     'r403 丢了旧 stage'),
    ('r403 注入回潮只删一处', lambda d: d.__setitem__('r403', d['r403'].replace(
        PHASE + " ||', ''))),", PHASE + " ||', '', 1))),", 1)),
     'r403 注入没改全量替换'),
    ('r403 分家注入被摘', lambda d: d.__setitem__('r403', d['r403'].replace(
        '两处断点判定分家', '', 1)), 'r403 分家注入被摘'),
    ('r113 终态派生判据被摘', lambda d: d.__setitem__('r113', d['r113'].replace(
        'st.stage in ' + THREE, '', 1)), 'r113 终态派生判据被削'),
    ('r74 停滞态集合判据被摘', lambda d: d.__setitem__('r74', d['r74'].replace(
        'listOf("没完成", "已停止", "出错了")', '', 1)), 'r74 停滞态集合判据被削'),
    ('r404 phase 链路线被摘', lambda d: d.__setitem__('r404', d['r404'].replace(
        'task?.phase in listOf(', '', 1)), 'r404 防覆盖闸链路线被削'),
    ('r404 防覆盖闸被摘', lambda d: d.__setitem__('r404', d['r404'].replace(
        'HUB_START_GUARD', '', 1)), 'r404 防覆盖闸'),
    ('R401 断点标注被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        '断点 %d:%02d', '断点', 1)), 'R401 断点来源标注被削'),
    ('R407 心跳让路文案被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        '远端请求优先 · 书在段边界等着', '', 1)), 'R407 心跳让路口径被削'),
    ('R407 空间态统一被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val spaceFull = st.stage == "空间用完" || task?.stage == "空间用完"',
        'val spaceFull = false', 1)), 'R407 空间态三处统一'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r434_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r434_verify.py --selftest',
        'python3 scripts/r434_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r434_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删口径', lambda d: d.__setitem__('status', d['status'].replace(
        'R434', 'R000')), 'STATUS'),
    ('地图删口径', lambda d: d.__setitem__('map', d['map'].replace(
        'R434', 'R000')), '工程文件地图'),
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
    print('R434 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R434 FAIL %d 项' % len(e))
        return 1
    print('R434 PASS · 章行与主按钮断点态同源 / phase 真值优先 / 空间用完补齐 / 老守门改准不放宽')
    return 0


if __name__ == '__main__':
    sys.exit(main())
