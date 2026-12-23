#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R453 · 1.1.88 真机日志「点继续，做好的一堆音频小块全没了」修复守门。

用户 2026-12-20 09:42 诊断日志（Xiaomi 24117RK2CC / Android 17 / 1.1.88）：
  · 00:46:48 MIXER_COMMIT（用户保存调音台）；00:48:22 点继续，
    mode=2f6955b2 抖出，voice/preset 不变，开新套 e67b4759f1fd，
    「旧套留档 23 段 · 散段认领 23 份」，RESUME_TARGET seed=93 差=0。
  · 之后一路做到 214/1960（06:05 用户停止；06:07 应用更新装 1.1.88，
    06:07~06:11 自动补拼 151 章 47 块成章音频并清中间小块，属 R361 口径）。
  · 09:40:34 用户只点「继续」：mode 抖回 e192aab0、voice/preset 仍不变，
    prev=e67b4759 → 算出套 74a6d2c18690，判「切回用过的设置」：
    先删根目录 47 个散段、再搬回 _voice_74a6d2c18690 里 23 份；
    RESUME_TARGET seed=214 扫盘=93 差=121 · 首段=94，
    09:40:41 从 94/1960 重新合成。121 段成果当场蒸发。

**根因（代码可证）**：
  VoiceCache.keyOf(voiceStamp, modeStamp, presetStamp)，modeStamp 含
  speakerName/cvStyle/VoiceRef 指纹，写回路径会在用户没动调音台时抖；
  Producer.run() 每次无条件 switchTo(work, cacheKey)，换套判定只认 key、
  不认「用户有没有主动改音色」。switchTo 的「切回用过的设置」分支
  无条件 `src.forEach { f.delete() }` 先把根目录成果删光再搬回旧套，
  是 R220「复制归档 + 认领为新套起点」改造时没一起改掉的旧语义。

**修法**：
  A Prefs 增 voiceCommitSeq / bumpVoiceCommitSeq；MixerDraft.commit 递增。
    Producer 开局把当前代数写进 work/voice_commit_seq.txt。
  B Producer 在 switchTo 前判：key 文件已存在且与算出值不同、调音台保存
    代数没变（老包无此文件同样放行）、voice_stamp/produce_stamp 与当前
    一致 → 判 stamp 抖动，只把套标签更新、记 VOICE_CACHE_HOLD，
    根目录成果不搬不删。用户真保存过调音台（代数 +1）照 R220 正常换套。
  C VoiceCache 切回分支：只在归档副本已落盘且大小一致后才从根目录移除，
    副本没齐保留并记 VOICE_CACHE_KEEP(WARN)，绝不静默抹掉成果。

**能力边界**：本脚本是纯内存复刻「保存代数 / 套 key / 根目录段数」三态，
不是 Kotlin 运行时；真机不再丢要等装上 1.1.89 再点一次继续，看
VOICE_CACHE_HOLD 且 RESUME_TARGET 差=0、首段接在 214 之后。静态绿 != 编译过。

用法：python3 scripts/r453_verify.py [--selftest]
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'cache': APP / 'core/VoiceCache.kt',
    'prefs': APP / 'core/Prefs.kt',
    'mixer': APP / 'core/MixerDraft.kt',
    'service': APP / 'ProduceService.kt',
    'version': ROOT / 'version.txt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'aoci': ROOT / 'aoci.code.txt',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'readme': ROOT / 'README.md',
    'changelog': ROOT / 'CHANGELOG.md',
    'map': ROOT / '工程文件地图.md',
    'guide': ROOT / 'docs/使用指南.md',
    'fixlist': ROOT / 'docs/修复清单_按优先级.md',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# 12-20 真机日志节点（相对秒）
EVIDENCE = [
    ('MIXER_COMMIT', 0), ('HUB_RESUME_1', 93), ('NEW_SUITE', 94),
    ('PRODUCE_STOP_214', 19187), ('APP_UPDATE', 19250),
    ('AUTO_MERGE_151', 19435), ('HUB_RESUME_2', 31846),
    ('HOLD_SUITE', 31847), ('RESUME_94', 31853), ('DIAG_EXPORT', 31936),
]
LOST_HINT = 'seed=214 扫盘=93 差=121 · 首段=94'


