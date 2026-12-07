#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R444 · 「跳章制作必须解决掉」+ 两球并存（只读守门）。

用户 2026-12-06 明确：「跳章制作那种太难受，那个问题必须解决掉」，并纠正
01:34 截图里右下红色半圆**不是听本的球**、是别的 App 的悬浮球；同时指出
听本的朗读球跟「跟进度的悬浮球」不能共存（次要）。

之前 R438 一直等「带 `拼S计划P` 的真机日志」才动主循环。用户这次要求不再等：
本轮改成**运行时用磁盘真值自证**，不靠猜、也不靠日志。

根因（代码可证，研究员独立复核一致）：
  Producer 主循环 `covered` 只看「章音频文件在不在」，不校验那份章音频
  当初拼了几段。只拼了 61 块的半成品章照样把整章剩余 21 段全部跳过；
  `chapterSealed` 也认它完成；`sealedChapters` 把逐章表钉成 1f →
  `makingChapter` 跳到下一章 → 目录页在第 6 章 0/33 转圈，第 5 章 61/82 停住。

本轮改动（3 个 Kotlin 文件）：
  ① 新增 `incompleteChapters`：有 R437 元数据时 `segments < planned` 精确判；
     旧记录无元数据时只在「散 wav 部分残留」（0 < have < need，need 扣 SegDrops）
     才认。完整章删光小块 / 保留全部小块 / 强杀残留整章小块 都不进集合，
     **不会让已做好的章被整章重做**（研究员复核的三个反例逐条挡住）。
  ② 五处接入：`sealedChapters` 排除、`chapterSealed` 失效、扫盘 covered 失效、
     主循环 covered 失效、`tryMergeChapter.already` 失效；拼章成功 `remove(ci)`，
     本轮不自愈成反复重拼。新增只读 `CHAPTER_INCOMPLETE_TRACE` 把每章的
     拼入/计划/散 wav/需求段数摆出来。
     判定链公式 `skip` / `restoredDone` / `halted` 一字未动，只换 covered 输入。
  ③ 两球并存：`ClipBallService.showView()` 初始 x 也读 `Prefs.overlaySnap /
     overlayEdgeHide`（R443 让进度球读了，朗读球还在用固定默认，两套口径
     看着就像不能共存）；清理两处过时「制作中让位隐藏」注释。R436 去掉的
     alpha=0 主动互斥不许回潮。

**能力边界**：纯内存复刻的是半成品判据与初始落点口径，不是 Kotlin 运行时行为；
它证明判据不漏放、不误判，不证明用户那台机器上跳章的每一种成因都被消除。
--selftest 用源码注入 + 隔离 exec 行为探针证明判据不被同名锚顶替成假绿。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'hub': APP / 'ChapterHub.kt',
    'clip': APP / 'ClipBallService.kt',
    'ov': APP / 'OverlayProgress.kt',
    'policy': APP / 'OverlayLayoutPolicy.kt',
    'tree': APP / 'core/AudioTree.kt',
    'ops': APP / 'core/AudioOps.kt',
    'r438': ROOT / 'scripts/r438_diag_verify.py',
    'r440': ROOT / 'scripts/r440_verify.py',
    'r441': ROOT / 'scripts/r441_verify.py',
    'r443': ROOT / 'scripts/r443_verify.py',
    'r436': ROOT / 'scripts/r436_verify.py',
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


# 真机证据常量（只读，不作代码判据）
EVIDENCE = {
    'shot_ch5_done': 61, 'shot_ch5_total': 82, 'shot_ch5_gap': 21,
    'shot_ch6': '0/33 段 · 格子 1 蓝圈转圈',
    'log_skip': '跳过 267 段 · wav=61 chapter=206',
    'log_ver': '1.1.78',
    'red_ball': '别的 App 的悬浮球，不是听本的（用户 2026-12-06 纠正）',
    'version_visible_in_shot': False,
}


