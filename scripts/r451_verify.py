#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R451 · 1.1.86 真机日志「点继续制作就闪退」修复守门。

用户 2026-12-19 23:32:56 诊断摘要（`1.1.86` / Xiaomi 24117RK2CC / Android 17
API 37）里三次 Java 崩溃全是同一个：
  ForegroundServiceDidNotStartInTimeException: Context.startForegroundService()
  did not then call Service.startForeground(): ServiceRecord{.../.ProduceService}

日志时序（23:32:27.992 → 28.067，另两次 33.644 → 33.724 同构）：
  27.992 FGS_BEGIN           ← start() 调 ProduceService.begin()
  27.997 OPEN_BOOK
  28.004 PRODUCE_BLOCKED     ← 12ms：先在调音台导入一小段参考音频，再合成。
  28.010 FGS_FINISH          ← finally 调 finish()，内含 stopService()
  28.013 QUEUE_PAUSE
  28.064 FGS_READY           ← 服务终于 onStartCommand / startForeground，晚 54ms
  28.065 FGS_DESTROY
  28.067 JAVA_CRASH          ← 系统判「起了前台服务却没及时进前台」

**根因（代码可证）**：`Producer.start()` 第 515 行先 `ProduceService.begin()`
（→ `Context.startForegroundService()`），然后才 `scope.launch { run(...) }`；
而 `run()` 第 725 行才做 `ModelStore.synthesisBlockReason(c)` 门控。用户切到
base 模式（`MODE_CHANGED_KEEP`）却没导入参考音频，门控 12ms 内早退 →
`abortBeforeStart` → `finally` → `ProduceService.finish()` → `stopService()`。
于是 stopService 早于 onStartCommand/startForeground，Android 12+ 直接抛异常。

**修法（两道，都不改进度真值与队列口径）**：
A 主因：`start()` 把 `synthesisBlockReason` / `NativeEngine.isAvailable` 两道
  配置门控**前移到 begin 之前**，走新增 `blockStart()`：不启 FGS、不 launch
  协程，同源留真值 / 暂停队列 / 落 blocked。`run()` 保留二次守卫。
  `begin()` 失败路径也改走 `blockStart`，少一份各写各的收尾。
B 通用防线：`ProduceService.finish()` 在把 `foreground` 归 false 前先读
  `wasForeground`；服务还没进前台就 finish 时**不 stopService**，让服务起来
  在 `onStartCommand` 里 `startForeground` 后看到 `finished` 自行 `stopSelf()`。

**能力边界**：本脚本纯内存复刻「调用先后」与「前台/停止」两态时序，
不是 Android 前台服务管理器；真机不再崩要等 1.1.87 装上后点一次「继续制作」，
看日志里 FGS_BEGIN 不再紧跟 JAVA_CRASH。沙盒无 Android SDK，静态绿 != 编译过。

用法：python3 scripts/r451_verify.py [--selftest]
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'service': APP / 'ProduceService.kt',
    'model': APP / 'core/ModelStore.kt',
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


# 1.1.86 真机日志三次崩溃的时序证据（毫秒，只留节点名与相对时刻）
EVIDENCE = [
    ('FGS_BEGIN', 0), ('OPEN_BOOK', 5), ('PRODUCE_BLOCKED', 12),
    ('FGS_FINISH', 18), ('QUEUE_PAUSE', 21), ('FGS_READY', 72),
    ('FGS_DESTROY', 73), ('JAVA_CRASH', 75),
]
BLOCK_REASON = '没开始：先在调音台导入一小段参考音频，再合成。'


def old_order(events):
    """复刻旧顺序：begin 在门控之前 → finish 早于 startForeground。"""
    t = {n: ms for n, ms in events}
    return (t['FGS_BEGIN'] < t['PRODUCE_BLOCKED'] and
            t['FGS_FINISH'] < t['FGS_READY'] and
            t['JAVA_CRASH'] > t['FGS_READY'])


