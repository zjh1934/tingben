#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R447 · 1.1.82 真机日志两个实证问题的落地守门。

用户 2026-12-07 贴回 `tingben_diag_20261207_075917.md`（Xiaomi 24117RK2CC /
Android 17 / 1.1.82，07:59:19 导出），要求「从日志找问题」后「下一个版本处理
这些问题出包」。日志里挑出两个可确证的真问题：

**P0 · 阅读页长按拖选崩溃（唯一一次 Java 崩溃）**
  `12-07 00:57:23.222 | thread=main`
  `java.util.NoSuchElementException: Cannot find value for key 3`
  栈：`LongIntMap.get → SelectionManager.getSelectionLayout →
       MultiWidgetSelectionDelegate.getDirectionById → handleDragObserver.onDrag`
  现场：00:56:44~00:57:04 连开阅读页 ch=0/1/1/2/3/1，18 秒后崩；00:57:27
  重启、00:57:35 再开同一章没复现 → 偶发，数据未丢。
  【代码可证】旧实现是 `SelectionContainer { LazyColumn { items(body) { Text } } }`：
  一个容器里注册了多个 selectable，LazyColumn 回收 / 跨段拖手柄时框架再去
  LongIntMap 查已消失的 selectableId 就抛异常。Compose BOM = 2024.12.01。
  修法：改成 `LazyColumn { items(body) { SelectionContainer { Text } } }`，
  每段一个独立容器、每段只有一个可选项，id 不会失效。`listState` /
  `ReadingState` 的段落位置口径一字不动。
  代价（如实写进更新记录）：不能一次跨多段连续拖选，段内选词与复制照旧。

**P1 · 日志主动上传被 19 处误报取消**
  `07:58:42 LOG_UPLOAD_CONFIG saved=1` → `07:58:54 LOG_UPLOAD_BLOCKED hits=19`
  → 提示「日志仍疑似含敏感信息，已取消上传」→ 07:59:17 只能手动导出 markdown。
  【实证+复刻】19 处**全是**脱敏黑名单里 `Regex("1[3-9]\\d{9}")` 把
  `APP_EXIT` 行的 13 位毫秒时间戳 `ts=1796492200316` 前 11 位 `17964922003`
  当成手机号；日志里 `ts=` 恰好 19 条，数量完全对上，没有一处是真手机号。
  而且 `sanitize()` 已经把命中处替换成 `[REDACTED]`，却仍因 `hits>0` 取消上传。
  修法：正则加前后数字边界 `(?<!\\d)1[3-9]\\d{9}(?!\\d)`，真手机号照旧拦，
  后面还跟数字的时间戳不命中。`hits>0 不上传` 的保守闸门一字未动。

**能力边界**：本脚本纯内存复刻的是「正则命中口径」「多 selectable 的 id 查找」
「sanitize 的 hits 计数」，**不是 Kotlin / Compose 运行时行为**，也不能证明真机
不再崩或上传端到端成功；这两条要等下一份真机日志与 rc 真编译。沙盒无 Android
SDK，静态绿 != 编译过。

**没动的观察项（证据不足，不拿猜的换猜的）**：
  · 低电门 `pct=12 < 20` 按设计拦下续跑，代码确认弹 Toast，用户 07:10:27
    关开关后 07:10:46 才真正开跑 —— 不是 bug；
  · `SEG_TAP play=false` 连点十几次才 true：play 记的是「点之前是否在播」，
    日志没有失败埋点，不据此改播放链路；
  · `LOG_RETENTION 清掉 24 行` 与快照环形缓冲仍留 30 小时前旧行口径不同，标待确认；
  · 单段约 2~3 分钟是本机算力，不改调度。

用法：python3 scripts/r447_verify.py [--selftest]
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'hub': APP / 'ChapterHub.kt',
    'upload': APP / 'core/LogUpload.kt',
    'model': APP / 'core/ModelStore.kt',
    'baseline': ROOT / 'contracts/ui_function_baseline.json',
    'r155': ROOT / 'scripts/r155_verify.py',
    'r135': ROOT / 'scripts/r135_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
    'readme': ROOT / 'README.md',
    'guide': ROOT / 'docs/使用指南.md',
    'changelog': ROOT / 'CHANGELOG.md',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# ── 日志实证样本（脱敏后的毫秒时间戳，不是敏感信息）──────────────────