def chapter_incomplete(meta, have, need, planned):
    """复刻 Producer 开局 `incompleteChapters` 的判定。

    meta: None 或 (segments, planned)；旧记录为 None。
    have: 该章磁盘上还留着的散 wav 数（已扣 SegDrops）
    need: 该章本该有声音的段数（已扣 SegDrops）
    planned: plannedSegmentsOf 的值（-1 = 未知，仅作日志口径）
    """
    if meta is not None and meta[1] > 0:
        return meta[0] < meta[1]                 # ① R437 精确元数据
    return have > 0 and have < need             # ② 旧记录：只认「部分残留」


def covered(meta, have, need, has_done_file, has_own_wav, incomplete):
    """复刻扫盘 / 主循环 covered：半成品章一律不覆盖跳过。"""
    return has_done_file and not incomplete and not has_own_wav


def skip_of(cov, own_wav, redo):
    """`val skip = (covered || already) && !redoSeg` 一字未动。"""
    return (cov or own_wav) and not redo


CASES = [
    ('半成品·有元数据 S<P', dict(meta=(61, 82), have=61, need=82, planned=82), True),
    ('完整·有元数据 S=P', dict(meta=(82, 82), have=0, need=82, planned=82), False),
    ('半成品·旧记录部分散 wav（截图）', dict(meta=None, have=61, need=82, planned=82), True),
    ('反例一 强杀残留整章散 wav', dict(meta=None, have=82, need=82, planned=82), False),
    ('反例二 完整章删光小块', dict(meta=None, have=0, need=82, planned=82), False),
    ('反例三 完整章按设置保留全部小块', dict(meta=None, have=82, need=82, planned=82), False),
    ('SegDrops 删过段的完整章', dict(meta=None, have=76, need=76, planned=82), False),
    ('SegDrops 删过段的半成品章', dict(meta=None, have=55, need=76, planned=82), True),
    ('元数据 planned=0 回落旧口径', dict(meta=(61, 0), have=61, need=82, planned=82), True),
    ('空章 need=0', dict(meta=None, have=0, need=0, planned=0), False),
]


def run_cases(cases=CASES):
    bad = []
    for name, kw, want in cases:
        got = chapter_incomplete(**kw)
        if got != want:
            bad.append('%s: 得 %s 期望 %s' % (name, got, want))
    # covered / skip 联动：半成品章的缺口段必须真的合成
    inc = chapter_incomplete(None, 61, 82, 82)
    cov = covered(None, 61, 82, True, False, inc)
    if cov or skip_of(cov, False, False):
        bad.append('半成品章缺口段仍被 covered/skip 吞掉')
    if not skip_of(covered(None, 61, 82, True, True, inc), True, False):
        bad.append('半成品章已有散 wav 的段应仍走 already 跳过')
    full = dict(meta=(82, 82), have=0, need=82, planned=82)
    inc2 = chapter_incomplete(**full)
    if not covered((82, 82), 0, 82, has_done_file=True,
                   has_own_wav=False, incomplete=inc2):
        bad.append('完整章无散 wav 段应仍被 covered 跳过（不重做）')
    # 证据常量自洽
    if EVIDENCE['shot_ch5_total'] - EVIDENCE['shot_ch5_done'] != EVIDENCE['shot_ch5_gap']:
        bad.append('证据常量：82-61 应为 21')
    if EVIDENCE['version_visible_in_shot']:
        bad.append('证据常量：截图里看不到版本号')
    return bad


