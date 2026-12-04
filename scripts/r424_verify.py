#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R424 · 悬浮朗读球 Step 5：块级断点 / 单块重试 / 死信记录 守门。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。

守的是本轮口径：
  · 只在「用户点球」这一次手势里按文本哈希复用未完成任务，只补缺失块；
  · 绝不启动自动续跑、不排队重放、不后台重传；一次点击仍等于一次事务；
  · 单块最多 3 次尝试，退避只在释放锁之后；参数/引擎硬错直接死信；
  · 死信块绝不当成功块入队，条目 reason 记短码，不假装完整；
  · 首页 InputReadUi 走 OFF 默认分支，行为一字不动；TextSplitter 口径不碰。
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'ver': ROOT / 'version.txt',
    'changelog': ROOT / 'CHANGELOG.md',
    'readme': ROOT / 'README.md',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'runner': APP / 'core/ClipTaskRunner.kt',
    'service': APP / 'ClipBallService.kt',
    'library': APP / 'core/ClipLibrary.kt',
    'input': APP / 'InputReadUi.kt',
    'splitter': APP / 'core/TextSplitter.kt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'r420': ROOT / 'scripts/r420_verify.py',
    'r419': ROOT / 'scripts/r419_verify.py',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def check(s):
    e = []
    rn = s['runner']
    sv = s['service']
    lb = s['library']

    # ── 1. 双策略：OFF 保首页语义，RESUME 只给悬浮球 ────────────────
    for tok in ('enum class ResumePolicy { OFF, RESUME }',
                'policy: ResumePolicy = ResumePolicy.OFF',
                'if (policy == ResumePolicy.OFF)',
                'TextSplitter.split', 'OWNER_CLIP', 'awaitAndAcquire'):
        if tok not in rn:
            e.append('执行体缺 ' + tok)
    if 'ResumePolicy' in s['input']:
        e.append('首页被接进 RESUME 分支（首页行为必须一字不动）')
    if 'ResumePolicy.RESUME' not in sv:
        e.append('悬浮球没显式开 RESUME')

    # ── 2. 断点档案：只记非正文事实、幂等三条件、切块版本 ───────────
    for tok in ('fun pickTaskKey', '.parts.json', 'fun textHash', 'SPLIT_VERSION',
                'old.optString("textHash") == hash', 'old.optInt("total", -1) == chunks.size',
                'blockState(doc, i) == "DONE"', 'f.length() > MIN_WAV_BYTES',
                'setBlock(doc, i, "DONE", f.length())', 'fun readMeta', 'fun writeMeta',
                'AtomicJson.write', 'AtomicJson.read', 'put("textHash", hash)',
                'put("splitVersion", SPLIT_VERSION)', 'put("blocks", JSONArray())'):
        if tok not in rn:
            e.append('断点档案缺 ' + tok)
    if 'put("text", text)' in rn or 'put("body"' in rn:
        e.append('档案里写了正文（红线）')
    if 'st != "DONE" && st != "CANCELLED"' not in rn:
        e.append('pickTaskKey 没排除已完成任务（会拿旧档案当续跑）')

    # ── 3. 重试：3 次、退避在释放锁之后、硬错直接死信 ───────────────
    for tok in ('MAX_ATTEMPTS = 3', 'for (attempt in 1..MAX_ATTEMPTS)',
                'SynthArbiter.release(SynthArbiter.OWNER_CLIP)',
                'delay(300L * attempt)', 'fun nonRetryable', 'fun shortCode'):
        if tok not in rn:
            e.append('重试链路缺 ' + tok)
    i_rel = rn.find('SynthArbiter.release(SynthArbiter.OWNER_CLIP)',
                    rn.find('for (attempt in 1..MAX_ATTEMPTS)'))
    i_dly = rn.find('delay(300L * attempt)')
    if i_rel < 0 or i_dly < 0 or i_rel > i_dly:
        e.append('退避挪到释放锁之前（会饿死让路方）')

    # ── 4. 死信：不当成功块、落盘可回看、条目不假装完整 ─────────────
    for tok in ('fun addDead', 'setBlock(doc, i, "DEAD", 0)', 'CLIP_BALL_DEAD_BLOCK',
                '"status", "INTERRUPTED"', 'parts.dead.isNotEmpty()',
                'parts.dead.size', '"dead:$deadCount"', 'deadCount: Int = 0'):
        if (tok not in rn and tok not in sv and tok not in lb):
            e.append('死信链路缺 ' + tok)
    # 精确锚点：CLIP_BALL_DEAD 是 runner 里 CLIP_BALL_DEAD_BLOCK 的子串，
    # 混在多源循环里会假绿，必须单独在 service 里查完整调用。
    if 'EventLog.ui("CLIP_BALL_DEAD"' not in sv:
        e.append('死信链路缺 悬浮球死信埋点')
    if 'out += f' not in rn:
        e.append('成功块没入队')
    if 'val dead = mutableListOf<Int>()' not in rn:
        e.append('没按档案顺序回传死信索引')

    # ── 5. 手动性：只在点球里查，零自动续跑 ─────────────────────────
    if 'pickTaskKey(this, text)' not in sv:
        e.append('任务键不是在点球回调里挑的')
    for bad, pat in (('LaunchedEffect', r'LaunchedEffect\s*\('),
                     ('WorkManager', r'WorkManager'),
                     ('BOOT_COMPLETED', r'BOOT_COMPLETED'),
                     ('enqueueUniqueWork', r'enqueueUniqueWork'),
                     ('ConnectivityManager', r'ConnectivityManager')):
        if re.search(pat, sv) or re.search(pat, rn):
            e.append('断点链路出现自动触发写法 ' + bad)
    if 'onStart' in sv and 'pickTaskKey' in sv:
        # onStart 里不许自动挑任务键续跑
        if re.search(r'onStart[^}]{0,400}pickTaskKey', sv, re.S):
            e.append('onStart 里自动续跑（破一次点击一次事务）')

    # ── 6. 守恒：旧锚点一个不破 ─────────────────────────────────────
    for tok in ('MIN_SYNTH_MS = 300L', 'PLAY_TAIL_MS = 600L', 'ERROR_MS',
                'ClipTaskRunner.run', 'createParts', 'PlayQueue.setTracks',
                'ClipReadLauncher.launch', 'ClipBridge.consume'):
        if tok not in sv:
            e.append('R419/R420 旧锚点被改坏 ' + tok)
    if 'TextSplitter' not in s['splitter']:
        e.append('TextSplitter 文件异常')
    if 'playableFiles' not in lb:
        e.append('多块兼容被摘')

    # ── 7. 发版对齐 ─────────────────────────────────────────────────
    ver = s['ver'].strip()
    # R426 · 不绑死某个修订号（一升版就恒红）；仍要求四份文档都含当前真值。
    if not re.match(r'^1\.1\.\d+$', ver):
        e.append('版本真值源格式不对')
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐 ' + k)
    if 'r424_verify.py' not in s['ci']:
        e.append('CI 漏挂 r424')
    if '"r424_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r424')

    return e


