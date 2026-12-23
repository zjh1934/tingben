#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R449 · 1.1.84 真机日志两个实证问题的落地守门。

用户 2026-12-12 贴回 `tingben_diag_20261212_041547.md`（Xiaomi 24117RK2CC /
Android 17 API 37 / 1.1.84，04:15:50 导出，3245 行），要求「听本要更新一个版本」。

**P0 · 续跑「说 291 做 282」「说 295 做 277」**
  · 03:30:22 `RESUME_TARGET seed=290 扫盘=290 差=0 · 首段=291 章=5`
    → 03:30:53 第一条 `FGS_WAKELOCK unit=合成段 282/26678` / `TTS_INPUT 段 282`
  · 04:14:09 `RESUME_TARGET seed=294 扫盘=294 差=0 · 首段=295 章=6`
    → 04:14:42 第一条 `FGS_WAKELOCK unit=合成段 277/26678`
  · 02:59:40 `RESUME_TARGET 首段=282 章=5` → 03:00:01 第一条也是 282（**一致**）
  【代码可证】开局 `firstPendingSeg` 记在 `!dropped && !hasWav &&
  (redo || !covered)` 分支里；redo.json 里未消费的「段级重做」段有 wav，
  `!hasWav` 把它们排除在首段之外。主循环却用
  `redoSeg = !sealedCi && "seg:$i" in SegPlan.pending(work)` 让
  `skip = (covered || already) && !redoSeg` 为 false，于是从更靠前的标记段
  重新合成。02:59 那次 redo.json 恰好是空的，所以口径看着是对的。
  03:30:17 `SEG_REDO_FAIL seg=283 code=-5` 正是用户点停止时留下的标记，
  下一轮续跑主循环就回头认领它。
  修法：`pending` / `restoredDone` / `firstPendingSeg` / 逐章完成数**一字不动**
  （进度仍是真值 290 / 294，绝不倒退）；另记 `firstRedoSeg` /
  `redoWorkCount`，算 `firstWorkSeg = min(firstPendingSeg, firstRedoSeg)`，
  在 `RESUME_TARGET` 追加「实起段 / 实起章 / 重做待办 / 最靠前重做段」，
  在续跑通知补一句「另有 N 段标记重做，先补做」；主循环重做段的唤醒锁、
  TTS_INPUT 的 src 字段、emit 文案统一写「重做段」，并登记 handledRedo
  防止本段收尾插队又做第二次。

**P1 · 系统清理杀进程被写成「用户主动退出」**
  日志「进程退出原因」8 条里 5 条是系统清理：
    `[FORCE STOP] stop com.tingben.app due to LockScreenClean` ×2、
    `[FORCE STOP] ... due to SwipeUpClean`、`umms_pressure`、`umms_selfcheck`，
  系统给的 reason 却是 REASON_USER_REQUESTED / REASON_OTHER，导出块写成
  「用户主动退出 / 其他」，长任务被杀的归因被掩盖。改成先看 description
  里的清理词，再看 reason；应用更新（killDueToPackageUpdate）仍归「应用更新」。

**顺带**：`code=-5` 是上游 `QT_STATUS_CANCELLED`（qwen.h 枚举），即用户点停止
打断正在推理的重做段，属正常收尾，不再写成 `SEG_REDO_FAIL`。

**真机回执（好消息，不冒充这轮修的）**：模型缺件 `[]`、四种权重齐；
`SPLIT_STATS 原文 2243544 字 拼回 2243544 字 · 逐字无损`；
`RESUME_TARGET 差=0` 粗精口径一致；`CHAPTER_MAKING_TRACE ch5:l98%→l100%
→ch6:l9%` 没有虚高跳章 —— R445 的逐章去重在真机上通关；无 Java 崩溃。

**能力边界**：本脚本纯内存复刻「开局扫盘的首段/实起段/进度」「退出原因分类」
「重做失败事件分流」，**不是 Kotlin / Android 运行时**，不能证明真机不再
回退或系统清理不再发生；这两条要等下一份真机日志与 rc 真编译。沙盒无
Android SDK，静态绿 != 编译过。