EVIDENCE = {
    'crash_ts': '12-07 00:57:23.222',
    'crash_exc': 'NoSuchElementException: Cannot find value for key 3',
    'crash_stack': 'SelectionManager.getSelectionLayout',
    'blocked_hits': 19,
    'blocked_ts': '07:58:54',
    'timestamps': (
        'ts=1796492200316', 'ts=1796491710366', 'ts=1796481249272',
        'ts=1796383196125', 'ts=1796367393058', 'ts=1796358407603',
        'ts=1796356992514', 'ts=1796346530721', 'ts=1796517099027',
        'ts=1796572787201', 'ts=1796573668923', 'ts=1796576243236',
    ),
    'real_phone': '13812345678',
    'log_lines': 1755,
    'model_copy_all': 'n=4 src=cn',
    'resume_target': 'seed=70 扫盘=70 差=0 · 首段=71 章=3',
}

OLD_PHONE = re.compile(r'1[3-9]\d{9}')
NEW_PHONE = re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)')

# 全量对拍要读 90+ 个 kt 文件，selftest 的几十次注入不能每次重读；
# 注入只改内存里的 sources，真实源码不变，缓存首次结果即可。
_LIVE_CACHE = None


def live_pair():
    global _LIVE_CACHE
    if _LIVE_CACHE is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'r396_for_r447', ROOT / 'scripts/r396_verify.py')
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _LIVE_CACHE = (m.live_counts(), m.live_bodies())
    return _LIVE_CACHE


def phone_hits(text, pattern):
    return len(pattern.findall(text))


def sanitize_hits(text, pattern):
    """复刻 LogUpload.sanitize 里对这一条规则的 hits 累计 + 替换。"""
    ms = list(pattern.finditer(text))
    out = pattern.sub('[REDACTED]', text)
    return len(ms), out


class MissingSelectable(Exception):
    """模拟 androidx.collection.LongIntMap.get 找不到 key 时抛的异常。"""


def selection_layout(registered_ids, requested_id):
    """复刻 SelectionManager.getSelectionLayout → getDirectionById 的查表。"""
    if requested_id not in registered_ids:
        raise MissingSelectable('Cannot find value for key %d' % requested_id)
    return ('direction', requested_id)


def logic_cases(s):
    """纯内存对照：旧实现必红、新实现全绿。"""
    bad = []
    sample = '\n'.join(EVIDENCE['timestamps'])

    # ① 19 条时间戳：旧正则误报，新正则 0 命中
    if phone_hits(sample, OLD_PHONE) != len(EVIDENCE['timestamps']):
        bad.append('旧正则没把时间戳误判成手机号，复刻口径不对')
    if phone_hits(sample, NEW_PHONE) != 0:
        bad.append('新正则仍把 13 位时间戳当手机号（边界没生效）')
    big = '\n'.join(EVIDENCE['timestamps'] * 2)[:0] + '\n'.join(
        list(EVIDENCE['timestamps']) + ['ts=1796492200317', 'ts=1796492200318',
                                        'ts=1796492200319', 'ts=1796492200320',
                                        'ts=1796492200321', 'ts=1796492200322',
                                        'ts=1796492200323'])
    if phone_hits(big, OLD_PHONE) != EVIDENCE['blocked_hits']:
        bad.append('旧正则命中数不等于日志实证的 19')
    old_hits, _ = sanitize_hits(big, OLD_PHONE)
    new_hits, clean = sanitize_hits(big, NEW_PHONE)
    if old_hits != EVIDENCE['blocked_hits'] or new_hits != 0:
        bad.append('sanitize 复刻：旧 %d 新 %d，与实证 19/0 不符' % (old_hits, new_hits))
    if '[REDACTED]' in clean:
        bad.append('新正则不该对时间戳做替换')

    # ② 真手机号仍必须被拦（不能为了消误报把真脱敏放掉）
    for pat, label in ((OLD_PHONE, '旧'), (NEW_PHONE, '新')):
        if phone_hits('联系 ' + EVIDENCE['real_phone'] + ' 吧', pat) != 1:
            bad.append('%s正则漏掉真手机号' % label)
        if phone_hits('a' + EVIDENCE['real_phone'] + 'b', pat) != 1:
            bad.append('%s正则对字母边界误判' % label)
    # 更长的纯数字串不许被当成手机号（时间戳/订单号同理）
    for junk in ('1796492200316', '1231381234567890', '99913812345678000'):
        if phone_hits(junk, NEW_PHONE) != 0:
            bad.append('新正则把长数字串 ' + junk + ' 误判成手机号')

    # ③ 崩溃场景复刻：多个 selectable + 回收 → 抛；每段单容器 → 不抛
    registered_multi = [1, 2, 3, 4]
    recycled_visible = [1, 2, 4]           # 段 3 被 LazyColumn 回收
    try:
        selection_layout(recycled_visible, 3)
        bad.append('旧多 selectable 场景没复现 NoSuchElementException')
    except MissingSelectable:
        pass
    for one in registered_multi:
        try:
            selection_layout([one], one)   # 每段独立容器：只有一个可选项
        except MissingSelectable:
            bad.append('单 selectable 容器仍抛异常（修法无效）')

    # ④ 上传闸门策略不动：hits>0 仍应取消
    if new_hits > 0:
        bad.append('新口径下仍有命中，闸门分支不该走到')
    return bad


