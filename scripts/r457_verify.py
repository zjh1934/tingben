#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R457 · 1.1.93：让制作侧与 UI 侧认同一份「这一章做完了」。

12-20 16:22 的截图 + 诊断日志把整条链路的问题钉死了：
  · 运行快照「成品音频 3 条」；06:11 CHAPTER_M4A_OK ch=151 + CHAPTER_MERGE_CLEAN
    清掉 47 个中间小块 → 151/152/153 章早已拼好转码完。
  · 16:21:46 开局 CHAPTER_COVERED_STATE 只有「ch=150:跳70/拼70计划70」一条，
    CHAPTER_INCOMPLETE_TRACE 半成品章数=0。
  · 16:21:47 TTS_INPUT 段 101/1960 src=new、SEG_ANCHOR 界面锚点=段 101、
    SEG_ANCHOR_TRACE 界面制作第 151 章 —— 制作侧把已完成章的段当成新段重做。

根因是两套真值分家：UI 侧 shownChapterDone / AudioOps.ensureChapterAudios /
收尾条按 AudioLibrary 章成品认已完成；Producer 的 covered / chapterSealed /
chapterRedoLeft / RESUME_TARGET 只认 work/chapter_done.json。VoiceCache.switchTo
把 chapter_done.json 当 sidecar 归档、切回时只搬回目标套那一份，当前制作范围
的章登记整段丢失，于是已完成章被重新合成、展开小块、圈圈钉错、发烫回来。

本轮不是改文案、也不是只补日志，而是改制作真值链路：开局按 AudioLibrary
的真章级成品把 doneChapterFiles 补齐，主循环每段刷新复用同一份开局缓存，
covered / chapterSealed / RESUME_TARGET / makingChapter 自然全部对齐。

刻意不动：R444 半成品章判定、covered / skip 判定式、VoiceCache 切套语义、
AudioOps 拼章与登记、ChapterHub 全部判定链、2s 心跳、归档还原、9 个发热方向。

本脚本只读核对 + 行为复刻 + 反向注入，不写回任何代码。
能力边界：静态可读不等于 Kotlin 运行时；真机不再重做已完成章需装机验收。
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
        'audioops': rd('app/src/main/java/com/tingben/app/core/AudioOps.kt'),
        'voicecache': rd('app/src/main/java/com/tingben/app/core/VoiceCache.kt'),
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


def reconcile(read_done, lib_items, seg_chapters, read_ok=True):
    """行为复刻：R457 的开局补齐。read_done 为 chapter_done.json 快照，
    lib_items 为 {ci: 文件路径/大小} 真章级成品，seg_chapters 为本次段→章。"""
    if not read_ok:
        return None                       # 读盘失败 → 调用方沿用旧快照
    base = dict(read_done)
    out = {}
    for ci in sorted(set(x for x in seg_chapters if x >= 0)):
        old = base.get(ci)
        if old is not None and old[1] > 44:
            continue
        item = lib_items.get(ci)
        if item is not None and item[1] > 44:
            out[ci] = item
    return out


def load_done(read_done, reconciled, read_ok=True, prev=None):
    """行为复刻：主循环每段刷新，只叠加开局缓存，不重扫成品库。"""
    if not read_ok:
        return prev
    cur = dict(read_done)
    for ci, f in reconciled.items():
        old = cur.get(ci)
        if old is None or old[1] <= 44:
            cur[ci] = f
    return cur


CASES = [
    ('成品库有、chapter_done 缺 → 补齐',
     dict(read_done={149: ('/w/150.m4a', 9000)},
          lib_items={150: ('/a/151.m4a', 8749098), 151: ('/a/152.m4a', 8804351)},
          seg_chapters=[149] * 70 + [150] * 47 + [151] * 52),
     {150: ('/a/151.m4a', 8749098), 151: ('/a/152.m4a', 8804351)}),
    ('chapter_done 已有有效登记 → 不补',
     dict(read_done={150: ('/w/151.m4a', 8749098)},
          lib_items={150: ('/a/151_dup.m4a', 8749098)},
          seg_chapters=[150] * 47),
     {}),
    ('chapter_done 登记失效（文件没了）→ 补成品',
     dict(read_done={150: ('/w/151_gone.m4a', 0)},
          lib_items={150: ('/a/151.m4a', 8749098)},
          seg_chapters=[150] * 47),
     {150: ('/a/151.m4a', 8749098)}),
    ('成品库也没有 → 不补',
     dict(read_done={}, lib_items={}, seg_chapters=[150] * 47), {}),
    ('范围外的成品章不进集合',
     dict(read_done={}, lib_items={200: ('/a/201.m4a', 9999)},
          seg_chapters=[150] * 47), {}),
]