**没动的观察项（证据不足，不拿猜的换猜的）**：
  · `HUB_RESUME_BLOCKED reason=收尾中` 两次都是停止后 0.2~1.2 秒点继续，
    被 800ms 防抖 + isBusyForBook 挡下，4~8 秒后 HUB_RESUME 成功 —— 设计内；
  · `LOG_RETENTION` 5 分钟内清 3 次：清的是事件文件，内存环形缓冲另算，标待确认；
  · 单段约 2~3 分钟、25 次 SEG_REDO 与主线交替把吞吐压住，是本机算力与
    R297 插队设计，本轮不改调度；
  · 13 次 MIXER_COMMIT 是用户在 02:52~03:29 主动调音色，非缺陷。

用法：python3 scripts/r449_verify.py [--selftest]
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'eventlog': APP / 'diag/EventLog.kt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'readme': ROOT / 'README.md',
    'changelog': ROOT / 'CHANGELOG.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
    'guide': ROOT / 'docs/使用指南.md',
    'fixlist': ROOT / 'docs/修复清单_按优先级.md',
    'version': ROOT / 'version.txt',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# ── 日志实证样本（正文/书名/音色描述原文一律不落盘，这里只有段号与短词）──
EVIDENCE = {
    'version': '1.1.84',
    # R459 等值迁移：真机基线按 12-23 第五份日志更新，证据串跟着换，
    # 「STATUS/ROADMAP 必须写明基线证据」这条判据本身一字未放宽。
    'exported': '2026-12-23 07:55:07',
    'device': 'Xiaomi 24117RK2CC / Android 17 API 37 / arm64-v8a',
    'resume_0330': 'seed=290 扫盘=290 差=0 · 首段=291 章=5',
    'first_tts_0330': 282,
    'resume_0414': 'seed=294 扫盘=294 差=0 · 首段=295 章=6',
    'first_tts_0414': 277,
    'resume_0259': 'seed=281 扫盘=281 差=0 · 首段=282 章=5',
    'first_tts_0259': 282,
    'redo_fail': 'SEG_REDO_FAIL | seg=283 code=-5 留待下次续跑',
    'clean_descs': (
        '[FORCE STOP] stop com.tingben.app due to LockScreenClean',
        '[FORCE STOP] stop com.tingben.app due to SwipeUpClean',
        'umms_pressure',
        'umms_selfcheck',
    ),
    'update_desc': 'stop com.tingben.app due to killDueToPackageUpdate',
    'model_missing': '[]',
    'split_lossless': '原文 2243544 字 拼回 2243544 字 · 逐字无损',
}

CLEAN_WORDS = ('lockscreenClean', 'swipeupclean', 'umms_', 'pressure',
               'selfcheck', 'lowmemorykiller')


# ── 纯内存复刻：开局扫盘 ────────────────────────────────────────────
def scan(flags):
    """复刻 Producer 开局 992~1018 行：flags 每段一个 dict。

    has_wav / covered / dropped / redo / sealed 与 Kotlin 同名同义。
    返回旧口径（first_pending / restored_done）与新口径（first_work / redo_work）。
    """
    first_pending, pending = -1, 0
    first_redo, redo_work = -1, 0
    for i, f in enumerate(flags):
        redo = f.get('redo', False)
        dropped = f.get('dropped', False)
        sealed = f.get('sealed', False)
        if redo and not dropped and not sealed:
            redo_work += 1
            if first_redo < 0:
                first_redo = i
        if not dropped and not f.get('has_wav', False) and (redo or not f.get('covered', False)):
            if first_pending < 0:
                first_pending = i
            pending += 1
    cand = [x for x in (first_pending, first_redo) if x >= 0]
    return {
        'total': len(flags),
        'pending': pending,
        'restored_done': len(flags) - pending,
        'first_pending': first_pending,
        'first_redo': first_redo,
        'first_work': min(cand) if cand else -1,
        'redo_work': redo_work,
    }