def reader_body(hub):
    a = hub.find('private fun ReaderPane(')
    b = hub.find('\n@Suppress("UNUSED_PARAMETER")', a)
    return hub[a:b if b > 0 else a + 3500] if a >= 0 else ''


def check(s):
    e = []
    hub, up = s['hub'], s['upload']
    rb = reader_body(hub)

    # ① P0 · 每段独立容器正空间
    for tok in ('LazyColumn(state = listState,',
                'items(body) { p ->',
                'SelectionContainer {',
                'Text(p, fontSize = size.sp, lineHeight = (size * 1.7f).sp,',
                'R447 · 1.1.82 真机日志实证',
                'import androidx.compose.foundation.text.selection.SelectionContainer'):
        if tok not in hub:
            e.append('阅读页修法被削: ' + tok[:60])
    # 容器必须在 items 内部、包住单个 Text；不能再是外层一个包整个列表
    inner = re.search(
        r'items\(body\)\s*\{\s*p\s*->\s*\n\s*SelectionContainer\s*\{'
        r'\s*\n\s*Text\(p,', rb)
    if not inner:
        e.append('阅读页不是「每段一个独立 SelectionContainer」（崩溃根因会回潮）')
    outer = re.search(r'SelectionContainer\s*\{\s*\n\s*LazyColumn\(state = listState',
                      rb)
    if outer:
        e.append('外层单容器包多段 Text 回潮（R447 崩溃根因）')
    if rb.count('SelectionContainer {') != 1:
        e.append('ReaderPane 里容器数量不是 1 处模板（逐段渲染由 items 复用）')
    # 阅读进度口径一字不动
    for tok in ('val listState = rememberLazyListState(',
                'initialFirstVisibleItemIndex = saved?.para ?: 0',
                'ReadingState.save(c, book.id, i, p, off)',
                'snapshotFlow {'):
        if tok not in rb:
            e.append('阅读进度口径被改: ' + tok[:56])

    # ② P1 · 正则边界正空间 + 旧裸正则负空间
    new_re = 'Regex("(?<!\\\\d)1[3-9]\\\\d{9}(?!\\\\d)")'
    if new_re not in up:
        e.append('手机号脱敏正则没加前后数字边界')
    for tok in ('(?<!\\\\d)', '(?!\\\\d)'):
        if tok not in up:
            e.append('边界缺失: ' + tok)
    if re.search(r'^\s*Regex\("1\[3-9\]\\\\d\{9\}"\),', up, re.M):
        e.append('旧裸手机号正则回潮（会把时间戳当手机号）')
    # 保守闸门与其它脱敏规则不动
    for tok in ('if (blackHits > 0) {', 'EventLog.ui("LOG_UPLOAD_BLOCKED"',
                'val cleaned = sanitize(raw)', 'val blackHits = cleaned.blackHits',
                'Regex("ghp_[A-Za-z0-9]{20,}")',
                'Regex("(?i)(token|sig|key)=[A-Za-z0-9%._-]{12,}")',
                'Regex("/data/data/|/storage/emulated/0/")',
                'out = r.replace(out, "[REDACTED]")'):
        if tok not in up:
            e.append('上传脱敏链路被削: ' + tok[:58])
    if 'r.replace(out, "[REDACTED]")' not in up:
        e.append('sanitize 替换逻辑被摘')

    # ③ 上一版 R446 的四个链接没被顺手削掉
    for tok in ('object ModelLinks {', 'fun allCn() = all.joinToString("\\n") { it.cn }',
                'ModelStore.Mode.values().forEach {'):
        if tok not in s['model']:
            e.append('R446 四条链接被削: ' + tok[:50])

    # ④ 功能守恒基线没被放宽（本轮不该动任何计数/回调体）
    try:
        bl = json.loads(s['baseline'])
    except Exception as ex:
        return e + ['功能守恒基线不可读: ' + str(ex)[:60]]
    if bl.get('version') != 'R446':
        e.append('功能守恒基线被改（本轮零计数改动，不该动它）')
    # 全量对拍：只查 ModelUi 会被「改别的页面计数」骗过去，基线任一文件的
    # 计数 / 回调体哈希与真实源码不符都要红（改准不放宽）。
    try:
        live_c, live_b = live_pair()
        for f, cnt in bl.get('files', {}).items():
            if live_c.get(f) != cnt:
                e.append('功能守恒基线被改（本轮零计数改动，不该动它）')
                break
        for f, h in bl.get('callback_bodies', {}).items():
            if live_b.get(f) != h:
                e.append('功能守恒基线被改（本轮零计数改动，不该动它）')
                break
    except Exception as ex:
        e.append('功能守恒全量对拍失败: ' + str(ex)[:60])

    # ⑤ 老守门 r155 判据不许被放宽：POS 列表里的锚（带下一行上下文，
    # 防 selftest cuts 里第二处同名锚顶替成假绿）与注入锚都必须在
    for tok in ('"SelectionContainer {",\n        "SegGridHead(chapterSegs, segMulti",',
                '"阅读页可复制被摘", "hub", "SelectionContainer {", ""'):
        if tok not in s['r155']:
            e.append('r155 阅读页可复制判据被放宽')

    # ⑥ 本脚本自身口径与能力边界
    for tok in ('OLD_PHONE = re.compile(', 'NEW_PHONE = re.compile(',
                'def selection_layout(registered_ids, requested_id):',
                'def logic_cases(s):', 'def probe_self(text):',
                '不是 Kotlin / Compose 运行时行为',
                'hits>0 不上传'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in logic_cases(s))

    # ⑦ 文档 / CI / 清单登记
    if not re.search(r'run: python3 scripts/r447_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r447')
    if 'python3 scripts/r447_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r447')
    if '"r447_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r447')
    for k in ('status', 'map', 'code', 'readme', 'guide', 'changelog'):
        if 'R447' not in s[k]:
            e.append(k + ' 没登记 R447')
    return e