def simulate(commit_before_continue=False, hold=True, archive_guard=True):
    """复刻两次点继续；返回 (09:40 后根目录段数, 首段, 是否丢段)。

    00:48 用户保存过调音台 → 正常换套 e67b4759，认领 23 段；
    一路做到 214，其中 47 段被 ch=151 拼章清掉、50 段被 ch=152 拼章清掉，
    根目录剩 47 个散段（日志「旧套留档 47 段」）。
    09:40 点继续：mode 抖回 → 算出旧套 74a6d2c1，目标套有 23 份。
    """
    seq = 1                       # 00:46 MIXER_COMMIT
    seq_file = 0                  # 老包没写过 voice_commit_seq.txt
    cur_key = '74a6d2c18690'
    root = 23                     # 00:48 前根目录散段
    # 00:48 点继续（用户保存过调音台，代数变了 → 正常换套）
    seq_file = seq
    cur_key = 'e67b4759f1fd'
    root = 23                     # 认领为新套起点
    # 一路做到 214；清掉 47+50 中间小块后根目录 47 段
    done = 214
    root = 47
    # 09:40 点继续
    seq_now = seq + (1 if commit_before_continue else 0)
    computed = '74a6d2c18690'     # mode 抖回常态
    stamp_drift = (seq_file is None or seq_file == seq_now)
    hold_now = hold and stamp_drift and computed != cur_key
    if hold_now:
        cur_key = computed        # 只更新套标签，根目录不搬不删
    else:
        # 切回用过的设置：先删根目录成果，再搬回目标套 23 份
        if archive_guard:
            # 归档副本齐 → 仍按切套语义移除（成果进归档目录，不静默消失）
            pass
        root = 23
    first = (done + 1) if hold_now else 94
    lost = not hold_now
    return root, first, lost


def logic_cases(s):
    bad = []
    r, f, lost = simulate()
    if r != 47 or f != 215 or lost:
        bad.append('修复后复刻错了：该 Hold、47 段不动、从 215 接着做')
    r2, f2, l2 = simulate(hold=False)
    if r2 != 23 or f2 != 94 or not l2:
        bad.append('根因复刻错了：不 Hold 就该删到 23 份、退回 94')
    r3, f3, l3 = simulate(commit_before_continue=True)
    if r3 != 23 or f3 != 94 or not l3:
        bad.append('用户真保存过调音台时该正常换套，不能 Hold')
    if 'seed=214 扫盘=93 差=121 · 首段=94' not in s['self']:
        bad.append('日志证据被删')
    t = {n: v for n, v in EVIDENCE}
    if not (t['MIXER_COMMIT'] < t['NEW_SUITE'] < t['HUB_RESUME_2'] < t['RESUME_94']):
        bad.append('证据时序被改')
    return bad