def flags_at(done_wav_end, redo_index):
    """前 209 段章音频覆盖（无散 wav），209..done_wav_end-1 是散段，其余待合成。"""
    out = []
    for i in range(300):
        covered = i < 209
        has_wav = 209 <= i < done_wav_end
        out.append({'has_wav': has_wav, 'covered': covered,
                    'dropped': False, 'redo': (i == redo_index),
                    'sealed': covered})
    return out


# ── 纯内存复刻：退出原因分类 ────────────────────────────────────────
def exit_reason(reason, desc=''):
    d = (desc or '').lower()
    if any(w.lower() in d for w in CLEAN_WORDS):
        return '系统清理/回收'
    return {
        'USER_REQUESTED': '用户主动退出',
        'USER_STOPPED': '用户强制停止',
        'LOW_MEMORY': '系统低内存回收',
        'ANR': 'ANR',
        'CRASH': 'Java 崩溃',
        'PACKAGE_UPDATED': '应用更新',
        'OTHER': '其他',
    }.get(reason, '未知(%s)' % reason)


def exit_reason_old(reason):
    """旧实现：只看 reason，完全忽略 description。"""
    return exit_reason(reason, '')


def redo_event(code):
    """code=-5 = QT_STATUS_CANCELLED，被停止打断不算失败。"""
    return 'SEG_REDO_CANCELLED' if code == -5 else 'SEG_REDO_FAIL'


def logic_cases(s):
    bad = []

    # ① 三次续跑逐字对拍：日志写的「首段」= 旧口径；第一条 TTS = 实起段
    cases = (
        ('03:30', flags_at(290, 281), 290, 291, EVIDENCE['first_tts_0330'], 1),
        ('04:14', flags_at(294, 276), 294, 295, EVIDENCE['first_tts_0414'], 1),
        ('02:59', flags_at(281, -1), 281, 282, EVIDENCE['first_tts_0259'], 0),
    )
    for name, flags, done, old_first, real_first, redo_n in cases:
        r = scan(flags)
        if r['restored_done'] != done:
            bad.append('%s 扫盘进度复刻错：%d != %d' % (name, r['restored_done'], done))
        if r['first_pending'] + 1 != old_first:
            bad.append('%s 旧口径首段复刻错：%d != %d' % (name, r['first_pending'] + 1, old_first))
        if r['first_work'] + 1 != real_first:
            bad.append('%s 实起段没对上日志第一条 TTS：%d != %d' % (name, r['first_work'] + 1, real_first))
        if r['redo_work'] != redo_n:
            bad.append('%s 重做待办数复刻错' % name)
        # 有 redo 时旧口径必然说谎；无 redo 时两者必须一致（02:59 实证）
        if redo_n > 0 and r['first_pending'] + 1 == r['first_work'] + 1:
            bad.append('%s 有重做待办却没回退，复刻口径不对' % name)
        if redo_n == 0 and r['first_pending'] + 1 != r['first_work'] + 1:
            bad.append('%s 无重做待办时两口径该一致' % name)

    # ② 进度真值不因新诊断倒退：加不加 redo 标记，restored_done 必须一样
    a = scan(flags_at(290, 281))
    b = scan([dict(f, redo=False) for f in flags_at(290, 281)])
    if a['restored_done'] != b['restored_done']:
        bad.append('新增诊断把进度真值改了（pending/restoredDone 必须零改动）')
    if a['first_work'] >= b['first_work']:
        bad.append('有重做待办时实起段没有更靠前')

    # ③ 已固化章的孤儿 redo 标记不算待办（R346 口径）
    sealed_flags = flags_at(290, 100)   # 第 100 段在前 209 段已固化章内
    if scan(sealed_flags)['redo_work'] != 0:
        bad.append('已固化章的孤儿重做标记被算进待办')
    # 手工删除的 redo 标记也不算
    drop_flags = flags_at(290, 281)
    drop_flags[281]['dropped'] = True
    if scan(drop_flags)['redo_work'] != 0:
        bad.append('手工删掉的段仍被算进重做待办')

    # ④ 退出原因：旧实现把系统清理写成用户主动退出/其他，新实现归位
    for desc in EVIDENCE['clean_descs']:
        old = exit_reason_old('USER_REQUESTED' if 'FORCE STOP' in desc else 'OTHER')
        new = exit_reason('USER_REQUESTED' if 'FORCE STOP' in desc else 'OTHER', desc)
        if old == '系统清理/回收':
            bad.append('旧实现复刻错了：本来就不该识别 description')
        if new != '系统清理/回收':
            bad.append('新实现没识别出系统清理：' + desc[:40])
    if exit_reason('PACKAGE_UPDATED', EVIDENCE['update_desc']) != '应用更新':
        bad.append('应用更新被误判成系统清理')
    for reason, expect in (('USER_REQUESTED', '用户主动退出'),
                           ('USER_STOPPED', '用户强制停止'),
                           ('LOW_MEMORY', '系统低内存回收'),
                           ('CRASH', 'Java 崩溃'), ('OTHER', '其他')):
        if exit_reason(reason, 'user request') != expect:
            bad.append('正常 reason 分类被改：' + reason)
        if exit_reason_old(reason) != expect:
            bad.append('旧分类兜底被改：' + reason)

    # ⑤ 重做失败事件分流：-5 是取消，其余仍是失败
    if redo_event(-5) != 'SEG_REDO_CANCELLED':
        bad.append('QT_STATUS_CANCELLED(-5) 没单独分流')
    for c in (-1, -2, -3, -4, -99, 0):
        if redo_event(c) != 'SEG_REDO_FAIL':
            bad.append('非取消错误码被误判成取消：%d' % c)
    return bad