def probe_self(text):
    ns = {'__name__': 'r444_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r444_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    f, c, rc = ns.get('chapter_incomplete'), ns.get('covered'), ns.get('run_cases')
    if f is None or c is None or rc is None:
        return ['复刻行为探针: chapter_incomplete / covered / run_cases 被摘']
    for kw, want in [(({'meta': (61, 82), 'have': 61, 'need': 82, 'planned': 82}), True),
                     (({'meta': None, 'have': 61, 'need': 82, 'planned': 82}), True),
                     (({'meta': None, 'have': 0, 'need': 82, 'planned': 82}), False),
                     (({'meta': None, 'have': 82, 'need': 82, 'planned': 82}), False)]:
        try:
            got = f(**kw)
        except Exception as ex:
            got = 'EXC:' + type(ex).__name__
        if got != want:
            bad.append('复刻行为探针: chapter_incomplete%s 得 %s 期望 %s' % (kw, got, want))
    if c(None, 61, 82, True, False, True):
        bad.append('复刻行为探针: 半成品章 covered 未失效')
    try:
        r = rc()
        if r:
            bad.append('复刻行为探针: 注入后用例红 ' + r[0][:56])
    except Exception as ex:
        bad.append('复刻行为探针: run_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    p, cl = s['producer'], s['clip']

    # ① 开局半成品章判定（判据、细节、日志）
    for tok in ('val chapterSegsAtStart = LinkedHashMap<Int, MutableList<Int>>()',
                'val doneMetaAtStart = try { AudioTree.readDoneMeta(work) }',
                'val incompleteChapters = mutableSetOf<Int>()',
                'val need = segs.count { j ->',
                'val have = segs.count { j ->',
                '!SegDrops.matches(dropSnap, dropWav(j), dropText(j)) &&',
                'File(work, dropWav(j)).let { it.isFile && it.length() > 44 }',
                'val bad = if (m != null && m.planned > 0) m.segments < m.planned',
                'else have > 0 && have < need',
                'if (bad) incompleteChapters.add(ci)',
                '"CHAPTER_INCOMPLETE_TRACE"',
                '"半成品章数=${incompleteChapters.size} · "',
                'fields = mapOf("src" to "start")'):
        if tok not in p:
            e.append('半成品章判定被削: ' + tok[:60])
    if 'EventLog.Level.TRACE' not in p[p.find('"CHAPTER_INCOMPLETE_TRACE"'):p.find('"CHAPTER_INCOMPLETE_TRACE"') + 420]:
        e.append('CHAPTER_INCOMPLETE_TRACE 应是 TRACE')

    # ② 五处接入 + 成功后 remove
    for tok in ('val sealedChapters = doneChapterFiles.keys.toSet() - incompleteChapters',
                'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&\n            ci !in incompleteChapters &&',
                'val covered = ci >= 0 && ci !in incompleteChapters &&',
                'val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&\n                    ci !in incompleteChapters &&',
                'val already = ci !in incompleteChapters &&',
                'incompleteChapters.remove(ci)'):
        if tok not in p:
            e.append('半成品章接入被削: ' + tok[:62])
    # 四处显式 `ci !in incompleteChapters`（扫盘 covered / chapterSealed /
    # already / 主循环 covered）+ 第五处 sealedChapters 用集合减法。
    if p.count('ci !in incompleteChapters') < 4:
        e.append('半成品章接入少于四处')

    # ③ 判定链公式一字未动（R445 只给 chapterSnapshot 加「跳过段不重复计数」
    #    条件，restoredDone / skip / halted 三个公式仍原样）
    for tok in ('val skip = (covered || already) && !redoSeg',
                'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress',
                'if (!dropped && !hasWav && (redo || !covered)) {',
                'val chapterSnapshot = if (!skip && wavs.size > segStart) {',
                'val countedAtStart = BooleanArray(annotated.size)',
                'countedAtStart[i] = true',
                'if (ci >= 0 && ci !in sealedChapters && !countedAtStart[i])',
                '"CHAPTER_COVERED_STATE"',
                '"CHAPTER_COVERED_SKIP"',
                '"RESUME_TARGET"'):
        if tok not in p:
            e.append('判定链 / 前三轮被削: ' + tok[:60])
    if '"CHAPTER_MAKING_TRACE"' not in s['hub']:
        e.append('R443 逐章诊断被削')

    # ④ R437 元数据与拼章写回仍在（自愈靠它）
    for tok in ('data class DoneMeta(val segments: Int, val planned: Int)',
                'fun readDoneMeta(dir: File): Map<Int, DoneMeta>',
                'if (segments >= 0 && planned >= 0) meta[chapter] = DoneMeta(segments, planned)'):
        if tok not in s['tree']:
            e.append('R437 元数据链被削: ' + tok[:56])
    if 'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)' not in s['ops']:
        e.append('R437 自动拼章写回元数据被削')

    # ⑤ 两球并存
    for tok in ('val (dx0, dy) = OverlayLayoutPolicy.default(this, ball)',
                'val dx = if (Prefs.overlaySnap(this))',
                'OverlayLayoutPolicy.edgeX(this, false, ball, Prefs.overlayEdgeHide(this))',
                'else dx0',
                '现在两球并存，只跟着设置里的不透明度走；制作中不再偷偷藏球。',
                'R436/R444 · 两球并存：窗口常在'):
        if tok not in cl:
            e.append('两球并存被削: ' + tok[:60])
    if '制作中把球让位隐藏' in cl or 'alpha = 0f' in cl or 'alpha = 0F' in cl:
        e.append('朗读球主动互斥回潮')
    if 'val ball = OverlayLayoutPolicy.ballPx(app)' not in s['ov']:
        e.append('R443 进度球初始落点被削')
    if 'y = (dm.heightPixels * 0.40f).toInt()' not in s['ov'] or \
       '* 0.25f).toInt()' not in s['policy']:
        e.append('两球 25% / 40% 高度错开被改')

    # ⑥ 老守门判据本身不许被改坏
    for k, tok in (('r440', 'def verdict(s, p):'), ('r441', 'def scan(flags):'),
                   ('r443', 'def grid_head_status(space_full, running, is_live, redoing):'),
                   ('r438', 'def read_done_meta(records):')):
        if tok not in s[k]:
            e.append(k + ' 判据被改: ' + tok[:50])

    # ⑦ 本脚本自身口径
    for tok in ('def chapter_incomplete(meta, have, need, planned):',
                'def covered(meta, have, need, has_done_file, has_own_wav, incomplete):',
                'def skip_of(cov, own_wav, redo):',
                'def run_cases(cases=CASES):', 'def probe_self(text):',
                '不是 Kotlin 运行时行为'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in run_cases())

    # ⑧ 挂载与登记
    if not re.search(r'run: python3 scripts/r444_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r444')
    if 'python3 scripts/r444_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r444')
    if '"r444_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r444')
    for k in ('status', 'map', 'code'):
        if 'R444' not in s[k]:
            e.append(k + ' 没登记 R444')
    return e


