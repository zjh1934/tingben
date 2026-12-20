#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R437 · 用户六条反馈的第二批：目录页卡顿实修 + 跳章诊断真值打底。

用户 2026-12-05 原话要点：
  「书籍目录页非常非常的卡」；
  「点继续制作，之前在制作的那一张还没制作完，他就把那一章的音频小块
   合成一块（合没合完我也不知道），然后跳到下一张去转圈」。

本批做了什么：
  A · 卡顿（实修，代码可证）：
     · diskKey 去掉 st.stage（阶段只是文案，一变就全盘 chapterSnapshot）；
     · mergeReady 与整本计划两个 effect 去掉 localTick / liveChapter，改成
       切书 / 重分章（planTick）/ 运行翻转 / 任务切换才重扫；
     · 心跳去掉 localTick 重启、1s→2s；liveChapter 必须留在 key（它是普通
       val 不是 State，去掉就一直 stat 旧章）；
     · segBusyIndex 去掉 st.done（每段重算，但它不参与判定）。
     都是「降频率 / 去 key / 加缓存」，业务语义一字未动。
  B · 跳章（不猜着改主循环，只把真值钉死）：
     已确证的机制是 Producer 主循环 covered（该章已有章音频）会把该章
     剩余段全部跳过、ChapterHub 又把 r.audio != null 当 diskDone=1f，
     于是圈圈跳下一章。但「那份章音频是不是半成品、谁生成的」尚无真机
     日志，R432 的教训就是「停机出口各写各的」，不拿猜的换猜的。
     本批只加只读诊断：chapter_done.json 写 segments/planned 元数据、
     两处拼章留对照日志、covered 按章汇总日志。下一轮真机回执一到，
     就能判「拼入块数 < 计划段数」是不是真因，再改主循环。

