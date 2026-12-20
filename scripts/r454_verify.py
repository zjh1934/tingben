#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R454 · 1.1.90：按 12-20 14:56 的 1.1.89 真机日志 + 14:57 截图修
「界面把正在做钉在错误的章，用户对着转圈干等十多分钟」。

日志实证：14:46:44 点继续 → RESUME_TARGET seed=96 扫盘=96 差=0（1.1.89 根修
生效，没再删成果）→ 14:46:55 段 97 / 14:50:01 段 98 / 14:52:23 段 99 /
14:55:30 段 100，每 2~3 分钟一段，主循环一直在补 151 章的历史散段。
但 CHAPTER_MAKING_TRACE 写「选中第 153 章 · 最靠前未固化=153」，顶部
「正在制作第 153 章」、153 章「0 / 52 · 正在往下做」、第 1 格转圈——
makingChapter 按「最靠前 v<1f 的章」算，151/152 已被章音频判满，于是
整个界面钉在 153 章，而真正动手的段远在 151 章。R443 当年只加了只读日志、
判定链一字没动，这份日志把欠账坐实了。

修法：Progress 落 busySeg（主循环真动手的段），Producer 在 !skip 分支
markBusy(i)，UI 的 liveChapter / 转圈 / 顶部标题统一读这一份真值。
不动推理节奏、不动心跳、不动归档、不动章拼转码口径。

