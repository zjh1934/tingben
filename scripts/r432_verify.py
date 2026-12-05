#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R432 · 「暂停后继续」唯一真值守门（批次 A）。

用户口径：一本书暂停后继续，合成就会出问题；这一块代码很混乱，要仔细改。
研究员协作勘察（见 workspace `听本_断点续跑与目录页_代码勘察报告.md`）定位到
这一族真根因——进度真值被复制到六处，停机/异常出口各写各的：

  · `halted()` 及八处停机出口 new Progress(...) 不带 chapterProgress，
    _state 被换成空逐章表；下次 start() 的 prior.chapterProgress 就是空表，
    开局三帧全空 → 目录页转圈钉回第一章、下球退化成单球哨兵。
  · 段失败出口把 done 写成循环下标 i（续跑时前 N 段已落盘，i 从 0 起），
    且丢逐章表；空间用完 / 按章整理 / catch / abort 同样丢逐章表。
  · `markInterrupted` 与 `abortBeforeStart` 无条件把用户已 stopped 的档案
    改写成 interrupted / blocked → 冷启动自动续跑，「点了停止」反被跑起来。
  · `stop()` 旧顺序先写内存后落盘，进程夹在中间被杀时档案仍 running，
    restore() 把它转成 interrupted → 同样变成自动续跑。

本轮收敛口径：**停机/异常/收尾一律从 `_state.value` 取 done 与 chapterProgress**，
八处 halted 同源、段失败走 halted、phase 守卫不许覆盖用户停止、落盘先于内存。
开局三帧（R417）与 R413 扫盘顺序一字不动，正文 / 拼章链 / 让路链不动。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'producer': APP / 'core/Producer.kt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def body(text, signature):
    """取 `signature` 之后第一个完整函数体（到下一个同缩进 private fun 之前）。"""
    i = text.find(signature)
    if i < 0:
        return ''
    j = text.find('\n    private fun ', i + len(signature))
    k = text.find('\n    fun ', i + len(signature))
    ends = [x for x in (j, k) if x > 0]
    return text[i:min(ends) if ends else len(text)]


# ---------------------------------------------------------------------------
# 纯内存复刻：三类场景，旧写法必须能复现 bug，新写法必须堵住
# ---------------------------------------------------------------------------

def legacy_halted(state, ignored_done, total):
    """旧 halted()：done 认 _state，但逐章表被换成空表。"""
    t = max(total, 0)
    return {'running': False, 'stage': '已停止',
            'done': max(0, min(state['done'], t)), 'total': t,
            'chapterProgress': {}}


def fixed_halted(state, ignored_done, total):
    """R432 halted()：done 与逐章表都从同一份 _state 取。"""
    t = max(total, 0)
    return {'running': False, 'stage': '已停止',
            'done': max(0, min(state['done'], t)), 'total': t,
            'chapterProgress': dict(state['chapterProgress'])}


def start_seed(prior):
    """start() 的 prior → 开局帧（R417 三帧同源）。"""
    return {'done': prior['done'], 'total': prior['total'],
            'chapterProgress': dict(prior['chapterProgress'])}


def first_pending(chapter_progress):
    """R413 之前空表兜底第 0 章；有表时取最靠前未完成章。"""
    if not chapter_progress:
        return 0
    pending = [k for k, v in chapter_progress.items() if v < 1.0]
    return min(pending) if pending else 0


def legacy_seg_abort(state, i, total):
    """旧段失败出口：done = 循环下标 i，逐章表清空。"""
    return {'done': i, 'chapterProgress': {}}


def fixed_seg_abort(state, i, total):
    """R432 段失败出口：halted() 同源。"""
    h = fixed_halted(state, i, total)
    return {'done': h['done'], 'chapterProgress': h['chapterProgress']}


def after_exception(phase, guarded):
    """catch / abort 在用户点停止之后到达：旧写法无条件改写成 interrupted。"""
    if guarded and phase in ('stopped', 'blocked', 'reconfirm', 'done'):
        return phase
    return 'interrupted'


def auto_resume_allowed(phase):
    """TaskResume.autoResumeBlockReason 的简化：interrupted 放行，stopped 拦。"""
    return phase not in ('stopped', 'blocked', 'reconfirm', 'done', 'queued')


def killed_between(order):
    """stop() 落盘与内存同步之间进程被杀，restore() 看到的档案态。"""
    disk = 'stopped' if order == 'new' else 'running'   # new=先落盘；old=先内存
    return 'interrupted' if disk == 'running' else 'stopped'