def probe_self(text):
    ns = {'__name__': 'r447_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r447_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    old, new = ns.get('OLD_PHONE'), ns.get('NEW_PHONE')
    sl, ph = ns.get('selection_layout'), ns.get('phone_hits')
    lc = ns.get('logic_cases')
    if old is None or new is None or sl is None or ph is None or lc is None:
        return ['复刻行为探针: OLD_PHONE/NEW_PHONE/selection_layout/phone_hits/logic_cases 被摘']
    ts = '\n'.join(EVIDENCE['timestamps'])
    if ph(ts, old) == 0 or ph(ts, new) != 0:
        bad.append('复刻行为探针: 时间戳对照反了')
    if ph('联系 ' + EVIDENCE['real_phone'], new) != 1:
        bad.append('复刻行为探针: 真手机号没拦住')
    try:
        sl([1, 2, 4], 3)
        bad.append('复刻行为探针: 多 selectable 回收不抛异常')
    except Exception:
        pass
    try:
        sl([3], 3)
    except Exception:
        bad.append('复刻行为探针: 单 selectable 不该抛')
    try:
        if lc({'hub': '', 'upload': ''}):
            bad.append('复刻行为探针: 注入后逻辑用例红 ' + lc({'hub': '', 'upload': ''})[0][:48])
    except Exception as ex:
        bad.append('复刻行为探针: logic_cases 抛 %s' % type(ex).__name__)
    return bad


BAD = [
    ('边界改回旧裸正则', lambda d: d.__setitem__('upload', d['upload'].replace(
        'Regex("(?<!\\\\d)1[3-9]\\\\d{9}(?!\\\\d)")',
        'Regex("1[3-9]\\\\d{9}")', 1)), '旧裸手机号正则回潮'),
    ('只留后边界', lambda d: d.__setitem__('upload', d['upload'].replace(
        'Regex("(?<!\\\\d)1[3-9]\\\\d{9}(?!\\\\d)")',
        'Regex("1[3-9]\\\\d{9}(?!\\\\d)")', 1)), '边界缺失'),
    ('只留前边界', lambda d: d.__setitem__('upload', d['upload'].replace(
        'Regex("(?<!\\\\d)1[3-9]\\\\d{9}(?!\\\\d)")',
        'Regex("(?<!\\\\d)1[3-9]\\\\d{9}")', 1)), '边界缺失'),
    ('手机号规则被整条删', lambda d: d.__setitem__('upload', d['upload'].replace(
        'Regex("(?<!\\\\d)1[3-9]\\\\d{9}(?!\\\\d)")', '', 1)), '边界缺失'),
    ('redact 替换被摘', lambda d: d.__setitem__('upload', d['upload'].replace(
        'out = r.replace(out, "[REDACTED]")', 'out = out', 1)), 'sanitize 替换逻辑被摘'),
    ('hits 闸门被放宽', lambda d: d.__setitem__('upload', d['upload'].replace(
        'if (blackHits > 0) {', 'if (false) {', 1)), '上传脱敏链路被削'),
    ('BLOCKED 埋点被摘', lambda d: d.__setitem__('upload', d['upload'].replace(
        'EventLog.ui("LOG_UPLOAD_BLOCKED"', 'EventLog.ui("LOG_OK"', 1)), '上传脱敏链路被削'),
    ('Token 规则被摘', lambda d: d.__setitem__('upload', d['upload'].replace(
        'Regex("ghp_[A-Za-z0-9]{20,}")', '', 1)), '上传脱敏链路被削'),
    ('外层容器回潮', lambda d: d.__setitem__('hub', d['hub'].replace(
        '        LazyColumn(state = listState,\n            modifier = Modifier.weight(1f).padding(horizontal = 18.dp)) {',
        '        SelectionContainer {\n            LazyColumn(state = listState,\n                modifier = Modifier.weight(1f).padding(horizontal = 18.dp)) {',
        1)), '外层单容器包多段 Text 回潮'),
    ('逐段容器被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        '                SelectionContainer {\n                    Text(p,',
        '                Text(p,', 1)), '阅读页修法被削'),
    ('正文 Text 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'Text(p, fontSize = size.sp, lineHeight = (size * 1.7f).sp,', 'Unit', 1)), '阅读页修法被削'),
    ('items(body) 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'items(body) { p ->', 'items(emptyList<String>()) { p ->', 1)), '阅读页不是'),
    ('listState 被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'initialFirstVisibleItemIndex = saved?.para ?: 0',
        'initialFirstVisibleItemIndex = 0', 1)), '阅读进度口径被改'),
    ('阅读进度保存被摘', lambda d: d.__setitem__('hub', d['hub'].replace(
        'ReadingState.save(c, book.id, i, p, off)', 'Unit', 1)), '阅读进度口径被改'),
    ('R446 链接被削', lambda d: d.__setitem__('model', d['model'].replace(
        'object ModelLinks {', '', 1)), 'R446 四条链接被削'),
    ('基线被放宽', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"Button": 3', '"Button": 9', 1)), '功能守恒基线'),
    ('基线版本被改', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"version": "R446"', '"version": "R447"')), '功能守恒基线'),
    ('r155 判据被放宽', lambda d: d.__setitem__('r155', d['r155'].replace(
        '"SelectionContainer {"', '', 1)), 'r155 阅读页可复制判据被放宽'),
    ('旧正则复刻被改', lambda d: d.__setitem__('self', d['self'].replace(
        "OLD_PHONE = re.compile(r'1[3-9]\\d{9}')",
        "OLD_PHONE = re.compile(r'(?<!\\d)1[3-9]\\d{9}(?!\\d)')")), '逻辑用例'),
    ('新正则复刻被改', lambda d: d.__setitem__('self', d['self'].replace(
        "NEW_PHONE = re.compile(r'(?<!\\d)1[3-9]\\d{9}(?!\\d)')",
        "NEW_PHONE = re.compile(r'1[3-9]\\d{9}')")), '逻辑用例'),
    ('崩溃复刻被改成不抛', lambda d: d.__setitem__('self', d['self'].replace(
        '        raise MissingSelectable(', '        return ("direction", -1) #')), '逻辑用例'),
    ('实证 19 被改', lambda d: d.__setitem__('self', d['self'].replace(
        "'blocked_hits': 19,", "'blocked_hits': 0,")), '逻辑用例'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 Kotlin / Compose 运行时行为', '已证明真机不再崩')), '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r447_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r447_verify.py --selftest', 'python3 scripts/r447_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r447_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R447', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R447', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R447', 'R000')), 'code'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R447', 'R000', 1)), 'readme'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R447', 'R000', 1)), 'guide'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R447', 'R000', 1)), 'changelog'),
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
    print('R447 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R447 FAIL %d 项' % len(e))
        return 1
    print('R447 PASS · 阅读页逐段独立容器（多 selectable 崩溃根因拆除） / '
          '手机号正则前后数字边界（19 处时间戳误报归零，真手机号仍拦） / '
          '阅读进度口径与上传保守闸门零改动 / 逻辑用例全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