def new_order(gate_before_begin=True):
    """复刻新顺序：门控先过，不启 FGS，自然没有 finish/就绪/崩溃节点。"""
    if not gate_before_begin:
        return None
    return ['PRODUCE_MODE', 'PRODUCE_BLOCKED', 'QUEUE_PAUSE']


def finish_branch(was_foreground):
    """复刻 finish 两态：true 走 stopService，false 交给 onStartCommand。"""
    return 'stopService' if was_foreground else 'FGS_FINISH_EARLY'


def body(text, signature):
    """取某个函数/方法的源码窗口，口径判据只在函数体内查，不被别处同名串糊过去。"""
    i = text.find(signature)
    return text[i:i + 1600] if i >= 0 else ''


def logic_cases(s):
    bad = []
    if not old_order(EVIDENCE):
        bad.append('旧时序复刻错了：本该 begin 早于门控、finish 早于 startForeground')
    if new_order(True) != ['PRODUCE_MODE', 'PRODUCE_BLOCKED', 'QUEUE_PAUSE']:
        bad.append('新时序复刻错了：门控先过不该启 FGS')
    if finish_branch(True) != 'stopService' or finish_branch(False) != 'FGS_FINISH_EARLY':
        bad.append('finish 两态分流复刻错了')
    if 'ForegroundServiceDidNotStartInTimeException' not in s['self']:
        bad.append('崩溃类型证据被删')
    if BLOCK_REASON not in s['self']:
        bad.append('门控原因证据被删')
    return bad