def simulate():
    e = []
    state = {'done': 205, 'total': 26678,
             'chapterProgress': {0: 1.0, 1: 0.4, 2: 0.0}}

    # ① 停止 → 继续：旧写法空逐章表让转圈钉回第 0 章，新写法停在第 2 章
    old = start_seed(legacy_halted(state, 6, 26678))
    new = start_seed(fixed_halted(state, 6, 26678))
    if old['chapterProgress'] or first_pending(old['chapterProgress']) != 0:
        e.append('模拟①：旧写法没复现「空表兜底第 0 章」')
    if new['chapterProgress'] != state['chapterProgress'] or \
            first_pending(new['chapterProgress']) != 1:
        e.append('模拟①：新写法没保住逐章表 / 当前章')

    # ② 段失败 / 停机出口：旧写法把 205 倒退成段号 3，新写法同源；
    #    跨运行态 done 大于本轮循环号时 maxOf 不许倒退（R368）
    if legacy_seg_abort(state, 3, 26678)['done'] != 3:
        e.append('模拟②：旧写法没复现「进度倒退到循环下标」')
    if fixed_seg_abort(state, 3, 26678)['done'] != 205:
        e.append('模拟②：新写法没按 _state 真值收口')
    if max(state['done'], 3 + 1) != 205:
        e.append('模拟②：maxOf 跨运行态防倒退失效')
    if legacy_seg_abort(state, 3, 26678)['chapterProgress'] != {}:
        e.append('模拟②：旧写法没复现「段失败丢逐章表」')

    # ③ phase 竞态 / 落盘顺序：旧写法冷启动会把已停止的任务自动跑起来
    if after_exception('stopped', False) != 'interrupted' or \
            not auto_resume_allowed(after_exception('stopped', False)):
        e.append('模拟③：旧写法没复现「停止被当崩溃中断自动续跑」')
    if after_exception('stopped', True) != 'stopped' or \
            auto_resume_allowed(after_exception('stopped', True)):
        e.append('模拟③：phase 守卫没拦住')
    if killed_between('old') != 'interrupted' or killed_between('new') != 'stopped':
        e.append('模拟③：stop() 落盘顺序没复现被杀窗口')
    if after_exception('blocked', True) != 'blocked' or \
            after_exception('done', True) != 'done':
        e.append('模拟③：blocked / done 也被守卫覆盖')

    return e


# ---------------------------------------------------------------------------
# 静态判据
# ---------------------------------------------------------------------------

def check(s):
    e = simulate()
    p, ci, r135, status, mp = (s['producer'], s['ci'], s['r135'],
                              s['status'], s['map'])

    if 'val openingTruth = _state.value' not in p or \
            'val seedState = _state.value' not in p:
        e.append('R417 开局三帧同源被破坏')
    if 'VoiceCache.switchTo' not in p:
        e.append('R413 扫盘顺序所依赖的音色套切换被摘')

    # ① stop()：先落盘，后同步内存
    a, b = p.find('TaskResume.save(c, stopped)'), p.find('current = stopped')
    if a < 0 or b < 0 or a > b:
        e.append('stop() 没先落盘 stopped（被杀窗口会把档案留在 running）')

    # ② 八处停机出口同源，且 halted 带逐章表
    hb = body(p, 'private fun halted(')
    if 'val done = _state.value.done.coerceIn' not in hb:
        e.append('halted 丢了 R368 真值口径（又把文件个数当进度）')
    if 'chapterProgress = _state.value.chapterProgress' not in hb:
        e.append('halted 停机出口把逐章表换成空表')
    if p.count('_state.value = halted(') != 8:
        e.append('八处停机出口数量变了（必须全部走 halted）')

    # ③ 段失败出口：走 halted，不再用 i / wavs.size 当进度
    if 'Progress(false, "没完成", i' in p:
        e.append('段失败出口回潮用循环下标当进度')
    for tok in ('val stoppedHere = halted(i, annotated.size, gateFails + synthFails)',
                'stoppedHere.copy(', 'kept=${stoppedHere.done}'):
        if tok not in p:
            e.append('段失败出口没走 halted 同源真值: ' + tok[:50])
    abort_log_at = p.find('"TTS_SEG_ABORT"')
    abort_log = p[abort_log_at:abort_log_at + 320] if abort_log_at >= 0 else ''
    if 'kept=${wavs.size}' in abort_log:
        e.append('段失败日志回潮把拼接文件数当已做段数')

    # ④ catch / abort 帧带逐章表
    if '.copy(chapterProgress = p0.chapterProgress)' not in p:
        e.append('catch 异常帧丢了逐章表')
    if '.copy(chapterProgress = kept.chapterProgress)' not in p:
        e.append('abort 异常帧丢了逐章表')

    # ⑤ phase 守卫：不覆盖用户已停止的任务，恢复时保留真值
    if 'if (t.phase in setOf("stopped", "blocked", "reconfirm", "done")) return' not in p:
        e.append('markInterrupted 丢了「手动停止绝不自动续跑」最后一道闸')
    for tok in ('if (t.phase == "stopped" || t.phase == "done" || t.phase == "reconfirm")',
                '_state.value = kept.copy(running = false)', 'PRODUCE_ABORT_GUARDED'):
        if tok not in p:
            e.append('abortBeforeStart 丢了不覆盖守卫或真值恢复: ' + tok[:50])
    if 'Progress(false, stage, 0, 0, 0, msg)' in p:
        e.append('abort 守卫分支回潮清 0/0')

    # ⑥ 空间用完 / 按章整理帧不再清空逐章表
    space = p[p.find('"空间用完了，已做好'):p.find('EventLog.log(EventLog.Kind.PIPELINE, "STORAGE_PARTIAL_STOP"')]
    if 'chapterProgress = _state.value.chapterProgress' not in space:
        e.append('空间收尾丢了逐章表')
    pack = p[p.find('emit("正在按章整理"'):p.find('// R272', p.find('emit("正在按章整理"'))]
    if 'chapterProgress = _state.value.chapterProgress' not in pack:
        e.append('按章整理帧丢了逐章表')

    # ⑦ 挂载与文档
    if not re.search(r'run: python3 scripts/r432_verify\.py\s*$', ci, re.M):
        e.append('CI 漏挂正向 r432')
    if 'python3 scripts/r432_verify.py --selftest' not in ci:
        e.append('CI 漏挂反向 r432')
    if '"r432_verify.py"' not in r135:
        e.append('现行清单漏登记 r432')
    if 'R432' not in status or '暂停后继续' not in status:
        e.append('STATUS 没写 R432 唯一真值口径')
    if 'R432' not in mp or 'Producer.kt' not in mp:
        e.append('工程文件地图没登记 R432')

    return e


