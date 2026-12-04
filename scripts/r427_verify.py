#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R427 · 日志语义归位守门。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。

用户口径：日志不该记「版本变化流水账」，要记运行时状态，方便维护项目时
查报错、看 App 运行、修 bug。本轮落点：
  · 关于页新增一级卡片「运行日志」，直连 EventLog 的事件流 / 报错 / 运行快照；
  · 版本流水账改名「更新记录」降到页尾，不再占「日志」的名；
  · EventLog 新增 RUNTIME_STATE，把「这一刻软件什么状态」写进事件流；
  · 随包 changelog.txt 的离线可读契约（R408）一条不破，日志引擎原有口径不削；
  · 状态字段只留内部数值与短哈希，书名 / 正文 / 音色 / Token 一个不进。
"""
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'ver': ROOT / 'version.txt',
    'changelog': ROOT / 'CHANGELOG.md',
    'readme': ROOT / 'README.md',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'about': APP / 'AboutUi.kt',
    'log': APP / 'diag/EventLog.kt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def state_block(log):
    """只取新增的运行时状态函数体，判隐私不在别处误伤。"""
    if 'fun runtimeStateLine(' not in log or 'fun logRuntimeState(' not in log:
        return ''
    return log.split('fun runtimeStateLine(', 1)[1].split('fun logRuntimeState(', 1)[0]


def check(s):
    e = []
    about, log = s['about'], s['log']
    ver = s['ver'].strip()

    # ① 关于页：日志归位，流水账降级
    if 'AboutCard("运行日志")' not in about:
        e.append('关于页缺运行日志卡片')
    if 'AboutCard("更新记录")' not in about:
        e.append('版本流水账没改名叫更新记录')
    if 'AboutCard("发版说明")' in about:
        e.append('发版说明回潮（版本流水账又占了日志的名）')
    for tok in ('EventLog.exportSummary(c)', 'EventLog.recentLines(',
                'EventLog.runtimeStateLine(c)', 'EventLog.logRuntimeState(c)',
                '"最近事件", "只看报错", "运行快照"'):
        if tok not in about:
            e.append('运行日志没接 EventLog: ' + tok)
    if about.count('c.assets.open("changelog.txt")') != 1:
        e.append('随包流水账读取点异常（运行日志不许自己读 changelog）')
    if 'changelogSections(c)' not in about:
        e.append('更新记录卡片丢了随包解析入口')
    if 'verticalScroll(rememberScrollState())' not in about:
        e.append('关于页唯一一层滚动被改（R383 嵌套滚动会崩）')

    # ② 日志引擎：新增运行时状态，但原有口径一条不削
    for tok in ('fun runtimeStateLine(c: Context)', 'fun logRuntimeState(c: Context)',
                'fun recentLines(', '"RUNTIME_STATE"', 'log(Kind.AUDIT, "RUNTIME_STATE"'):
        if tok not in log:
            e.append('日志引擎缺运行时状态接口: ' + tok)
    for tok in ('RETENTION_MS', 'LOG_RETENTION', 'fun exportBundle(c: Context)',
                'fun exportSummary(c: Context)', 'fun safe(s: String?)'):
        if tok not in log:
            e.append('日志引擎原有口径被削: ' + tok)
    blk = state_block(log)
    if not blk:
        e.append('运行时状态函数体缺失')
    else:
        for tok in ('t.title', 's.label', 'voiceDescription', 'p.message',
                    '.text', 'book.title', 'Token', 'api.github.com'):
            if tok in blk:
                e.append('运行时状态混进了用户原文 / 出站: ' + tok)
        for tok in ('Producer.state.value', 'PlayQueue.state.value',
                    'ModelStore.installedModes(c)', 'c.filesDir.usableSpace'):
            if tok not in blk:
                e.append('运行时状态漏了关键状态: ' + tok)
    if ' | ERROR | ' not in log or 'errorsOnly' not in log:
        e.append('只看报错筛选没落地')

    # ③ 文档与挂载
    for k in ('readme', 'status', 'roadmap', 'changelog'):
        if ver not in s[k]:
            e.append('版本串没对齐 ' + k)
    if '## [' + ver + ']' not in s['changelog']:
        e.append('CHANGELOG 缺本版段')
    if '运行日志' not in s['status']:
        e.append('STATUS 没写日志归位口径')
    if 'python3 scripts/r427_verify.py' not in s['ci']:
        e.append('CI 漏挂 r427')
    if '"r427_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r427')

    return e


BAD = [
    ('运行日志卡片被摘',
     lambda d: d.__setitem__('about', d['about'].replace('AboutCard("运行日志")',
                                                         'AboutCard("别的")')),
     '关于页缺运行日志卡片'),
    ('更新记录改回发版说明',
     lambda d: d.__setitem__('about', d['about'].replace('AboutCard("更新记录")',
                                                         'AboutCard("发版说明")')),
     '发版说明回潮'),
    ('运行日志改去读流水账',
     lambda d: d.__setitem__('about', d['about'].replace('EventLog.exportSummary(c)',
                                                         'changelogSections(c)')),
     '运行日志没接 EventLog'),
    ('事件流查询被摘',
     lambda d: d.__setitem__('about', d['about'].replace('EventLog.recentLines(',
                                                         'EventLog.noLines(')),
     '运行日志没接 EventLog'),
    ('运行快照查询被摘',
     lambda d: d.__setitem__('about', d['about'].replace('EventLog.runtimeStateLine(c)',
                                                         'EventLog.noState(c)')),
     '运行日志没接 EventLog'),
    ('RUNTIME_STATE 被摘',
     lambda d: d.__setitem__('log', d['log'].replace('log(Kind.AUDIT, "RUNTIME_STATE"',
                                                     'log(Kind.AUDIT, "NOTHING"')),
     '日志引擎缺运行时状态接口'),
    ('logRuntimeState 被摘',
     lambda d: d.__setitem__('log', d['log'].replace('fun logRuntimeState(c: Context)',
                                                     'fun noRuntimeState(c: Context)')),
     '日志引擎缺运行时状态接口'),
    ('运行时状态塞书名原文',
     lambda d: d.__setitem__('log', d['log'].replace(
         'append(" · 书架=")', 'append(t.title).append(" · 书架=")')),
     '运行时状态混进了用户原文'),
    ('运行时状态漏制作态',
     lambda d: d.__setitem__('log', d['log'].replace('Producer.state.value',
                                                     'noProducerState')),
     '运行时状态漏了关键状态'),
    ('运行日志自己读 changelog',
     lambda d: d.__setitem__('about', d['about'] + '\n// c.assets.open("changelog.txt")\n'),
     '随包流水账读取点异常'),
    ('唯一一层滚动被改',
     lambda d: d.__setitem__('about', d['about'].replace(
         'verticalScroll(rememberScrollState())', 'noVerticalScroll()')),
     '关于页唯一一层滚动被改'),
    ('24h 口径被削',
     lambda d: d.__setitem__('log', d['log'].replace('RETENTION_MS', 'NO_RETENTION')),
     '日志引擎原有口径被削'),
    ('CI 漏挂',
     lambda d: d.__setitem__('ci', d['ci'].replace('python3 scripts/r427_verify.py', '')),
     'CI 漏挂'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r427_verify.py"', '')),
     '现行清单漏登记'),
    ('CHANGELOG 删本版段',
     lambda d: d.__setitem__('changelog', d['changelog'].replace(
         '## [' + d['ver'].strip() + ']', '## [9.9.9]')),
     'CHANGELOG 缺本版段'),
    ('STATUS 删日志口径',
     lambda d: d.__setitem__('status', d['status'].replace('运行日志', '旧日志')),
     'STATUS 没写日志归位口径'),
    ('版本串没对齐',
     lambda d: d.__setitem__('status', d['status'].replace(d['ver'].strip(), '9.9.9')),
     '版本串没对齐'),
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
    print('R427 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R427 FAIL %d 项' % len(e))
        return 1
    print('R427 PASS · 日志归运行时状态 / 流水账降为更新记录 / 24h 与隐私守恒')
    return 0


if __name__ == '__main__':
    sys.exit(main())