本脚本只读核对 + 纯内存复刻，不写回任何代码。能力边界：复刻不是 Kotlin 运行时，
装机后界面是否归位仍要真机复核。
"""
import pathlib
import sys
import core_sources

ROOT = pathlib.Path(__file__).resolve().parent.parent

# 日志证据（只留链路节点与段号，不含正文 / 书名 / 音色原文）
EVIDENCE = [
    ('HUB_RESUME', '14:46:44'),
    ('RESUME_TARGET_差0', '14:46:55'),
    ('TTS_97', '14:46:55'),
    ('TTS_98', '14:50:01'),
    ('TTS_99', '14:52:23'),
    ('TTS_100', '14:55:30'),
    ('DIAG_EXPORT', '14:56:28'),
]
LOST_HINT = '14:57 截图：正在制作第 153 章 · 已做 99/1960 段 · 153 章 0/52 · 第 1 格转圈'


def sources():
    return {
        # 与其他历史守门同口径：Pipeline.kt 走 core_sources 只读合并视图。
        'pipeline': core_sources.read(ROOT),
        'producer': (ROOT / 'app/src/main/java/com/tingben/app/core/Producer.kt').read_text(encoding='utf-8'),
        'hub': (ROOT / 'app/src/main/java/com/tingben/app/ChapterHub.kt').read_text(encoding='utf-8'),
        'ci': (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8'),
        'r135': (ROOT / 'scripts/r135_verify.py').read_text(encoding='utf-8'),
        'status': (ROOT / 'STATUS.md').read_text(encoding='utf-8'),
        'changelog': (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'),
        'readme': (ROOT / 'README.md').read_text(encoding='utf-8'),
        'roadmap': (ROOT / 'ROADMAP.md').read_text(encoding='utf-8'),
        'map': (ROOT / '工程文件地图.md').read_text(encoding='utf-8'),
        'guide': (ROOT / 'docs/使用指南.md').read_text(encoding='utf-8'),
        'fixlist': (ROOT / 'docs/修复清单_按优先级.md').read_text(encoding='utf-8'),
        'aoci': (ROOT / 'aoci.code.txt').read_text(encoding='utf-8'),
        'self': pathlib.Path(__file__).read_text(encoding='utf-8'),
    }


def simulate(by_busy=True, busy_seg=96, chapters_full=(150, 151, 152)):
    """复刻「界面以为在做哪章 / 转圈落在哪格」。
    chapters_full 是已判 1f 的章（0-based）；旧逻辑取最靠前未满章，
    新逻辑按 busy_seg 反查所属章。段→章映射按日志：151 章 = 97~116 段（1-based）。
    """
    seg_chapter = lambda seg0: 150 if seg0 + 1 <= 70 else (151 if seg0 + 1 <= 116 else 152)
    # 旧：makingChapter = 最靠前 v<1f 的章
    old_ch = next((ch for ch in range(150, 160) if ch not in chapters_full), 153)
    if not by_busy:
        # 旧 segBusyIndex：当前摊开章里第一个没音频的格
        return old_ch, (168 - 1), True
    new_ch = seg_chapter(busy_seg)
    return new_ch, busy_seg, False


def probe_self(text):
    """执行注入后的脚本文本，用它的 simulate 复核三态。"""
    ns = {'__name__': 'r454_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r454_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    sim, ev, hint = ns.get('simulate'), ns.get('EVIDENCE'), ns.get('LOST_HINT')
    if sim is None or ev is None or hint is None:
        return ['复刻行为探针: 复刻/证据被摘']
    bad = [] if hint else ['日志证据被删']
    if sim() != (151, 96, False):
        bad.append('复刻行为探针: 真值段应落在 151 章 / 第 96 格')
    if sim(by_busy=False) != (153, 167, True):
        bad.append('复刻行为探针: 旧逻辑应钉在 153 章')
    tt = {k: v for k, v in ev}
    if not (tt.get('HUB_RESUME', '') <= tt.get('TTS_97', '')
            <= tt.get('TTS_98', '') <= tt.get('TTS_99', '')
            <= tt.get('TTS_100', '') <= tt.get('DIAG_EXPORT', '')):
        bad.append('复刻行为探针: 证据时序不再成立')
    return bad


def check(s):
    e = []
    pl, pr, hub = s['pipeline'], s['producer'], s['hub']

    # ① 单一真值落点
    for tok in ('val busySeg: Int = -1', 'val chapterProgress: Map<Int, Float> = emptyMap(),',
                '主循环真正动手的段'):
        if tok not in pl:
            e.append('Progress 真值被削: ' + tok[:60])
    for tok in ('private fun markBusy(seg: Int)',
                '_state.value = _state.value.copy(busySeg = seg)',
                'busySeg: Int = _state.value.busySeg',
                'Progress(true, stage, done, total, failed, msg, out,\n            chapterProgress, busySeg)',
                '                    markBusy(i)\n'):
        if tok not in pr:
            e.append('Producer 真值写口被削: ' + tok[:60])
    mi = pr.find('                    markBusy(i)\n')
    ti = pr.find('ProduceService.touch(c.applicationContext,')
    if mi < 0 or ti < 0 or mi > ti:
        e.append('markBusy 没排在真正动手之前')

    # ② UI 三处统一读真值
    for tok in ('val bs = st.busySeg', 'hubByChapter.entries.firstOrNull',
                'fromBusy ?: makingChapter', 'st.running, shownChapter, liveChapter, ui, st.busySeg',
                'chapterSegs.any { it.index == st.busySeg }',
                'val busyHint = if (st.busySeg >= 0) " · 第 ${st.busySeg + 1} 段" else ""',
                '正在制作第 ${(liveChapter ?: 0) + 1} 章$segHint$busyHint'):
        if tok not in hub:
            e.append('界面归位被削: ' + tok[:60])
    decl = hub.find('var hubByChapter by remember(book.id)')
    use = hub.find('val liveChapter: Int? = if (bookRunning)')
    if decl < 0 or use < 0 or use < decl:
        e.append('liveChapter 引用了后声明的 hubByChapter（编译期会红）')

    # ③ 刻意不动的口径
    for tok in ('val makingChapter', 'delay(2000); beatTick++',
                'val segBusyIndex = remember', 'fun redoOf(i: Int): Int'):
        if tok not in hub:
            e.append('不该动的口径被动了: ' + tok[:60])
    if 'st.done' in hub[hub.find('val segBusyIndex'):hub.find('val segBusyIndex') + 700]:
        e.append('转圈判定又挂回 st.done（R437 回潮）')

    # ④ 挂 CI 与认知登记
    if s['ci'].count('scripts/r454_verify.py') < 2:
        e.append('CI 没挂 r454 守门')
    if 'r454_verify.py' not in s['r135']:
        e.append('现行清单没收 r454_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'),
                    ('guide', '使用指南'), ('fixlist', '修复清单'), ('aoci', 'aoci.code')):
        if 'R454' not in s[k]:
            e.append(name + ' 没登记 R454')
    if ('能力边界：复刻' + '不是 Kotlin 运行时') not in s['self']:
        e.append('能力边界被摘')
    return e + probe_self(s['self'])


# (名字, 注入函数, 期望至少命中一条的错误前缀)
BAD = [
    ('busySeg 字段被摘', lambda d: d.__setitem__('pipeline', d['pipeline'].replace(
        'val busySeg: Int = -1', 'val busySeg: Int = 0', 1)), 'Progress 真值被削'),
    ('markBusy 写口被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'private fun markBusy(seg: Int)', 'private fun unusedMarkBusy(seg: Int)', 1)), 'Producer 真值写口被削'),
    ('copy 真值被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '_state.value = _state.value.copy(busySeg = seg)', '_state.value = _state.value', 1)), 'Producer 真值写口被削'),
    ('emit 沿用被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'busySeg: Int = _state.value.busySeg', 'busySeg: Int = -1', 1)), 'Producer 真值写口被削'),
    ('Progress 透传被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'chapterProgress, busySeg)', 'chapterProgress)', 1)), 'Producer 真值写口被削'),
    ('动手前 markBusy 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'markBusy(i)', '// markBusy(i)', 1)), 'Producer 真值写口被削'),
    ('markBusy 挪到动手后', lambda d: d.__setitem__('producer', d['producer'].replace(
        '                    markBusy(i)\n                    ProduceService.touch(c.applicationContext,',
        '                    ProduceService.touch(c.applicationContext,\n                    markBusy(i)', 1)), 'markBusy 没排在真正动手之前'),
    ('liveChapter 退回 makingChapter', lambda d: d.__setitem__('hub', d['hub'].replace(
        'fromBusy ?: makingChapter', 'makingChapter', 1)), '界面归位被削'),
    ('busySeg 反查被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val bs = st.busySeg', 'val bs = -1', 1)), '界面归位被削'),
    ('转圈 key 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'st.running, shownChapter, liveChapter, ui, st.busySeg',
        'st.running, shownChapter, liveChapter, ui', 1)), '界面归位被削'),
    ('转圈落真值被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'chapterSegs.any { it.index == st.busySeg }', 'false', 1)), '界面归位被削'),
    ('顶部段号被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val busyHint = if (st.busySeg >= 0) " · 第 ${st.busySeg + 1} 段" else ""',
        'val busyHint = ""', 1)), '界面归位被削'),
    ('定义顺序回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        '    val liveChapter: Int? = if (bookRunning) {',
        '    val liveChapterBroken: Int? = if (bookRunning) {', 1)), 'liveChapter 引用了后声明'),
    ('心跳被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(200); beatTick++', 1)), '不该动的口径被动了'),
    ('R437 回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        'st.running, shownChapter, liveChapter, ui, st.busySeg',
        'st.running, shownChapter, liveChapter, ui, st.done', 1)), '界面归位被削'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r454_verify.py', 'scripts/r453_verify.py')), 'CI 没挂 r454 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r454_verify.py"', '"r453_verify.py"', 1)), '现行清单没收 r454_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R454', 'R453', 1)), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R454', 'R453', 1)), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R454', 'R453', 1)), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R454', 'R453')), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R454', 'R453', 1)), '工程文件地图 没登记'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R454', 'R453', 1)), '使用指南 没登记'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R454', 'R453', 1)), '修复清单 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R454', 'R453', 1)), 'aoci.code 没登记'),
    ('日志证据被删', lambda d: d.__setitem__('self', d['self'].replace(
        'LOST_HINT = ', 'UNUSED_HINT = ', 1)), '复刻行为探针'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '能力边界：复刻' + '不是 Kotlin 运行时', '能力边界：已证明真机不再卡', 1)), '能力边界被摘'),
    ('复刻被改成永远对', lambda d: d.__setitem__('self', d['self'].replace(
        'new_ch = seg_chapter(busy_seg)', 'new_ch = old_ch', 1)), '复刻行为探针'),
    ('证据时序被删', lambda d: d.__setitem__('self', d['self'].replace(
        "('TTS_99', '14:52:23')", "('TTS_99', '14:46:00')", 1)), '复刻行为探针'),
]


def selftest():
    base = sources()
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        if not any(x.startswith(expect) or expect in x for x in got):
            failed.append((name, expect, got[:3]))
        else:
            print('  OK  ', name)
    print('R454 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R454 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R454 PASS · 主循环真值段落 Progress / 界面三处统一读它 / '
          '旧判定链与心跳零放宽 / 12-20 日志证据链与反向注入全绿')
    sys.exit(0)