BAD = [
    ('stop 回潮先内存后落盘',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '                TaskResume.save(c, stopped)\n                // 同步内存态',
         '                // 同步内存态', 1)), '先落盘'),
    ('halted 丢逐章表',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '            "已停在 $done/$total 段，已做好的都留着。点「继续制作」从这接着跑。",\n'
         '            chapterProgress = _state.value.chapterProgress)',
         '            "已停在 $done/$total 段，已做好的都留着。点「继续制作」从这接着跑。")', 1)),
     '空表'),
    ('halted 丢 R368 真值',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'val done = _state.value.done.coerceIn(0, total.coerceAtLeast(0))',
         'val done = ignoredDone', 1)), 'R368'),
    ('八处出口少一处',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '_state.value = halted(i, annotated.size, gateFails + synthFails)',
         '_state.value = Progress(false, "已停止", i, annotated.size, 0, "")', 1)),
     '八处'),
    ('段失败回潮用 i',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'val stoppedHere = halted(i, annotated.size, gateFails + synthFails)',
         'val stoppedHere = Progress(false, "没完成", i, annotated.size, 0, "")', 1)),
     '循环下标'),
    ('段失败日志回潮文件数',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'kept=${stoppedHere.done}', 'kept=${wavs.size}', 1)), '拼接文件数'),
    ('catch 丢逐章表',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '.copy(chapterProgress = p0.chapterProgress)', '', 1)), 'catch 异常帧'),
    ('abort 丢逐章表',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '.copy(chapterProgress = kept.chapterProgress)', '', 1)), 'abort 异常帧'),
    ('abort 不覆盖守卫被摘',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'if (t.phase == "stopped" || t.phase == "done" || t.phase == "reconfirm") {',
         'if (false) {', 1)), '不覆盖守卫'),
    ('abort 守卫分支清 0/0',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '_state.value = kept.copy(running = false)',
         '_state.value = Progress(false, stage, 0, 0, 0, msg)', 1)), '清 0/0'),
    ('markInterrupted 守卫被摘',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'if (t.phase in setOf("stopped", "blocked", "reconfirm", "done")) return',
         '', 1)), '最后一道闸'),
    ('空间收尾丢逐章表',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '                    "空间用完了，已做好 ${_state.value.done} 段并都留着；清出空间后再点「继续制作」",\n'
         '                    chapterProgress = _state.value.chapterProgress)',
         '                    "空间用完了，已做好 ${_state.value.done} 段并都留着；清出空间后再点「继续制作」")', 1)),
     '空间收尾'),
    ('按章整理丢逐章表',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         '            "正在把各章的小块拼成章音频…",\n'
         '            chapterProgress = _state.value.chapterProgress)',
         '            "正在把各章的小块拼成章音频…")', 1)), '按章整理帧'),
    ('开局三帧被摘',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'val openingTruth = _state.value', '', 1)), '开局三帧'),
    ('seed 帧被摘',
     lambda d: d.__setitem__('producer', d['producer'].replace(
         'val seedState = _state.value', '', 1)), '开局三帧'),
    ('CI 漏挂正向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/r432_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂正向'),
    ('CI 漏挂反向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'python3 scripts/r432_verify.py --selftest',
         'python3 scripts/r432_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r432_verify.py"', '', 1)),
     '现行清单'),
    ('STATUS 删口径',
     lambda d: d.__setitem__('status', d['status'].replace('R432', 'R000')),
     'STATUS'),
    ('地图删口径',
     lambda d: d.__setitem__('map', d['map'].replace('R432', 'R000')),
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
    print('R432 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R432 FAIL %d 项' % len(e))
        return 1
    print('R432 PASS · 停机八出口同源 / 逐章表不丢 / phase 守卫 / 落盘先于内存 / 开局三帧不动')
    return 0


if __name__ == '__main__':
    sys.exit(main())