def check(s):
    e = []
    pr, sv, md = s['producer'], s['service'], s['model']

    # ① 主因：门控必须前移到 begin 之前（按位置判，不是只看字符串存在）
    gate = pr.find('ModelStore.synthesisBlockReason(c)?.let { why ->')
    begin = pr.find('if (!ProduceService.begin(c, book.title, seedDone, seedTotal))')
    run_gate = pr.find('ModelStore.synthesisBlockReason(c)?.let { reason ->')
    if gate < 0:
        e.append('start() 里缺前置配置门控')
    if begin < 0:
        e.append('ProduceService.begin 调用点被摘')
    if gate >= 0 and begin >= 0 and gate > begin:
        e.append('配置门控又排到 begin 之后（闪退根因回潮）')
    if run_gate < 0:
        e.append('run() 里二次守卫被删')
    if gate >= 0 and run_gate >= 0 and gate == run_gate:
        e.append('两处门控被合成一处，二次守卫没了')
    if 'if (!NativeEngine.isAvailable()) {\n            blockStart(c, NativeEngine.shortReason())' not in pr:
        e.append('native 可用性门控没前移')
    # blockStart 本体与三处调用；口径只在函数体内查，别处同名串不算数。
    bs = body(pr, 'private fun blockStart(c: Context')
    for tok in ('private fun blockStart(c: Context, reason: String, crashTag: String? = null)',
                'lastStartError = reason', 'busy = false', 'cancelRequested = false',
                'abortBeforeStart(reason)',
                'TaskResume.setQueuePaused(c.applicationContext, true)',
                'EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_PAUSE",',
                'if (crashTag != null) EventLog.log(EventLog.Kind.CRASH, crashTag, reason)'):
        if tok not in bs:
            e.append('blockStart 口径被削: ' + tok[:62])
    if pr.count('blockStart(c, ') < 3:
        e.append('blockStart 调用点不足（门控 2 + begin 失败 1）')
    if 'blockStart(c, why, "PRODUCE_FGS_BLOCKED")' not in pr:
        e.append('begin 失败没复用 blockStart')
    # 崩溃成因注释与入口语义
    if 'ForegroundServiceDidNotStartInTimeException' not in pr:
        e.append('根因注释被删')
    if '配置门控必须在 startForegroundService 之前' not in pr:
        e.append('顺序约束注释被删')
    # R139/R175/R416 老口径不许被抹
    for tok in ('private fun abortBeforeStart(msg: String, stage: String = "没开始")',
                'val kept = _state.value', 'phase = "blocked"',
                'R451 · 1.1.86 真机日志实证'):
        if tok not in pr:
            e.append('Producer 老口径被削: ' + tok[:60])

    # ② 通用防线：wasForeground 必须在 foreground=false 之前读，且两态分流
    fin = body(sv, 'fun finish(c: Context, stage: String')
    wf = fin.find('val wasForeground = foreground')
    ff = fin.find('foreground = false')
    if wf < 0:
        e.append('finish() 没读 wasForeground')
    if wf >= 0 and ff >= 0 and wf > ff:
        e.append('wasForeground 读在 foreground 归 false 之后，判据失效')
    if 'if (wasForeground) {' not in fin:
        e.append('finish() 没按前台态分流')
    if 'FGS_FINISH_EARLY' not in sv:
        e.append('早退分支日志被删')
    if 'if (!Producer.isBusy() || finished) stopSelf()' not in sv:
        e.append('onStartCommand 自行收尾被摘')
    if 'startForegroundCompat(lastTitle, lastText)' not in sv:
        e.append('startForeground 调用被摘')
    # FGS_FINISH 与 finish 的既有口径
    for tok in ('fun begin(c: Context, title: String, done: Int = 0, total: Int = 0): Boolean',
                'ctx.startForegroundService(startIntent(ctx, title))',
                'EventLog.log(EventLog.Kind.PIPELINE, "FGS_FINISH",',
                'releaseWake()', 'OverlayProgress.hide(c)'):
        if tok not in sv:
            e.append('ProduceService 老口径被削: ' + tok[:60])
    if 'ForegroundServiceDidNotStartInTimeException' not in sv:
        e.append('服务侧根因注释被删')

    # ③ 门控真源本身没动
    if 'Mode.BASE ->\n                if (!VoiceRef.exists(c))' not in md:
        e.append('base 模式门控真值被改')

    # ④ 本脚本自身口径与能力边界
    for tok in ('def old_order(events):', 'def new_order(gate_before_begin=True):',
                'def finish_branch(was_foreground):', 'def logic_cases(s):',
                'def probe_self(text):', 'EVIDENCE = [',
                '不是 Android 前台服务管理器'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:58])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in logic_cases(s))

    # ⑤ CI / 现行清单 / AOCI / 文档 / 版本
    if not re.search(r'run: python3 scripts/r451_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r451')
    if 'python3 scripts/r451_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r451')
    if '"r451_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r451')
    if 'r451_verify.py[' not in s['aoci'] or 'R451' not in s['aoci']:
        e.append('AOCI 漏登记 R451')
    try:
        _v = tuple(int(x) for x in s['version'].strip().split('.'))
    except ValueError:
        _v = (0, 0, 0)
    if _v < (1, 1, 87):
        e.append('版本真值低于本轮 1.1.87')
    for k in ('status', 'roadmap', 'readme', 'changelog', 'map', 'guide', 'fixlist'):
        if 'R451' not in s[k]:
            e.append(k + ' 没登记 R451')
    # R459 等值迁移：真机基线按第五份日志更新到 1.1.93；「不许借本轮偷改基线」判据不放宽
    for k in ('status', 'roadmap'):
        if '用户真机基线 `1.1.93`' not in s[k]:
            e.append(k + ' 真机基线被改（本轮日志是 1.1.86，仍不是新基线证据）')
    return e


