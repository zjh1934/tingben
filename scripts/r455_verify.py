#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R455 · 1.1.91：把 R454 那条「界面锚点」链补成可对账，不顺手改判定链。

12-20 15:29 真机截图：顶部已正确写「正在制作第 151 章 · 已做 100/1960 段 ·
第 101 段」，说明 R454 的坐标链（sg.index 与 st.busySeg 同为全局 0-based
段号）是闭合的、章号段号已归位。用户本轮要求是「动手前把逻辑盘清楚、
多读文件、关键代码手写」——所以这轮不扩战线，只补只读可诊断性：

  · Producer.markBusy：段号真变化才写状态帧，并记一条 SEG_ANCHOR，
    与 TTS_INPUT 同频（每段一次、只在 !skip 分支），不额外刷屏。
  · ChapterHub：在 liveChapter 定义之后加 SEG_ANCHOR_TRACE，把真值段、
    界面制作章、旧判定章摆同一行，不必再靠人眼拼两份日志时间线。

刻意为「盘清后不动」的部分（有代码证据，不是省事）：
  · CHAPTER_MAKING_TRACE 原串、makingChapter 本体、segBusyIndex 判定链、
    2s 心跳、st.done 不进转圈 key —— 坐标系一致、链自洽，改了才是引入 bug。
  · abortBeforeStart 的 kept.copy(running = false) 会保留旧 busySeg，
    但顶部只在 bookRunning 时显示段号，running=false 时根本不渲染，
    为它去动 r432 守门字面量不划算，不做等值迁移。
  · 归档 47 份散段仍不自动搬回；9 个发热优化方向仍不掺进本轮。