BAD = [
    ('OFF 分支被摘', lambda d: d.__setitem__('runner', d['runner'].replace('if (policy == ResumePolicy.OFF)', 'if (false)')), '执行体缺'),
    ('双策略被抹平', lambda d: d.__setitem__('runner', d['runner'].replace('enum class ResumePolicy { OFF, RESUME }', 'enum class ResumePolicy { OFF }')), '执行体缺'),
    ('首页被接进 RESUME', lambda d: d.__setitem__('input', d['input'] + '\n// ResumePolicy.RESUME\n'), '首页被接进'),
    ('悬浮球没开 RESUME', lambda d: d.__setitem__('service', d['service'].replace('ResumePolicy.RESUME', 'ResumePolicy.OFF')), '没显式开 RESUME'),
    ('任务键生成被摘', lambda d: d.__setitem__('runner', d['runner'].replace('fun pickTaskKey', 'fun noPickKey')), '断点档案缺'),
    ('文本哈希被摘', lambda d: d.__setitem__('runner', d['runner'].replace('old.optString("textHash") == hash', 'true')), '断点档案缺'),
    ('分块版本被摘', lambda d: d.__setitem__('runner', d['runner'].replace('put("splitVersion", SPLIT_VERSION)', 'put("splitVersion", "x")')), '断点档案缺'),
    ('档案写正文', lambda d: d.__setitem__('runner', d['runner'] + '\n// put("text", text)\n'), '正文'),
    ('幂等被放宽成只看文件', lambda d: d.__setitem__('runner', d['runner'].replace('blockState(doc, i) == "DONE"', 'true')), '断点档案缺'),
    ('DONE 写在复测前', lambda d: d.__setitem__('runner', d['runner'].replace('setBlock(doc, i, "DONE", f.length())', 'setBlock(doc, i, "DONE", 0)')), '断点档案缺'),
    ('重试次数被降', lambda d: d.__setitem__('runner', d['runner'].replace('MAX_ATTEMPTS = 3', 'MAX_ATTEMPTS = 1')), '重试链路缺'),
    ('退避被摘', lambda d: d.__setitem__('runner', d['runner'].replace('delay(300L * attempt)', 'Unit')), '重试链路缺'),
    ('锁不释放', lambda d: d.__setitem__('runner', d['runner'].replace('SynthArbiter.release(SynthArbiter.OWNER_CLIP)', 'Unit')), '重试链路缺'),
    ('死信记录被摘', lambda d: d.__setitem__('runner', d['runner'].replace('fun addDead', 'fun noDead')), '死信链路缺'),
    ('死信当成功入队', lambda d: d.__setitem__('runner', d['runner'].replace('setBlock(doc, i, "DEAD", 0)', 'out += f')), '死信链路缺'),
    ('死信埋点被摘', lambda d: d.__setitem__('service', d['service'].replace('EventLog.ui("CLIP_BALL_DEAD"', 'EventLog.ui("NO_DEAD"')), '死信埋点'),
    ('条目不记 reason', lambda d: d.__setitem__('library', d['library'].replace('"dead:$deadCount"', '""')), '死信链路缺'),
    ('中断态被写成 DONE', lambda d: d.__setitem__('runner', d['runner'].replace('"status", "INTERRUPTED"', '"status", "DONE"')), '死信链路缺'),
    ('onStart 自动续跑', lambda d: d.__setitem__('service', d['service'] + '\n// fun onStart(){ pickTaskKey(this, "") }\n'), '自动续跑'),
    ('让路队列重放回潮', lambda d: d.__setitem__('runner', d['runner'] + '\n// WorkManager.enqueueUniqueWork\n'), '自动触发写法'),
    ('旧锚点 MIN_SYNTH 被改', lambda d: d.__setitem__('service', d['service'].replace('MIN_SYNTH_MS = 300L', 'MIN_SYNTH_MS = 0L')), '旧锚点'),
    ('多块兼容被摘', lambda d: d.__setitem__('library', d['library'].replace('playableFiles', 'singleFile')), '多块兼容'),
    ('CI 漏挂', lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r424_verify.py', '')), 'CI 漏挂'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace('"r424_verify.py"', '')), '现行清单'),
    ('版本串没对齐', lambda d: d.__setitem__('status', d['status'].replace(d['ver'].strip(), '9.9.9')), '版本串没对齐'),
]


def selftest():
    base = sources()
    failed = []
    for name, mut, expect in BAD:
        d = dict(base)
        mut(d)
        got = check(d)
        ok = any(expect in g for g in got)
        print(('  OK   ' if ok else '  FAIL ') + name)
        if not ok:
            failed.append(name)
    print('R424 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R424 FAIL %d 项' % len(e))
        return 1
    print('R424 PASS · 块级断点 / 单块重试 / 死信 / 手动性 / 守恒')
    return 0


if __name__ == '__main__':
    sys.exit(main())