def probe_self(text):
    ns = {'__name__': 'r451_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r451_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    oo, no, fb, lc = (ns.get('old_order'), ns.get('new_order'),
                      ns.get('finish_branch'), ns.get('logic_cases'))
    if any(x is None for x in (oo, no, fb, lc)):
        return ['复刻行为探针: 复刻函数被摘']
    ev = ns.get('EVIDENCE', EVIDENCE)
    if not oo(ev):
        bad.append('复刻行为探针: 旧时序不再能复现崩溃链')
    # 正常时序（门控在前台服务之前、finish 在就绪之后）必须不被当成崩溃链，
    # 防止 old_order 被注入成恒真还能过关。
    if oo([('FGS_BEGIN', 100), ('PRODUCE_BLOCKED', 1), ('FGS_FINISH', 2),
           ('FGS_READY', 200), ('JAVA_CRASH', 300)]):
        bad.append('复刻行为探针: 旧顺序复刻被改成恒真')
    if no(True) != ['PRODUCE_MODE', 'PRODUCE_BLOCKED', 'QUEUE_PAUSE']:
        bad.append('复刻行为探针: 新时序不再拦在 begin 之前')
    if fb(False) != 'FGS_FINISH_EARLY':
        bad.append('复刻行为探针: finish 早退分支不再交还 onStartCommand')
    try:
        if not lc({'self': ''}):
            bad.append('复刻行为探针: 注入后逻辑用例恒绿')
    except Exception as ex:
        bad.append('复刻行为探针: logic_cases 抛 %s' % type(ex).__name__)
    return bad