def probe_self(text):
    """执行注入后的脚本文本，用它的 simulate 复核三态。"""
    ns = {'__name__': 'r453_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r453_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    sim, ev, hint = ns.get('simulate'), ns.get('EVIDENCE'), ns.get('LOST_HINT')
    if sim is None or ev is None or hint is None:
        return ['复刻行为探针: 复刻函数/证据被摘']
    bad = [] if hint else ['日志证据被删']
    if sim() != (47, 215, False):
        bad.append('复刻行为探针: 修复后三态错了')
    if sim(hold=False) != (23, 94, True):
        bad.append('复刻行为探针: 不 Hold 就该丢段')
    if sim(commit_before_continue=True) != (23, 94, True):
        bad.append('复刻行为探针: 用户真换音色该正常切套')
    tt = {k: v for k, v in ev}
    if not (tt.get('MIXER_COMMIT', 0) < tt.get('HUB_RESUME_2', 0) < tt.get('RESUME_94', 0)):
        bad.append('复刻行为探针: 证据时序不再成立')
    return bad


def check(s):
    e = []
    pr, vc, pf, mx, sv = s['producer'], s['cache'], s['prefs'], s['mixer'], s['service']

    # ① 保存代数
    for tok in ('fun voiceCommitSeq(c: Context): Long = sp(c).getLong("voice_commit_seq", 0L)',
                'fun bumpVoiceCommitSeq(c: Context): Long',
                'sp(c).edit().putLong("voice_commit_seq", n).apply()'):
        if tok not in pf:
            e.append('Prefs 保存代数被削: ' + tok[:60])
    if 'Prefs.bumpVoiceCommitSeq(c)' not in mx:
        e.append('MixerDraft.commit 没递增代数')

    # ② Producer 护栏
    for tok in ('val prevFullKey = try {', 'val seqFile = File(work, "voice_commit_seq.txt")',
                'val seqNow = Prefs.voiceCommitSeq(c)', 'val seqLast = try {',
                'val oldVoiceStamp = try {', 'val oldPresetStamp = try {',
                'val holdVoiceCache = prevFullKey.isNotEmpty() && prevFullKey != cacheKey &&',
                '(seqLast == null || seqLast == seqNow)',
                'oldVoiceStamp == voiceStamp && oldPresetStamp == presetStamp',
                'if (holdVoiceCache) {', '"VOICE_CACHE_HOLD"',
                '"RESUME_REGRESSION"', 'val regression = seedForDiag - restoredDone',
                '比上次少 $regression 段，这段会按序重算',
                '判为 stamp 抖动，沿用当前套成果不搬不删',
                'File(work, "voice_cache_key.txt").writeText(cacheKey)',
                'seqFile.writeText(seqNow.toString())'):
        if tok not in pr:
            e.append('Producer 护栏被削: ' + tok[:62])
    hold_at = pr.find('val holdVoiceCache =')
    sw_at = pr.find('val sw = VoiceCache.switchTo(work, cacheKey)')
    if hold_at < 0 or sw_at < 0 or hold_at > sw_at:
        e.append('护栏没排在 switchTo 之前（修法失效）')

    # ③ VoiceCache 切回分支
    for tok in ('val curBucket = File(work, PREFIX + cur.ifBlank { "empty" })',
                'if (copy.isFile && copy.length() == f.length())',
                '"VOICE_CACHE_KEEP"', '归档副本没齐，保留 ${f.name} 不删',
                '侧车归档没齐，保留 ${f.name} 不删', 'level = EventLog.Level.WARN'):
        if tok not in vc:
            e.append('VoiceCache 归档确认被削: ' + tok[:62])
    if 'src.forEach { f -> try { f.delete() } catch (_: Throwable) { } }' in vc:
        e.append('切回分支还在无条件删根目录成果')

    # ④ 老口径一个都不许动
    for tok in ('val cacheKey = VoiceCache.keyOf(voiceStamp, modeStamp, presetStamp)',
                'val sw = VoiceCache.switchTo(work, cacheKey)',
                '"VOICE_CACHE_DIFF"', '"VOICE_CACHE_SWITCH"',
                '"SEG_REDO_REVIVED"', '"SEG_REDO_STUCK"',
                'var seenMarkSeq = SegPlan.markSeq',
                'fun chapterRedoLeft(ci: Int): Boolean =',
                'chapterAtBoundary[i]?.let { tryMergeChapter(it, i) }'):
        if tok not in pr:
            e.append('Producer 老口径被削: ' + tok[:62])
    for tok in ('src.forEach { f -> if (copyWav(f, File(bucket, f.name))) archived++ }',
                'private fun copyWav(from: File, to: File)',
                'fun switchTo(work: File, key: String): Switch',
                'VOICE_CACHE_PURGE', 'private const val MAX_KEEP = 24'):
        if tok not in vc:
            e.append('VoiceCache 老口径被削: ' + tok[:62])
    if '不是 Kotlin 运行时' not in s['self']:
        e.append('能力边界被摘')
    if 'val wasForeground = foreground' not in sv:
        e.append('R451 前台服务顺序老口径被削')

    e.extend('逻辑用例: ' + x for x in logic_cases(s))
    e.extend(probe_self(s['self']))

    # ⑤ CI / 现行清单 / AOCI / 文档 / 版本
    if not re.search(r'run: python3 scripts/r453_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r453')
    if 'python3 scripts/r453_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r453')
    if '"r453_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r453')
    if 'r453_verify.py[' not in s['aoci'] or 'R453' not in s['aoci']:
        e.append('AOCI 漏登记 R453')
    try:
        v = tuple(int(x) for x in s['version'].strip().split('.'))
    except ValueError:
        v = (0, 0, 0)
    if v < (1, 1, 89):
        e.append('版本真值低于本轮 1.1.89')
    for k in ('status', 'roadmap', 'readme', 'changelog', 'map', 'guide', 'fixlist'):
        if 'R453' not in s[k]:
            e.append(k + ' 没登记 R453')
    for k in ('status', 'roadmap'):
        if '用户真机基线 `1.1.93`' not in s[k]:
            e.append(k + ' 真机基线被借本轮改掉（09:42 日志已是 1.1.88，但基线口径仍未拍板）')
    return e