**判据改准不放宽**：r112 从「diskKey 必须含 stage」翻成「不许含 stage/done」
且仍须含 running；r151 的整本计划 key 换成新锚并加旧形态负空间；r257 的
段列表 effect 定位按新 key 迁移，仍守「段列表 effect 不许挂回溯补拼」。
三份老守门的反向注入都补了分家用例，旧 key 回潮照样红。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'hub': APP / 'ChapterHub.kt',
    'tree': APP / 'core/AudioTree.kt',
    'ops': APP / 'core/AudioOps.kt',
    'producer': APP / 'core/Producer.kt',
    'r112': ROOT / 'scripts/r112_verify.py',
    'r151': ROOT / 'scripts/r151_verify.py',
    'r257': ROOT / 'scripts/r257_verify.py',
    'r100': ROOT / 'scripts/r100_chain_verify.py',
    'r346': ROOT / 'scripts/r346_verify.py',
    'r361': ROOT / 'scripts/r361_verify.py',
    'r231': ROOT / 'scripts/r231_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []
    hub, tree, ops, prod = s['hub'], s['tree'], s['ops'], s['producer']
    r112, r151, r257 = s['r112'], s['r151'], s['r257']

    # ① 目录页降频：五处 key
    # R448 · diskKey 升级为「运行翻转 + 章成品数据变更」，判据跟着走：
    # 仍必须含 running 与 doneStamp，仍禁 stage / st.done，一条不放宽。
    if 'val diskKey = "${!st.running}|$doneStamp"' not in hub:
        e.append('diskKey 没收敛成运行态 + 章成品数据变更')
    if 'val diskKey = "${!st.running}|${st.stage}"' in hub:
        e.append('diskKey 的 stage 维度回潮')
    if re.search(r'val diskKey = "[^"]*st\.done', hub):
        e.append('diskKey 又绑段进度')
    for tok in ('LaunchedEffect(book.id, st.running, refresh, task?.bookId) {',
                'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {'):
        if tok not in hub:
            e.append('IO effect 新 key 缺: ' + tok[:70])
    for tok in ('LaunchedEffect(book.id, st.running, localTick, task?.bookId)',
                'LaunchedEffect(book.id, st.running, localTick, task?.bookId, liveChapter)'):
        if tok in hub:
            e.append('整本计划/小块份数被 localTick 驱动回潮: ' + tok[:60])
    # 心跳必须留 liveChapter：普通 val，去掉就一直 stat 旧章
    if 'LaunchedEffect(book.id, st.running, liveChapter, hubByChapter) {' not in prod_hub_heartbeat(hub):
        e.append('心跳 key 不对（liveChapter / localTick）')
    if 'delay(2000); beatTick++' not in hub:
        e.append('心跳没降到 2 秒')
    if 'delay(1000); beatTick++' in hub:
        e.append('心跳还是 1 秒')
    if 'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)' not in hub:
        e.append('segBusyIndex 仍把 st.done 当 key')
    # 整本计划仍只有一份读盘、仍按章索引（R150 / R287 守恒）
    if 'var hubByChapter by remember(book.id)' not in hub:
        e.append('整本计划缓存被摘')
    if 'Workbench.segments(c, t)' not in hub or 'Workbench.segChapters(c, t)' not in hub:
        e.append('段/章映射读盘链被削')
    if 'AudioLibrary.chapterSnapshot(c, book.id)' not in hub:
        e.append('磁盘章快照单次查询被削')
    if 'if (disk != null) delay(350)' not in hub:
        e.append('磁盘读防抖被摘')

    # ② 跳章诊断真值：元数据 + 两处拼章 + covered 汇总
    for tok in ('data class DoneMeta(val segments: Int, val planned: Int)',
                'fun readDoneMeta(dir: File): Map<Int, DoneMeta>',
                'o.optInt("segments", -1)', 'o.optInt("planned", -1)',
                'meta: Map<Int, DoneMeta> = readDoneMeta(dir)',
                'fun markDone(dir: File, chapter: Int, file: File,',
                'segments: Int = -1, planned: Int = -1',
                'cur[chapter] = file', 'return writeDone(dir, cur, meta)'):
        if tok not in tree:
            e.append('AudioTree 缺元数据: ' + tok[:60])
    if tree.count('fun markDone(') != 1:
        e.append('markDone 出现多份实现')
    # 旧记录无字段必须按未知处理，不能把 -1 当 0 判半成品
    if 'if (seg < 0 || plan < 0) return@mapNotNull null' not in tree:
        e.append('旧记录元数据兼容被摘')
    for tok in ('fun plannedSegmentsOf(work: File, chapter: Int): Int',
                'seg_chapters.json', 'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)',
                'val marked = manualWork', 'val marked = work?.let {',
                '"CHAPTER_MERGE_META"', '"CHAPTER_MERGE_ONE"'):
        if tok not in ops:
            e.append('AudioOps 缺拼章诊断: ' + tok[:62])
    # 手动 / 自动两条路径各一次，全量计数防「只改一处就绿」
    if ops.count('AudioTree.markDone(') != 2 or \
            ops.count('AudioTree.markDone(it, chapter, enc.file, parts.size, planned)') != 2:
        e.append('手动/自动两条拼章路径没都写元数据')
    if '计划 $planned 块' not in ops:
        e.append('拼章日志没带计划段数对照')
    for tok in ('val coveredByChapter = mutableMapOf<Int, Int>()',
                'AudioTree.readDoneMeta(work)', '"CHAPTER_COVERED_SKIP"',
                'coveredByChapter[cci] = (coveredByChapter[cci] ?: 0) + 1',
                'coveredByChapter.clear()'):
        if tok not in prod:
            e.append('Producer 缺 covered 诊断: ' + tok[:60])
    # 诊断不得改判定：covered / skip / chapterSealed / halted 原样
    for tok in ('val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&',
                'val skip = (covered || already) && !redoSeg',
                'fun chapterSealed(ci: Int): Boolean',
                'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress'):
        if tok not in prod:
            e.append('续跑判定链被顺手改了: ' + tok[:58])

    # ③ 老守门判据按现状迁移，且不许假绿
    for tok in ('把段进度/阶段文案当成磁盘变化信号', '磁盘读 key 缺运行状态维度',
                "'val diskKey = \"${!st.running}|$doneStamp\"'", '读盘 key 又绑阶段文案'):
        if tok not in r112:
            e.append('r112 判据没按 R437 迁移: ' + tok[:50])
    for tok in ('LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {',
                'LaunchedEffect(book.id, st.running, refresh, task?.bookId) {',
                '整本计划退化成每段全扫', '整本计划退化成切章全扫'):
        if tok not in r151:
            e.append('r151 判据没按 R437 迁移: ' + tok[:56])
    if 'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {' not in r257:
        e.append('r257 段列表定位没按 R437 迁移')
    # markDone 多带 segments/planned 后，四份绑死旧签名的老守门必须同步迁移，
    # 且注入改全量替换（同名锚在手动/自动两条路径各一份，只删一处会假绿）。
    NEW_MARK = 'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)'
    OLD_MARK = 'AudioTree.markDone(it, chapter, enc.file)'
    for k in ('r100', 'r346', 'r361', 'r231'):
        if NEW_MARK not in s[k]:
            e.append(k + ' 没按 R437 新签名迁移')
        if OLD_MARK in s[k]:
            e.append(k + ' 旧锚回潮')
    if "replace(snip, '')" not in s['r100']:
        e.append('r100_chain 注入没改成全量替换（第二处同名锚会假绿）')

    # ④ 挂载与文档
    if not re.search(r'run: python3 scripts/r437_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r437')
    if 'python3 scripts/r437_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r437')
    if '"r437_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r437')
    if 'R437' not in s['status'] or 'R437' not in s['map'] or 'R437' not in s['code']:
        e.append('STATUS / 地图 / 认知索引没登记 R437')
    return e