BAD = [
    ('前置门控被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'ModelStore.synthesisBlockReason(c)?.let { why ->', 'null?.let { why ->', 1)),
     'start() 里缺前置配置门控'),
    ('门控挪回 begin 之后', lambda d: d.__setitem__('producer', d['producer'].replace(
        '''        ModelStore.synthesisBlockReason(c)?.let { why ->
            blockStart(c, why)
            return
        }
''', '', 1)), 'start() 里缺前置配置门控'),
    ('native 门控被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'if (!NativeEngine.isAvailable()) {\n            blockStart(c, NativeEngine.shortReason())',
        'if (false) {\n            blockStart(c, "")', 1)), 'native 可用性门控没前移'),
    ('run 二次守卫被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'ModelStore.synthesisBlockReason(c)?.let { reason ->', 'null?.let { reason ->', 1)),
     'run() 里二次守卫被删'),
    ('blockStart 被摘', lambda d: d.__setitem__('producer', d['producer'].replace(
        'private fun blockStart(c: Context, reason: String, crashTag: String? = null)',
        'private fun gone()', 1)), 'blockStart 口径被削'),
    ('blockStart 不清 busy', lambda d: d.__setitem__('producer', d['producer'].replace(
        'lastStartError = reason\n        busy = false',
        'lastStartError = reason\n        busy = true', 1)), 'blockStart 口径被削'),
    ('blockStart 不留真值', lambda d: d.__setitem__('producer', d['producer'].replace(
        'cancelRequested = false\n        abortBeforeStart(reason)',
        'cancelRequested = false', 1)), 'blockStart 口径被削'),
    ('blockStart 不暂停队列', lambda d: d.__setitem__('producer', d['producer'].replace(
        'queuePaused = true\n        TaskResume.setQueuePaused(c.applicationContext, true)',
        'queuePaused = true', 1)), 'blockStart 口径被削'),
    ('begin 失败不复用', lambda d: d.__setitem__('producer', d['producer'].replace(
        'blockStart(c, why, "PRODUCE_FGS_BLOCKED")', 'abortBeforeStart(why)', 1)),
     'begin 失败没复用 blockStart'),
    ('根因注释被删', lambda d: d.__setitem__('producer', d['producer'].replace(
        'ForegroundServiceDidNotStartInTimeException', '某异常')), '根因注释被删'),
    ('wasForeground 被摘', lambda d: d.__setitem__('service', d['service'].replace(
        'val wasForeground = foreground', 'val wasForeground = true', 1)),
     'finish() 没读 wasForeground'),
    ('读在归 false 之后', lambda d: d.__setitem__('service', d['service'].replace(
        '''            val wasForeground = foreground
            finished = true
            foreground = false''',
        '''            finished = true
            foreground = false
            val wasForeground = foreground''', 1)),
     'wasForeground 读在 foreground 归 false 之后'),
    ('分流被摘', lambda d: d.__setitem__('service', d['service'].replace(
        'if (wasForeground) {', 'if (true) {', 1)), 'finish() 没按前台态分流'),
    ('早退日志被摘', lambda d: d.__setitem__('service', d['service'].replace(
        'FGS_FINISH_EARLY', 'FGS_FINISH', 1)), '早退分支日志被删'),
    ('onStartCommand 自行收尾被摘', lambda d: d.__setitem__('service', d['service'].replace(
        'if (!Producer.isBusy() || finished) stopSelf()', '', 1)),
     'onStartCommand 自行收尾被摘'),
    ('服务侧根因注释被删', lambda d: d.__setitem__('service', d['service'].replace(
        'ForegroundServiceDidNotStartInTimeException', '某异常')), '服务侧根因注释被删'),
    ('base 门控真值被改', lambda d: d.__setitem__('model', d['model'].replace(
        'if (!VoiceRef.exists(c))', 'if (false)')), 'base 模式门控真值被改'),
    ('复刻旧顺序被改成恒真', lambda d: d.__setitem__('self', d['self'].replace(
        "return (t['FGS_BEGIN'] < t['PRODUCE_BLOCKED'] and", 'return (True and')),
     '复刻行为探针'),
    ('复刻新顺序被改', lambda d: d.__setitem__('self', d['self'].replace(
        "return ['PRODUCE_MODE', 'PRODUCE_BLOCKED', 'QUEUE_PAUSE']",
        "return ['FGS_BEGIN', 'JAVA_CRASH']")), '复刻行为探针'),
    ('复刻两态分流被改', lambda d: d.__setitem__('self', d['self'].replace(
        "return 'stopService' if was_foreground else 'FGS_FINISH_EARLY'",
        "return 'stopService'")), '复刻行为探针'),
    ('证据时序被改', lambda d: d.__setitem__('self', d['self'].replace(
        "('FGS_FINISH', 18)", "('FGS_FINISH', 200)")), '复刻行为探针'),
    ('崩溃类型证据被删', lambda d: d.__setitem__('self', d['self'].replace(
        'ForegroundServiceDidNotStartInTimeException', '某异常')), '崩溃类型证据被删'),
    ('门控原因证据被删', lambda d: d.__setitem__('self', d['self'].replace(
        "'没开始：先在调音台导入一小段参考音频，再合成。'", "''")), '门控原因证据被删'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Android 前台服务管理器', '已证明真机不再崩')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r451_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r451_verify.py --selftest', 'python3 scripts/r451_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r451_verify.py"', '', 1)), '现行清单'),
    ('AOCI 漏登记', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r451_verify.py[', 'gone451.py[', 1)), 'AOCI 漏登记'),
    ('版本号被改回', lambda d: d.__setitem__('version', '1.1.85\n'), '版本真值'),
    ('真机基线被偷改', lambda d: d.__setitem__('status', d['status'].replace(
        '用户真机基线 `1.1.93`', '用户真机基线 `1.1.86`', 1)), '真机基线被改'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R451', 'R000')), 'status'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R451', 'R000')), 'roadmap'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R451', 'R000')), 'readme'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R451', 'R000')), 'changelog'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R451', 'R000')), 'map'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R451', 'R000')), 'guide'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R451', 'R000')), 'fixlist'),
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
    print('R451 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R451 FAIL %d 项' % len(e))
        return 1
    print('R451 PASS · 配置门控前移到 startForegroundService 之前 / finish 早退不撤销服务 / '
          '时序复刻与反向注入全绿 / 真值与队列口径零改动')
    return 0


if __name__ == '__main__':
    sys.exit(main())