BAD = [
    ('判定集合被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val incompleteChapters = mutableSetOf<Int>()', '')), '半成品章判定被削'),
    ('metadata 精确判被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val bad = if (m != null && m.planned > 0) m.segments < m.planned',
        'val bad = false')), '半成品章判定被削'),
    ('旧记录兜底放宽成 have<need', lambda d: d.__setitem__('producer', d['producer'].replace(
        'else have > 0 && have < need', 'else have < need')), '半成品章判定被削'),
    ('旧记录兜底放宽成 have>0', lambda d: d.__setitem__('producer', d['producer'].replace(
        'else have > 0 && have < need', 'else have > 0')), '半成品章判定被削'),
    ('need 不扣 SegDrops', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val need = segs.count { j ->\n                !SegDrops.matches(dropSnap, dropWav(j), dropText(j)) }',
        'val need = segs.size')), '半成品章判定被削'),
    ('have 不验文件大小', lambda d: d.__setitem__('producer', d['producer'].replace(
        'File(work, dropWav(j)).let { it.isFile && it.length() > 44 }', 'true')), '半成品章判定被削'),
    ('开局诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_INCOMPLETE_TRACE"', '')), '半成品章判定被削'),
    ('sealedChapters 不排除', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val sealedChapters = doneChapterFiles.keys.toSet() - incompleteChapters',
        'val sealedChapters = doneChapterFiles.keys.toSet()')), '半成品章接入被削'),
    ('chapterSealed 不失效', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&\n            ci !in incompleteChapters &&',
        'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&')), '半成品章接入被削'),
    ('扫盘 covered 不失效', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val covered = ci >= 0 && ci !in incompleteChapters &&',
        'val covered = ci >= 0 &&')), '半成品章接入被削'),
    ('主循环 covered 不失效', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&\n                    ci !in incompleteChapters &&',
        'val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&')), '半成品章接入被削'),
    ('already 不失效', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val already = ci !in incompleteChapters &&', 'val already =')), '半成品章接入被削'),
    ('拼成功不 remove', lambda d: d.__setitem__('producer', d['producer'].replace(
        'incompleteChapters.remove(ci)', '')), '半成品章接入被削'),
    ('skip 公式被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = covered || already')), '判定链'),
    ('R445 跳过段又重复计数', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val chapterSnapshot = if (!skip && wavs.size > segStart) {',
        'val chapterSnapshot = if (wavs.size > segStart) {')), '判定链'),
    ('R445 开局位图被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val countedAtStart = BooleanArray(annotated.size)', '')), '判定链'),
    ('R445 重做段不去重', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (ci >= 0 && ci !in sealedChapters && !countedAtStart[i])',
        'if (ci >= 0 && ci !in sealedChapters)')), '判定链'),
    ('restoredDone 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
        'val restoredDone = toSpeak.size')), '判定链'),
    ('R440 开局诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_STATE"', '')), '判定链'),
    ('R441 对账被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"RESUME_TARGET"', '')), '判定链'),
    ('R437 元数据写回被摘', lambda d: d.__setitem__('ops', d['ops'].replace(
        'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)', '')), 'R437 自动拼章写回'),
    ('朗读球初始落点不读设置', lambda d: d.__setitem__('clip', d['clip'].replace(
        'val dx = if (Prefs.overlaySnap(this))', 'val dx = if (false)')), '两球并存被削'),
    ('朗读球不读半隐藏', lambda d: d.__setitem__('clip', d['clip'].replace(
        'OverlayLayoutPolicy.edgeX(this, false, ball, Prefs.overlayEdgeHide(this))',
        'dx0')), '两球并存被削'),
    ('朗读球 alpha=0 回潮', lambda d: d.__setitem__('clip', d['clip'].replace(
        'alpha = Prefs.overlayAlpha(this@ClipBallService)', 'alpha = 0f')), '朗读球主动互斥回潮'),
    ('两球并存注释被摘', lambda d: d.__setitem__('clip', d['clip'].replace(
        '现在两球并存，只跟着设置里的不透明度走；制作中不再偷偷藏球。', '')), '两球并存被削'),
    ('R436/R444 注释被摘', lambda d: d.__setitem__('clip', d['clip'].replace(
        'R436/R444 · 两球并存：窗口常在', '')), '两球并存被削'),
    ('进度球初始落点被摘', lambda d: d.__setitem__('ov', d['ov'].replace(
        'val ball = OverlayLayoutPolicy.ballPx(app)', '')), 'R443 进度球初始落点被削'),
    ('两球高度错开被改', lambda d: d.__setitem__('ov', d['ov'].replace(
        'y = (dm.heightPixels * 0.40f).toInt()', 'y = (dm.heightPixels * 0.25f).toInt()')), '两球 25% / 40%'),
    ('复刻精确判改错', lambda d: d.__setitem__('self', d['self'].replace(
        "        return meta[0] < meta[1]                 # ① R437 精确元数据",
        "        return False                              # ① R437 精确元数据")), '复刻行为探针'),
    ('复刻兜底放宽', lambda d: d.__setitem__('self', d['self'].replace(
        '    return have > 0 and have < need             # ② 旧记录：只认「部分残留」',
        '    return have < need                         # ② 旧记录：只认「部分残留」')), '复刻行为探针'),
    ('复刻 covered 不认半成品', lambda d: d.__setitem__('self', d['self'].replace(
        '    return has_done_file and not incomplete and not has_own_wav',
        '    return has_done_file and not has_own_wav')), '复刻行为探针'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时行为', '完全等价于真机')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r444_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r444_verify.py --selftest', 'python3 scripts/r444_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r444_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R444', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R444', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R444', 'R000')), 'code'),
]


def case_mutations():
    out = []
    for i, (name, kw, want) in enumerate(CASES):
        broken = list(CASES)
        broken[i] = (name, kw, not want)
        out.append(('用例期望被改: ' + name, broken))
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
    print('R444 反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R444 FAIL %d 项' % len(e))
        return 1
    print('R444 PASS · 半成品章运行时自证（元数据精确判 + 旧记录部分残留兜底）/ '
          'covered 与 chapterSealed 五处接入 / 判定链公式零改动 / '
          '两球初始落点同一套设置 / 逻辑用例 %d 组全绿' % len(CASES))
    return 0


if __name__ == '__main__':
    sys.exit(main())