BAD = [
    ('voiceCommitSeq 被摘', lambda d: d.__setitem__('prefs', d['prefs'].replace(
        'fun voiceCommitSeq(c: Context): Long = sp(c).getLong("voice_commit_seq", 0L)',
        'fun goneSeq(c: Context): Long = 0L', 1)), 'Prefs 保存代数被削'),
    ('bump 被摘', lambda d: d.__setitem__('prefs', d['prefs'].replace(
        'fun bumpVoiceCommitSeq(c: Context): Long', 'fun goneBump(c: Context): Long', 1)),
     'Prefs 保存代数被削'),
    ('commit 没递增', lambda d: d.__setitem__('mixer', d['mixer'].replace(
        'Prefs.bumpVoiceCommitSeq(c)', '', 1)), 'MixerDraft.commit 没递增代数'),
    ('prevFullKey 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val prevFullKey = try {', 'val goneFull = try {', 1)), 'Producer 护栏被削'),
    ('seqFile 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val seqFile = File(work, "voice_commit_seq.txt")', 'val seqFile = File(work, "gone.txt")', 1)),
     'Producer 护栏被削'),
    ('代数比对被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '(seqLast == null || seqLast == seqNow)', 'true', 1)), 'Producer 护栏被削'),
    ('stamp 比对被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'oldVoiceStamp == voiceStamp && oldPresetStamp == presetStamp', 'true', 1)),
     'Producer 护栏被削'),
    ('hold 恒假', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (holdVoiceCache) {', 'if (false) {', 1)), 'Producer 护栏被削'),
    ('HOLD 日志被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"VOICE_CACHE_HOLD"', '"VOICE_CACHE_SWITCH"', 1)), 'Producer 护栏被削'),
    ('套标签更新被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'File(work, "voice_cache_key.txt").writeText(cacheKey)', '', 1)), 'Producer 护栏被削'),
    ('seq 落盘被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'seqFile.writeText(seqNow.toString())', '', 1)), 'Producer 护栏被削'),
    ('护栏挪到 switchTo 之后', lambda d: d.__setitem__('producer', d['producer'].replace(
        '        val holdVoiceCache = prevFullKey.isNotEmpty()',
        '        val sw = VoiceCache.switchTo(work, cacheKey)\n        val holdVoiceCache = prevFullKey.isNotEmpty()', 1)),
     '护栏没排在 switchTo 之前'),
    ('curBucket 被摘', lambda d: d.__setitem__('cache', d['cache'].replace(
        'val curBucket = File(work, PREFIX + cur.ifBlank { "empty" })',
        'val curBucket = File(work, "gone")', 1)), 'VoiceCache 归档确认被削'),
    ('副本大小比对被摘', lambda d: d.__setitem__('cache', d['cache'].replace(
        'if (copy.isFile && copy.length() == f.length())', 'if (true)')),
     'VoiceCache 归档确认被削'),
    ('KEEP 日志被摘', lambda d: d.__setitem__('cache', d['cache'].replace(
        '"VOICE_CACHE_KEEP"', '"VOICE_CACHE_PURGE"')), 'VoiceCache 归档确认被削'),
    ('无条件删回潮', lambda d: d.__setitem__('cache', d['cache'].replace(
        '                if (copy.isFile && copy.length() == f.length()) {\n                    try { f.delete() } catch (_: Throwable) { }',
        '                if (true) {\n                    src.forEach { f -> try { f.delete() } catch (_: Throwable) { } }', 1)),
     '切回分支还在无条件删'),
    ('R220 复制归档被摘', lambda d: d.__setitem__('cache', d['cache'].replace(
        'src.forEach { f -> if (copyWav(f, File(bucket, f.name))) archived++ }', '', 1)),
     'VoiceCache 老口径被削'),
    ('switchTo 签名被改', lambda d: d.__setitem__('cache', d['cache'].replace(
        'fun switchTo(work: File, key: String): Switch', 'fun goneSwitch(', 1)),
     'VoiceCache 老口径被削'),
    ('DIFF 埋点被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"VOICE_CACHE_DIFF"', '"VOICE_CACHE_SWITCH"', 1)), 'Producer 老口径被削'),
    ('REGRESSION 诊断被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"RESUME_REGRESSION"', '"RESUME_TARGET"', 1)), 'Producer 护栏被削'),
    ('倒退文案被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '比上次少 $regression 段，这段会按序重算', '', 1)), 'Producer 护栏被削'),
    ('R452 revive 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_REVIVED"', '"SEG_REDO_DONE"', 1)), 'Producer 老口径被削'),
    ('R451 顺序被摘', lambda d: d.__setitem__('service', d['service'].replace(
        'val wasForeground = foreground', '', 1)), 'R451 前台服务顺序老口径被削'),
    ('复刻 hold 恒真', lambda d: d.__setitem__('self', d['self'].replace(
        'hold_now = hold and stamp_drift and computed != cur_key', 'hold_now = True')),
     '复刻行为探针'),
    ('复刻无 Hold 也丢段', lambda d: d.__setitem__('self', d['self'].replace(
        '        root = 23\n    first =', '        pass\n    first =', 1)), '复刻行为探针'),
    ('证据时序被改', lambda d: d.__setitem__('self', d['self'].replace(
        "('RESUME_94', 31853)", "('RESUME_94', 100)")), '复刻行为探针'),
    ('日志证据被删', lambda d: d.__setitem__('self', d['self'].replace(
        "LOST_HINT = 'seed=214 扫盘=93 差=121 · 首段=94'", "LOST_HINT = ''")),
     '日志证据被删'),  # 由 probe 检查变量值
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin 运行时', '已证明真机不再丢')), '能力边界被摘'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r453_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r453_verify.py --selftest', 'python3 scripts/r453_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r453_verify.py"', '', 1)), '现行清单漏登记'),
    ('AOCI 漏登记', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r453_verify.py[', 'gone453.py[', 1)), 'AOCI 漏登记'),
    ('版本号被改回', lambda d: d.__setitem__('version', '1.1.88\n'), '版本真值'),
    ('基线被偷改', lambda d: d.__setitem__('status', d['status'].replace(
        '用户真机基线 `1.1.93`', '用户真机基线 `1.1.88`', 1)), '真机基线被借本轮改掉'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R453', 'R000')), 'status'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R453', 'R000')), 'roadmap'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R453', 'R000')), 'readme'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R453', 'R000')), 'changelog'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R453', 'R000')), 'map'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R453', 'R000')), 'guide'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R453', 'R000')), 'fixlist'),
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
    print('R453 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R453 FAIL %d 项' % len(e))
        return 1
    print('R453 PASS · 调音台保存代数区分真换音色与 stamp 抖动 / 抖回旧套只更新套标签不动成果 / '
          '切回分支归档确认后才移除 / 老口径零放宽 / 三态复刻与反向注入全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