def check(s):
    e = []
    p, ev = s['producer'], s['eventlog']

    # ① P0 正空间：开局记账 / 对账 / 通知 / 主循环
    for tok in ('var firstRedoSeg = -1', 'var redoWorkCount = 0',
                'if (redo && !dropped && ci !in sealedChapters) {',
                'redoWorkCount++', 'if (firstRedoSeg < 0) firstRedoSeg = i',
                'val firstWorkSeg = listOf(firstPendingSeg, firstRedoSeg)',
                'val firstWorkChapter = if (firstWorkSeg >= 0)',
                'val redoDiag = if (redoWorkCount > 0)',
                '实起段=', '实起章=', '重做待办=$redoWorkCount',
                '最靠前重做段=${firstRedoSeg + 1}',
                'val redoNote = if (redoWorkCount > 0)',
                '先补做（最靠前第 ${firstRedoSeg + 1} 段）',
                'val head = "已续上 $restoredDone/${annotated.size} 段$target"',
                'head + redoNote',
                'if (redoSeg) handledRedo.add(i)',
                'if (redoSeg) "重做段 ${i + 1}/${toSpeak.size}"',
                'else "合成段 ${i + 1}/${toSpeak.size}"',
                '"src" to if (redoSeg) "redo" else "new"',
                # R459 等值迁移：这帧是「做完之后」发的，旧文案写「正在重做段」
                # 时态反了，改成「已重做段 N · 继续往前做」；判据仍盯同一处区分口径。
                '(if (redoSeg) "已重做段 ${i + 1} · 继续往前做"'):
        if tok not in p:
            e.append('续跑起点/重做口径被削: ' + tok[:58])
    for tok in ('val cancelled = code == -5', '"SEG_REDO_CANCELLED"',
                '"SEG_REDO_FAIL"', '被停止打断，标记留着下次继续',
                '留待下次续跑'):
        if tok not in p:
            e.append('重做取消分流被削: ' + tok[:58])
    # 判定链与 R441 的锚一字不动（老守门靠它们）
    for tok in ('val targetSeg = firstPendingSeg + 1',
                'val targetChapter = firstPendingChapter + 1',
                'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
                'if (!dropped && !hasWav && (redo || !covered)) {',
                'val skip = (covered || already) && !redoSeg',
                '首段=$targetSeg 章=$targetChapter',
                '"，从第 $targetSeg 段（第 $targetChapter 章）接着做"',
                '"speakerParam" to EventLog.safe(v.speaker)'):
        if tok not in p:
            e.append('R441/R440 判定链被改: ' + tok[:58])
    # 实起段必须取 min，不能把进度真值改成 workSeg
    if 'listOf(firstPendingSeg, firstRedoSeg)\n            .filter { it >= 0 }.minOrNull()' not in p:
        e.append('实起段不是两口径取最小（会把进度真值改掉）')
    if re.search(r'val restoredDone\s*=\s*firstWorkSeg', p):
        e.append('进度真值被换成实起段（进度会倒退）')

    # ② P1 正空间：退出原因按 description 归类
    for tok in ('private fun exitReasonName(r: Int, desc: String? = null): String {',
                '"系统清理/回收"', 'LockScreenClean', 'SwipeUpClean',
                '"umms_"', '"pressure"', '"selfcheck"',
                'cleanWords.any { d.contains(it, ignoreCase = true) }',
                'REASON_PACKAGE_UPDATED -> "应用更新"',
                'REASON_USER_REQUESTED -> "用户主动退出"'):
        if tok not in ev:
            e.append('退出原因分类被削: ' + tok[:58])
    if ev.count('exitReasonName(r.reason, r.description)') != 2:
        e.append('APP_EXIT 与诊断导出块没有都传 description')
    if 'killDueToPackageUpdate' in ev and 'REASON_PACKAGE_UPDATED -> "应用更新"' not in ev:
        e.append('应用更新兜底被摘')
    # 旧单参签名不能回潮
    if re.search(r'exitReasonName\(r\.\s*reason\)', ev):
        e.append('单参旧调用回潮（系统清理又会写成用户主动退出）')

    # ③ 本脚本自身口径与能力边界
    for tok in ('def scan(flags):', 'def flags_at(done_wav_end, redo_index):',
                'def exit_reason(reason, desc=\'\'):', 'def exit_reason_old(reason):',
                'def redo_event(code):', 'def logic_cases(s):',
                'def probe_self(text):',
                '不是 Kotlin / Android 运行时',
                'QT_STATUS_CANCELLED'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:58])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in logic_cases(s))

    # ④ CI / 现行清单 / 文档 / 版本登记
    if not re.search(r'run: python3 scripts/r449_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r449')
    if 'python3 scripts/r449_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r449')
    if '"r449_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r449')
    # R450 迁移：发新版后写死的 1.1.85 会恒红，语义是「不许低于本轮版本」，
    # 改成下限比较，判据不放宽（降回 1.1.84 或更早照样拦）。
    try:
        _v = tuple(int(x) for x in s['version'].strip().split('.'))
    except ValueError:
        _v = (0, 0, 0)
    if _v < (1, 1, 85):
        e.append('版本真值低于本轮 1.1.85')
    for k in ('status', 'roadmap', 'readme', 'changelog', 'map', 'code', 'guide', 'fixlist'):
        if 'R449' not in s[k]:
            e.append(k + ' 没登记 R449')
    # R459 等值迁移：真机基线按第五份日志从 1.1.84 提到 1.1.93（R421 规矩：按日志自己改）
    for k in ('status', 'roadmap'):
        if '用户真机基线 `1.1.93`' not in s[k] or EVIDENCE['exported'] not in s[k]:
            e.append(k + ' 没按 12-23 日志更新真机基线')
    return e