本脚本只读核对 + 反向注入，不写回任何代码。能力边界：静态可读，不等于
Kotlin 运行时；真机不再钉错章已由 15:29 截图证实，本轮只让下一份日志更清楚。
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sources():
    return {
        'producer': (ROOT / 'app/src/main/java/com/tingben/app/core/Producer.kt').read_text(encoding='utf-8'),
        'hub': (ROOT / 'app/src/main/java/com/tingben/app/ChapterHub.kt').read_text(encoding='utf-8'),
        'ci': (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8'),
        'r135': (ROOT / 'scripts/r135_verify.py').read_text(encoding='utf-8'),
        'status': (ROOT / 'STATUS.md').read_text(encoding='utf-8'),
        'changelog': (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'),
        'readme': (ROOT / 'README.md').read_text(encoding='utf-8'),
        'roadmap': (ROOT / 'ROADMAP.md').read_text(encoding='utf-8'),
        'map': (ROOT / '工程文件地图.md').read_text(encoding='utf-8'),
        'aoci': (ROOT / 'aoci.code.txt').read_text(encoding='utf-8'),
        'self': pathlib.Path(__file__).read_text(encoding='utf-8'),
    }


def check(s):
    e = []
    pr, hub = s['producer'], s['hub']

    # ① 手写落盘的两处只读锚点
    for tok in ('val prev = _state.value.busySeg', 'if (prev == seg) return',
                '"SEG_ANCHOR"', '界面锚点=段 ${seg + 1}', '"src" to "anchor"'):
        if tok not in pr:
            e.append('Producer 锚点被削: ' + tok[:56])
    for tok in ('"SEG_ANCHOR_TRACE"', '真值段=', '界面制作第 ${(liveChapter ?: 0) + 1} 章',
                '旧判定第 ${makingChapter + 1} 章',
                'LaunchedEffect(book.id, bookRunning, st.busySeg, liveChapter)'):
        if tok not in hub:
            e.append('界面锚点被削: ' + tok[:56])
    # 界面侧日志必须落在 liveChapter 定义之后（否则编译期引用后声明变量）
    decl = hub.find('val liveChapter: Int? = if (bookRunning)')
    eff = hub.find('LaunchedEffect(book.id, bookRunning, st.busySeg, liveChapter)')
    if decl < 0 or eff < 0 or eff < decl:
        e.append('SEG_ANCHOR_TRACE 引用了后声明的 liveChapter')

    # ② 盘清后刻意不动的判定链（一条都不放宽）
    for tok in ('"选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near"',
                'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
                'chapterSegs.any { it.index == st.busySeg }',
                'delay(2000); beatTick++',
                'val liveChapter: Int? = if (bookRunning) {'):
        if tok not in hub:
            e.append('判定链被动了: ' + tok[:56])
    if '"src" to "anchor"' in pr and 'SEG_ANCHOR' in pr:
        # markBusy 必须仍只改 busySeg，不碰 done / stage
        body = pr[pr.find('private fun markBusy'):pr.find('private fun emit')]
        if 'Progress(' in body or 'emit(' in body.replace('EventLog.log', ''):
            e.append('markBusy 又走 emit（R454 口径回潮）')
    # ③ 挂 CI 与认知登记
    if s['ci'].count('scripts/r455_verify.py') < 2:
        e.append('CI 没挂 r455 守门')
    if 'r455_verify.py' not in s['r135']:
        e.append('现行清单没收 r455_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'), ('aoci', 'aoci.code')):
        if 'R455' not in s[k]:
            e.append(name + ' 没登记 R455')
    if ('能力边界：静态' + '可读') not in s['self']:
        e.append('能力边界被摘')
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ('prev 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val prev = _state.value.busySeg', 'val prev = -1', 1)), 'Producer 锚点被削'),
    ('去重被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (prev == seg) return', 'if (false) return', 1)), 'Producer 锚点被削'),
    ('SEG_ANCHOR 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_ANCHOR"', '"SEG_ANCHOR_OLD"', 1)), 'Producer 锚点被削'),
    ('锚点文案被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '界面锚点=段 ${seg + 1}', '锚点', 1)), 'Producer 锚点被削'),
    ('markBusy 回潮 emit', lambda d: d.__setitem__('producer', d['producer'].replace(
        '_state.value = _state.value.copy(busySeg = seg)',
        'emit("正在生成声音", _state.value.done, _state.value.total, 0, "")', 1)),
     'markBusy 又走 emit'),
    ('SEG_ANCHOR_TRACE 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"SEG_ANCHOR_TRACE"', '"SEG_ANCHOR_TRACE_OLD"', 1)), '界面锚点被削'),
    ('真值段被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '真值段=', '段=', 1)), '界面锚点被削'),
    ('旧判定章被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '旧判定第 ${makingChapter + 1} 章', '', 1)), '界面锚点被削'),
    ('effect key 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, bookRunning, st.busySeg, liveChapter)',
        'LaunchedEffect(book.id, bookRunning)', 1)), '界面锚点被削'),
    ('定义顺序回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val liveChapter: Int? = if (bookRunning) {',
        'val liveChapterBroken: Int? = if (bookRunning) {', 1)), '判定链被动了'),
    ('R443 原串被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        '"选中第 ${makingChapter + 1} 章 · 最靠前未固化=$firstLabel · $near"',
        '"选中="', 1)), '判定链被动了'),
    ('转圈链被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'chapterSegs.any { it.index == st.busySeg }', 'false', 1)), '判定链被动了'),
    ('心跳被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(200); beatTick++', 1)), '判定链被动了'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r455_verify.py', 'scripts/r454_verify.py')), 'CI 没挂 r455 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r455_verify.py"', '"r454_verify.py"', 1)), '现行清单没收 r455_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R455', 'R454', 1)), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R455', 'R454', 1)), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R455', 'R454', 1)), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R455', 'R454', 1)), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R455', 'R454', 1)), '工程文件地图 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R455', 'R454', 1)), 'aoci.code 没登记'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '能力边界：静态' + '可读', '能力边界：已证明', 1)), '能力边界被摘'),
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
    print('R455 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R455 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R455 PASS · 两处只读锚点手写落盘 / R454 判定链零放宽 / '
          '盘清后刻意不动项有据 / 反向注入全绿')
    sys.exit(0)