def prod_hub_heartbeat(hub):
    """只截心跳 effect 那一段，避免别处的同名串顶替成假绿。"""
    i = hub.find('var beatTick by remember')
    j = hub.find('LaunchedEffect(book.id, st.running, localTick) {', i)
    return hub[i:j] if i >= 0 else ''


BAD = [
    ('diskKey 回潮 stage', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val diskKey = "${!st.running}|$doneStamp"', 'val diskKey = "${!st.running}|${st.stage}"')), 'stage 维度回潮'),
    ('diskKey 回潮 st.done', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val diskKey = "${!st.running}|$doneStamp"', 'val diskKey = "${!st.running}|${st.done}"')), '又绑段进度'),
    ('diskKey 丢 running', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val diskKey = "${!st.running}|$doneStamp"', 'val diskKey = "book.id"')), '没收敛成运行态'),
    ('mergeReady 回潮 localTick', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, refresh, task?.bookId) {',
        'LaunchedEffect(book.id, st.running, localTick, task?.bookId) {')), '被 localTick 驱动回潮'),
    ('整本计划回潮 localTick', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {',
        'LaunchedEffect(book.id, st.running, localTick, task?.bookId, liveChapter) {')), '新 key 缺'),
    ('整本计划退化成每段全扫', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {',
        'LaunchedEffect(book.id, st.running, localTick, task?.bookId, st.done) {')), '新 key 缺'),
    ('planTick 被摘（重分章不重读）', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {',
        'LaunchedEffect(book.id, st.running, refresh, task?.bookId) {')), '新 key 缺'),
    ('心跳回潮 1 秒', lambda d: d.__setitem__('hub', d['hub'].replace(
        'delay(2000); beatTick++', 'delay(1000); beatTick++')), '心跳没降到 2 秒'),
    ('心跳丢 liveChapter', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, liveChapter, hubByChapter) {',
        'LaunchedEffect(book.id, st.running, hubByChapter) {')), '心跳 key 不对'),
    ('心跳回潮 localTick 重启', lambda d: d.__setitem__('hub', d['hub'].replace(
        'LaunchedEffect(book.id, st.running, liveChapter, hubByChapter) {',
        'LaunchedEffect(book.id, st.running, localTick, liveChapter, hubByChapter) {')), '心跳 key 不对'),
    ('segBusyIndex 回潮 st.done', lambda d: d.__setitem__('hub', d['hub'].replace(
        'val segBusyIndex = remember(chapterSegs, st.running, shownChapter, liveChapter, ui, st.busySeg)',
        'val segBusyIndex = remember(chapterSegs, st.running, st.done, shownChapter, liveChapter, ui)')), '仍把 st.done 当 key'),
    ('整本计划缓存被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'var hubByChapter by remember(book.id)', '', 1)), '整本计划缓存被摘'),
    ('磁盘读防抖被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'if (disk != null) delay(350)', '')), '磁盘读防抖被摘'),
    ('AudioTree 元数据类被摘', lambda d: d.__setitem__('tree', d['tree'].replace(
        'data class DoneMeta(val segments: Int, val planned: Int)', '')), 'AudioTree 缺元数据'),
    ('readDoneMeta 被摘', lambda d: d.__setitem__('tree', d['tree'].replace(
        'fun readDoneMeta(dir: File): Map<Int, DoneMeta>', 'fun goneMeta(')), 'AudioTree 缺元数据'),
    ('旧记录兼容被摘', lambda d: d.__setitem__('tree', d['tree'].replace(
        'if (seg < 0 || plan < 0) return@mapNotNull null', '')), '旧记录元数据兼容被摘'),
    ('writeDone 不保留元数据', lambda d: d.__setitem__('tree', d['tree'].replace(
        'meta: Map<Int, DoneMeta> = readDoneMeta(dir)', '')), 'AudioTree 缺元数据'),
    ('markDone 丢 segments/planned', lambda d: d.__setitem__('tree', d['tree'].replace(
        'segments: Int = -1, planned: Int = -1', '')), 'AudioTree 缺元数据'),
    ('markDone 不写 meta', lambda d: d.__setitem__('tree', d['tree'].replace(
        'return writeDone(dir, cur, meta)', 'return writeDone(dir, cur)')), 'AudioTree 缺元数据'),
    ('plannedSegmentsOf 被摘', lambda d: d.__setitem__('ops', d['ops'].replace(
        'fun plannedSegmentsOf(work: File, chapter: Int): Int', 'fun gone(')), 'AudioOps 缺拼章诊断'),
    ('自动拼章不写元数据', lambda d: d.__setitem__('ops', d['ops'].replace(
        'val marked = work?.let {\n            AudioTree.markDone(it, chapter, enc.file, parts.size, planned)\n        } ?: false',
        'val marked = work?.let { AudioTree.markDone(it, chapter, enc.file) } ?: false')), '没都写元数据'),
    ('手动拼章不写元数据', lambda d: d.__setitem__('ops', d['ops'].replace(
        'val marked = manualWork\n            ?.let { AudioTree.markDone(it, chapter, enc.file, parts.size, planned) } ?: false',
        'val marked = manualWork?.let { AudioTree.markDone(it, chapter, enc.file) } ?: false')), '没都写元数据'),
    ('拼章日志丢计划段数', lambda d: d.__setitem__('ops', d['ops'].replace(
        '计划 $planned 块', '')), '没带计划段数对照'),
    ('手动拼章对照日志被摘', lambda d: d.__setitem__('ops', d['ops'].replace(
        '"CHAPTER_MERGE_META"', '')), 'AudioOps 缺拼章诊断'),
    ('covered 按章汇总被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val coveredByChapter = mutableMapOf<Int, Int>()', '')), 'Producer 缺 covered 诊断'),
    ('covered 计数被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'coveredByChapter[cci] = (coveredByChapter[cci] ?: 0) + 1', '')), 'Producer 缺 covered 诊断'),
    ('covered 汇总日志被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"CHAPTER_COVERED_SKIP"', '')), 'Producer 缺 covered 诊断'),
    ('covered 汇总不读元数据', lambda d: d.__setitem__('producer', d['producer'].replace(
        'AudioTree.readDoneMeta(work)', 'emptyMap()')), 'Producer 缺 covered 诊断'),
    ('covered 判定被改', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val skip = (covered || already) && !redoSeg', 'val skip = already && !redoSeg')), '续跑判定链被顺手改了'),
    ('halted 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'fun halted(ignoredDone: Int, total: Int, failed: Int): Progress',
        'fun gone(')), '续跑判定链被顺手改了'),
    ('r112 判据没迁移', lambda d: d.__setitem__('r112', d['r112'].replace(
        '把段进度/阶段文案当成磁盘变化信号', '旧文案')), 'r112 判据没按 R437 迁移'),
    ('r112 少了阶段回潮注入', lambda d: d.__setitem__('r112', d['r112'].replace(
        '读盘 key 又绑阶段文案', '', 1)), 'r112 判据没按 R437 迁移'),
    ('r151 判据没迁移', lambda d: d.__setitem__('r151', d['r151'].replace(
        'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {', '', 1)), 'r151 判据没按 R437 迁移'),
    ('r151 少了每段全扫注入', lambda d: d.__setitem__('r151', d['r151'].replace(
        '整本计划退化成每段全扫', '', 1)), 'r151 判据没按 R437 迁移'),
    ('r257 定位没迁移', lambda d: d.__setitem__('r257', d['r257'].replace(
        'LaunchedEffect(book.id, st.running, refresh, planTick, task?.bookId) {',
        'LaunchedEffect(book.id, st.running, localTick, task?.bookId,')), 'r257 段列表定位没按 R437 迁移'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r437_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r437_verify.py --selftest', 'python3 scripts/r437_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r437_verify.py"', '', 1)), '现行清单'),
    ('r100 没迁移签名', lambda d: d.__setitem__('r100', d['r100'].replace(
        'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)',
        'AudioTree.markDone(it, chapter, enc.file)', 1)), 'r100 没按 R437 新签名迁移'),
    ('r346 没迁移签名', lambda d: d.__setitem__('r346', d['r346'].replace(
        'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)',
        'AudioTree.markDone(it, chapter, enc.file)', 1)), 'r346 没按 R437 新签名迁移'),
    ('r361 没迁移签名', lambda d: d.__setitem__('r361', d['r361'].replace(
        'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)',
        'AudioTree.markDone(it, chapter, enc.file)', 1)), 'r361 没按 R437 新签名迁移'),
    ('r231 注入锚没迁移', lambda d: d.__setitem__('r231', d['r231'].replace(
        'AudioTree.markDone(it, chapter, enc.file, parts.size, planned)',
        'AudioTree.markDone(it, chapter, enc.file)', 1)), 'r231 没按 R437 新签名迁移'),
    ('r100 注入退回只删一处', lambda d: d.__setitem__('r100', d['r100'].replace(
        "replace(snip, '')", "replace(snip, '', 1)")), 'r100_chain 注入没改成全量替换'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R437', 'R000')), 'STATUS'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R437', 'R000')), '地图'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R437', 'R000')), '认知索引'),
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
    print('R437 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R437 FAIL %d 项' % len(e))
        return 1
    print('R437 PASS · 目录页 IO 降频（语义零改） / 跳章诊断真值打底 / 三份老判据等值迁移')
    return 0


if __name__ == '__main__':
    sys.exit(main())