def probe_self(text):
    ns = {'__name__': 'r449_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r449_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    sc, er, re_ = ns.get('scan'), ns.get('exit_reason'), ns.get('redo_event')
    fa, lc = ns.get('flags_at'), ns.get('logic_cases')
    if any(x is None for x in (sc, er, re_, fa, lc)):
        return ['复刻行为探针: scan/exit_reason/redo_event/flags_at/logic_cases 被摘']
    r = sc(fa(290, 281))
    if r['restored_done'] != 290 or r['first_work'] + 1 != 282 or r['first_pending'] + 1 != 291:
        bad.append('复刻行为探针: 03:30 场景对不上日志')
    if er('USER_REQUESTED', EVIDENCE['clean_descs'][0]) != '系统清理/回收':
        bad.append('复刻行为探针: 系统清理没识别')
    if er('PACKAGE_UPDATED', EVIDENCE['update_desc']) != '应用更新':
        bad.append('复刻行为探针: 应用更新被误判')
    if re_(-5) != 'SEG_REDO_CANCELLED' or re_(-3) != 'SEG_REDO_FAIL':
        bad.append('复刻行为探针: 取消分流反了')
    try:
        if lc({}):
            bad.append('复刻行为探针: 注入后逻辑用例红 ' + lc({})[0][:48])
    except Exception as ex:
        bad.append('复刻行为探针: logic_cases 抛 %s' % type(ex).__name__)
    return bad


BAD = [
    ('开局重做记账被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'var firstRedoSeg = -1', '', 1)), '续跑起点/重做口径被削'),
    ('重做计数被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'redoWorkCount++', '', 1)), '续跑起点/重做口径被削'),
    ('最靠前重做段赋值被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (firstRedoSeg < 0) firstRedoSeg = i', '', 1)), '续跑起点/重做口径被削'),
    ('已固化章孤儿标记没排除', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redo && !dropped && ci !in sealedChapters) {',
        'if (redo && !dropped) {', 1)), '续跑起点/重做口径被削'),
    ('实起段取最小被改成只认新段', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val firstWorkSeg = listOf(firstPendingSeg, firstRedoSeg)',
        'val firstWorkSeg = firstPendingSeg', 1)), '实起段不是两口径取最小'),
    ('RESUME_TARGET 丢实起段', lambda d: d.__setitem__('producer', d['producer'].replace(
        ' · 实起段=', ' · ', 1)), '续跑起点/重做口径被削'),
    ('RESUME_TARGET 丢重做待办', lambda d: d.__setitem__('producer', d['producer'].replace(
        '重做待办=$redoWorkCount', '', 1)), '续跑起点/重做口径被削'),
    ('通知不写重做说明', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val redoNote = if (redoWorkCount > 0)', 'val redoNote = "" // ', 1)),
     '续跑起点/重做口径被削'),
    ('通知丢已完成数（R441 锚）', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val head = "已续上 $restoredDone/${annotated.size} 段$target"', '', 1)),
     '续跑起点/重做口径被削'),
    ('handledRedo 去重被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoSeg) handledRedo.add(i)', '', 1)), '续跑起点/重做口径被削'),
    ('主循环重做段冒充合成段', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (redoSeg) "重做段 ${i + 1}/${toSpeak.size}"',
        '"合成段 ${i + 1}/${toSpeak.size}"', 1)), '续跑起点/重做口径被削'),
    ('TTS_INPUT 丢 src 字段', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"src" to if (redoSeg) "redo" else "new"', '', 1)), '续跑起点/重做口径被削'),
    ('emit 文案不区分重做', lambda d: d.__setitem__('producer', d['producer'].replace(
        '(if (redoSeg) "已重做段 ${i + 1} · 继续往前做"',
        '"已生成 ${i + 1}/${annotated.size} 段声音" // ', 1)),
     '续跑起点/重做口径被削'),
    ('取消分流被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val cancelled = code == -5', 'val cancelled = false', 1)), '重做取消分流被削'),
    ('CANCELLED 事件名被换回 FAIL', lambda d: d.__setitem__('producer', d['producer'].replace(
        '"SEG_REDO_CANCELLED"', '"SEG_REDO_FAIL"', 1)), '重做取消分流被削'),
    ('取消文案回潮', lambda d: d.__setitem__('producer', d['producer'].replace(
        '被停止打断，标记留着下次继续', '留待下次续跑', 1)), '重做取消分流被削'),
    ('进度真值被换成实起段', lambda d: d.__setitem__('producer', d['producer'].replace(
        'val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)',
        'val restoredDone = firstWorkSeg', 1)), 'R441/R440 判定链被改'),
    ('退出原因回退单参签名', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        'private fun exitReasonName(r: Int, desc: String? = null): String {',
        'private fun exitReasonName(r: Int): String = when (r) {', 1)), '退出原因分类被削'),
    ('description 判空被摘', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        'if (cleanWords.any { d.contains(it, ignoreCase = true) })',
        'if (false) {', 1)), '退出原因分类被削'),
    ('清理词表被清空', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        '"LockScreenClean", "SwipeUpClean", "umms_"', '', 1)), '退出原因分类被削'),
    ('系统清理结论被改', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        'return "系统清理/回收"', 'return "用户主动退出"', 1)), '退出原因分类被削'),
    ('APP_EXIT 不传 description', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        'exitReasonName(r.reason, r.description)', 'exitReasonName(r.reason)', 1)),
     '单参旧调用回潮'),
    ('应用更新兜底被摘', lambda d: d.__setitem__('eventlog', d['eventlog'].replace(
        'REASON_PACKAGE_UPDATED -> "应用更新"', '', 1)), '退出原因分类被削'),
    ('复刻 scan 被改成只认新段', lambda d: d.__setitem__('self', d['self'].replace(
        "cand = [x for x in (first_pending, first_redo) if x >= 0]",
        "cand = [first_pending]")), '逻辑用例'),
    ('复刻清理词表被清空', lambda d: d.__setitem__('self', d['self'].replace(
        "CLEAN_WORDS = ('lockscreenClean', 'swipeupclean', 'umms_', 'pressure',\n"
        "               'selfcheck', 'lowmemorykiller')", "CLEAN_WORDS = ()")),
     '系统清理没识别'),
    ('复刻取消分流反了', lambda d: d.__setitem__('self', d['self'].replace(
        "return 'SEG_REDO_CANCELLED' if code == -5 else 'SEG_REDO_FAIL'",
        "return 'SEG_REDO_FAIL'")), '逻辑用例'),
    ('实证 03:30 首段被改', lambda d: d.__setitem__('self', d['self'].replace(
        "'first_tts_0330': 282,", "'first_tts_0330': 291,")), '逻辑用例'),
    ('实证 04:14 首段被改', lambda d: d.__setitem__('self', d['self'].replace(
        "'first_tts_0414': 277,", "'first_tts_0414': 295,")), '逻辑用例'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin / Android 运行时', '已证明真机不再回退')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r449_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r449_verify.py --selftest', 'python3 scripts/r449_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r449_verify.py"', '', 1)), '现行清单'),
    ('版本号被改回', lambda d: d.__setitem__('version', '1.1.84\n'), '版本真值'),
    ('基线没按日志更新', lambda d: d.__setitem__('status', d['status'].replace(
        '用户真机基线 `1.1.93`', '用户真机基线 `1.1.92`', 1)), 'status'),
    # 文档里 R449 会出现多次（卷头注释 + 多个 Entry / 段落），只替换第一处
    # 会被后面的同名锚顶替成假绿，一律全量替换。
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R449', 'R000')), 'status'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R449', 'R000')), 'roadmap'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R449', 'R000')), 'readme'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R449', 'R000')), 'changelog'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R449', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R449', 'R000')), 'code'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R449', 'R000')), 'guide'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R449', 'R000')), 'fixlist'),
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
    print('R449 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R449 FAIL %d 项' % len(e))
        return 1
    print('R449 PASS · 三次续跑「说 291 做 282 / 说 295 做 277 / 说 282 做 282」逐字复刻 · '
          '进度真值零改动 · 系统清理退出归因归位 · QT_STATUS_CANCELLED 不再误报失败 · '
          '逻辑用例全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