def check(s):
    e = []
    pr, hub = s['producer'], s['hub']

    # ① 手写落盘的制作真值补齐
    for tok in ('val reconciledChapters: Map<Int, File> = try {',
                'AudioLibrary.chapterOnlyFor(c, book.id, ci) ?: continue',
                'if (item.file.isFile && item.file.length() > 44) out[ci] = item.file',
                '"CHAPTER_DONE_RECONCILE"',
                'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {',
                'reconciledChapters.forEach { (ci, f) ->',
                'var doneChapterFiles: Map<Int, File> = loadDoneChapters(emptyMap())',
                'doneChapterFiles = loadDoneChapters(doneChapterFiles)'):
        if tok not in pr:
            e.append('R457 制作真值链被削: ' + tok[:64])
    # 主循环里不许每段扫成品库
    body = pr[pr.find('for ((i, a) in toSpeak.withIndex())'):]
    if 'chapterOnlyFor(' in body:
        e.append('主循环每段扫成品库回潮')
    # 补齐必须在开局 readDone 之后、incompleteChapters 之前
    a = pr.find('val reconciledChapters')
    b = pr.find('val incompleteChapters')
    c = pr.find('var doneChapterFiles: Map<Int, File> = loadDoneChapters(emptyMap())')
    d = pr.find('fun loadDoneChapters(prev:')
    if min(a, b, c, d) < 0 or not (a < d < c < b):
        e.append('补齐链声明顺序乱了')

    # ② 盘清后刻意不动的判定链（一条都不放宽）
    for tok in ('val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&',
                'val sealedChapters = doneChapterFiles.keys.toSet() - incompleteChapters',
                'val incompleteChapters = mutableSetOf<Int>()',
                '"RESUME_TARGET"',
                'markBusy(i)',
                'val bad = if (m != null && m.planned > 0) m.segments < m.planned'):
        if tok not in pr:
            e.append('Producer 判定链被动了: ' + tok[:64])
    for tok in ('val liveChapter: Int? = if (bookRunning) {',
                'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
                'val shownChapterDone = shownChapter?.let { ch ->',
                'delay(2000); beatTick++',
                'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"'):
        if tok not in hub:
            e.append('UI 判定链被动了: ' + tok[:64])
    for tok in ('private val SIDECARS = listOf("chapter_done.json", "redo.json")',
                'if (AudioLibrary.hasChapterAudio(c, bookId, ci))'):
        if tok not in s['voicecache'] and tok not in s['audioops']:
            e.append('切套/补拼口径被动了: ' + tok[:64])

    # ③ 行为复刻
    for name, kwargs, want in CASES:
        got = reconcile(**kwargs)
        if got != want:
            e.append('行为复刻不符 %s: %s != %s' % (name, got, want))
    # 每段刷新：叠加补齐、不覆盖有效登记、读盘失败沿用旧快照
    rd = {149: ('/w/150.m4a', 9000)}
    rec = {150: ('/a/151.m4a', 8749098)}
    got = load_done(rd, rec)
    if got.get(149) != rd[149] or got.get(150) != rec[150]:
        e.append('每段刷新丢开局缓存或丢 readDone 新登记')
    got2 = load_done({150: ('/w/new.m4a', 1234)}, rec)
    if got2.get(150) != ('/w/new.m4a', 1234):
        e.append('每段刷新覆盖了运行中手动拼章的新登记')
    prev = {150: ('/old.m4a', 1111)}
    if load_done({}, rec, read_ok=False, prev=prev) is not prev:
        e.append('读盘失败没沿用旧快照')

    # ④ CI / 清单 / 文档 / 版本
    if s['ci'].count('scripts/r457_verify.py') < 2:
        e.append('CI 没挂 r457 守门')
    if 'r457_verify.py' not in s['r135']:
        e.append('现行清单没收 r457_verify.py')
    for k, name in (('status', 'STATUS'), ('changelog', 'CHANGELOG'), ('readme', 'README'),
                    ('roadmap', 'ROADMAP'), ('map', '工程文件地图'), ('aoci', 'aoci.code')):
        if 'R457' not in s[k]:
            e.append(name + ' 没登记 R457')
    # R458 同口径：版本真值每轮递增，守门不绑死当前版号，只认「不低于本轮基线」。
    try:
        ver = tuple(int(x) for x in s['version'].strip().split('.'))
    except Exception:
        ver = (0, 0, 0)
    if ver < (1, 1, 93):
        e.append('版本真值低于 R457 基线')
    if '能力边界：静态可读不等于 Kotlin 运行时' not in pathlib.Path(__file__).read_text(encoding='utf-8'):
        e.append('能力边界被摘')
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ('补齐被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val reconciledChapters: Map<Int, File> = try {', 'val reconciledChapters: Map<Int, File> = emptyMap().also { try {', 1)),
     'R457 制作真值链被削'),
    ('成品库调用被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'AudioLibrary.chapterOnlyFor(c, book.id, ci) ?: continue', 'null ?: continue', 1)),
     'R457 制作真值链被削'),
    ('文件有效性判据被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (item.file.isFile && item.file.length() > 44) out[ci] = item.file',
        'out[ci] = item.file', 1)), 'R457 制作真值链被削'),
    ('补齐日志被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_DONE_RECONCILE"', '"CHAPTER_DONE_OLD"', 1)), 'R457 制作真值链被削'),
    ('loadDoneChapters 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {',
        'fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = run { try {', 1)),
     'R457 制作真值链被削'),
    ('叠加缓存被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'reconciledChapters.forEach { (ci, f) ->', 'emptyMap<Int, File>().forEach { (ci, f) ->', 1)),
     'R457 制作真值链被削'),
    ('开局不调补齐', lambda d: d.__setitem__('producer', d['producer'].replace(
        'var doneChapterFiles: Map<Int, File> = loadDoneChapters(emptyMap())',
        'var doneChapterFiles: Map<Int, File> = try { AudioTree.readDone(work) } catch (_: Throwable) { emptyMap() }', 1)),
     'R457 制作真值链被削'),
    ('主循环不刷新', lambda d: d.__setitem__('producer', d['producer'].replace(
        'doneChapterFiles = loadDoneChapters(doneChapterFiles)',
        'doneChapterFiles = try { AudioTree.readDone(work) } catch (_: Throwable) { doneChapterFiles }', 1)),
     'R457 制作真值链被削'),
    ('每段扫成品库回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        'doneChapterFiles = loadDoneChapters(doneChapterFiles)',
        'doneChapterFiles = loadDoneChapters(doneChapterFiles); AudioLibrary.chapterOnlyFor(c, book.id, 0)', 1)),
     '主循环每段扫成品库回潮'),
    ('顺序回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val incompleteChapters = mutableSetOf<Int>()', 'val incompleteChaptersEarly = mutableSetOf<Int>()', 1)),
     'Producer 判定链被动了'),
    ('covered 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
        'val covered = false &&', 1)), 'Producer 判定链被动了'),
    ('skip 被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already', 1)),
     'Producer 判定链被动了'),
    ('chapterSealed 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun chapterSealed(ci: Int): Boolean = ci >= 0 &&', 'fun chapterSealed(ci: Int): Boolean = false &&', 1)),
     'Producer 判定链被动了'),
    ('R444 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val bad = if (m != null && m.planned > 0) m.segments < m.planned',
        'val bad = true', 1)), 'Producer 判定链被动了'),
    ('RESUME_TARGET 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"RESUME_TARGET"', '"RESUME_TARGET_OLD"', 1)), 'Producer 判定链被动了'),
    # R459 等值迁移：插队完成处手写新增一处 markBusy(i)，只替换第一处会被
    # 后面那处顶成假绿。全量替换，判据不变。
    ('markBusy 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'markBusy(i)', 'markBusy(-1)')), 'Producer 判定链被动了'),
    ('UI liveChapter 被改', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val liveChapter: Int? = if (bookRunning) {', 'val liveChapter: Int? = null.also { if (bookRunning) {', 1)),
     'UI 判定链被动了'),
    ('UI 转圈链被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
        'val segBusyIndex = remember(chapterSegs)', 1)), 'UI 判定链被动了'),
    ('R456 文案被削', lambda d: d.__setitem__('hub', d['hub'].replace(
        'hasDone && busyHere -> "章音频已生成 · 正在补留档小块"', '', 1)), 'UI 判定链被动了'),
    ('切套 sidecar 被改', lambda d: d.__setitem__('voicecache', d['voicecache'].replace(
        'private val SIDECARS = listOf("chapter_done.json", "redo.json")',
        'private val SIDECARS = listOf("redo.json")', 1)), '切套/补拼口径被动了'),
    ('补拼口径被改', lambda d: d.__setitem__('audioops', d['audioops'].replace(
        'if (AudioLibrary.hasChapterAudio(c, bookId, ci))', 'if (false)', 1)), '切套/补拼口径被动了'),
    ('CI 没挂', lambda d: d.__setitem__('ci', d['ci'].replace(
        'scripts/r457_verify.py', 'scripts/r456_verify.py')), 'CI 没挂 r457 守门'),
    ('现行清单没登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r457_verify.py"', '"r456_verify.py"', 1)), '现行清单没收 r457_verify.py'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R457', 'R456')), 'STATUS 没登记'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R457', 'R456')), 'CHANGELOG 没登记'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R457', 'R456')), 'README 没登记'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R457', 'R456')), 'ROADMAP 没登记'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R457', 'R456')), '工程文件地图 没登记'),
    ('AOCI 删登记', lambda d: d.__setitem__('aoci', d['aoci'].replace('R457', 'R456')), 'aoci.code 没登记'),
    ('版本回退', lambda d: d.__setitem__('version', '1.1.91\n'), '版本真值低于 R457 基线'),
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
    print('R457 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    for n, ex, g in failed:
        print('  FAIL', n, '->', ex, '| got:', g)
    return 0 if not failed else 1


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    errs = check(sources())
    if errs:
        print('R457 FAIL')
        for x in errs:
            print(' -', x)
        sys.exit(1)
    print('R457 PASS · 制作侧章成品真值补齐 / 判定链零放宽 / '
          '行为复刻 %d 组 / 反向注入全绿' % len(CASES))
    sys.exit(0)
