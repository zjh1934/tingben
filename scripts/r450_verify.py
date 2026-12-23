#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R450 · 维护轮守门：项目文件（认知索引）与 GitHub 页面（订阅源 / Release）同轮收口。

用户 2026-12-12 原话：「把听本这个项目捡起来，把这个项目，把听本的项目
文件和这个 GitHub 页面维护了」。1.1.85 发版后做了一轮线上/本地真值盘点：
线上 main 与本地 12 份项目文件逐字一致、`sync_pages.py --check` 三处 0 差异、
Pages 构建状态 built、Release 与订阅源都指向 1.1.85、APK 19,557,219 字节
同字节 —— 这些是「不用改」的证据，不是「改了」的证据。顺着盘点查到三处
真缺口：

**① 认知索引停在 r417**（项目文件维护的真欠账）
  `aoci.code.txt` 的 scripts 段最后一条守门 Entry 是 `r417_verify.py`，
  66 条守门 Entry 最大编号 417；而 r135 现行清单里 r431 / r432 / r433 /
  r434 / r436 / r437 / r438_diag / r440 / r441 / r443 / r444 / r446 /
  r447 / r449 共 14 个守门都早已挂 CI 正反向，索引却一条没登记。
  `aoci_check` 的覆盖率以「地图现有 Entry」为准（want = indexed），所以这
  个缺口**永远不会自己变红**——正好是「维护轮」该干的活：补 14 条 F/R/A/S
  Entry + 本脚本自己一条，刷新官方基线，不删历史、不放宽配额。

**② 订阅源 content 是纯文本却塞了 Markdown**（GitHub 页面/订阅源维护）
  线上 `updates.atom`（1.1.85）实证：`<content type="text">` 里出现
  `**先说好消息**`、`` `RESUME_TARGET 差=0` ``、`- **点…**` 列表符。
  `publish_apk.py` 的 `note_text()` 从 CHANGELOG 本版段取前 10 行只跳
  `###` 行、做 XML 转义，Markdown 标记原样留给订阅阅读器。修法：加
  `plain_note_line()` 洗掉标题符 / 列表符 / 粗体 / 反引号 / 链接括号，
  文案内容、10 行 / 600 字口径、`<content type="text">` 结构一字不动。

**③ Release 页两个平级 h3**（GitHub 页面维护）
  `release_notes.py` 模板写 `### 本版更新`，CHANGELOG 本版段自带
  `### R449 …`，线上 v1.1.85 Release 正文就成了两个同级标题、层级压平。
  模板升一级 `## 本版更新`，小节自然挂在下面；升级/下载/三条直链零改动。

**能力边界**：本脚本纯内存复刻「Markdown 标记清洗」与「索引覆盖对账」，
不是 GitHub API / Atom 阅读器 / Release 渲染器；订阅源真变干净、Release
层级真好看要等 1.1.86 发版后拉线上 atom 与 Release body 复核。沙盒无
Android SDK，静态绿 != 编译过。

**没动（盘点证据足够，别硬找）**：Pages 两页 0 差异不重写；分发仓 README
不写死版本号（设计如此）；仓库 topics / homepage 不构成缺陷；Pages 站点
在沙盒出口 403 是网络限制，API 查 `status=built` 与源 `/docs` 均正常。

用法：python3 scripts/r450_verify.py [--selftest]
"""
import html
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'publish': ROOT / 'scripts/publish_apk.py',
    'notes': ROOT / 'scripts/release_notes.py',
    'aoci': ROOT / 'aoci.code.txt',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'roadmap': ROOT / 'ROADMAP.md',
    'readme': ROOT / 'README.md',
    'changelog': ROOT / 'CHANGELOG.md',
    'map': ROOT / '工程文件地图.md',
    'guide': ROOT / 'docs/使用指南.md',
    'fixlist': ROOT / 'docs/修复清单_按优先级.md',
    'index': ROOT / 'docs/pages/index.html',
    'version': ROOT / 'version.txt',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# 盘点实证：索引停在 r417，之后 14 个守门早已挂 CI 却没进索引；本轮 + 自己一条。
NEW_GUARDS = [
    'r431_verify.py', 'r432_verify.py', 'r433_verify.py', 'r434_verify.py',
    'r436_verify.py', 'r437_verify.py', 'r438_diag_verify.py', 'r440_verify.py',
    'r441_verify.py', 'r443_verify.py', 'r444_verify.py', 'r446_verify.py',
    'r447_verify.py', 'r449_verify.py', 'r450_verify.py',
]
OLD_MAX = 417

# 线上 1.1.85 updates.atom 的 content 片段（只留标记符号，不落正文/书名）
EVIDENCE = {
    'atom_ver': '1.1.85',
    'dirty': ('**先说好消息**：四种权重都齐（模型缺件 `[]`）、'
              '`RESUME_TARGET 差=0` 粗精口径一致'),
    'clean': ('先说好消息：四种权重都齐（模型缺件 []）、'
              'RESUME_TARGET 差=0 粗精口径一致'),
    'list_dirty': '- **点「继续制作」**：日志说从第 291 段开始',
    'list_clean': '点「继续制作」：日志说从第 291 段开始',
    'link_dirty': '完整记录：[CHANGELOG.md](https://github.com/x/y)',
    'link_clean': '完整记录：CHANGELOG.md',
    'atom_bytes': 19557219,
    'pages_diff': 0,
}


def clean_line(line):
    """纯内存复刻 publish_apk.plain_note_line：洗成 type="text" 能读的纯文本。"""
    s = line.strip()
    if not s or s.startswith('###'):
        return ''
    s = re.sub(r'^#{1,6}\s*', '', s)
    s = re.sub(r'^[-*+]\s+', '', s)
    s = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', s)
    s = s.replace('**', '').replace('`', '')
    return s.strip()


def note_text(sec, wash=True):
    """复刻 note_text 的取行 / 10 行 / 600 字 / 转义口径。"""
    lines = [x for x in ((clean_line(l) if wash else l.strip()) for l in sec.splitlines()) if x]
    if not wash:
        lines = [x for x in lines if not x.startswith('###')]
    return html.escape('\n'.join(lines[:10])[:600])


def indexed_guards(text):
    """从认知索引里抽所有守门 Entry 名与最大编号。"""
    names = re.findall(r'^(r\d+(?:_diag)?_verify\.py)\[', text, re.M)
    nums = [int(re.search(r'r(\d+)', n).group(1)) for n in names]
    return names, (max(nums) if nums else 0)


def logic_cases(s):
    bad = []
    # ① 线上脏片段必须洗成证据里的纯文本，且 XML 转义仍生效
    if clean_line(EVIDENCE['dirty']) != EVIDENCE['clean']:
        bad.append('订阅源粗体/反引号没洗干净')
    if clean_line(EVIDENCE['list_dirty']) != EVIDENCE['list_clean']:
        bad.append('订阅源列表符/粗体没洗干净')
    if clean_line(EVIDENCE['link_dirty']) != EVIDENCE['link_clean']:
        bad.append('订阅源链接括号没洗干净')
    if clean_line('### R449 · 小节') != '' or clean_line('   ') != '':
        bad.append('### 小节与空行该被跳过')
    if clean_line('# 一级') != '一级' or clean_line('* 星号列表') != '星号列表':
        bad.append('标题符/其它列表符没洗')
    # 旧口径（只跳 ###、不洗符号）必须还留着星号，证明「复刻反了」
    if '**' not in note_text(EVIDENCE['dirty'], wash=False):
        bad.append('旧口径复刻错了：本来就该留 Markdown 标记')
    if '**' in note_text(EVIDENCE['dirty'], wash=True) or '`' in note_text(EVIDENCE['dirty'], wash=True):
        bad.append('新口径仍把 Markdown 标记写进 content')
    # ② 转义与长度口径不变
    esc = note_text('a <b> & "c" ' + EVIDENCE['dirty'])
    if '&lt;b&gt;' not in esc or '&amp;' not in esc:
        bad.append('XML 转义被削（R408 口径）')
    long_sec = '\n'.join(['第 %d 行正文内容' % i for i in range(30)])
    if len(note_text(long_sec)) > 600:
        bad.append('600 字上限被削')
    if note_text(long_sec).count('第 ') != 10:
        bad.append('前 10 行口径被改')
    # ③ 索引对账：旧索引最大 417 且不含新守门；新索引必须 15 条全在
    names, mx = indexed_guards(s['aoci'])
    if mx < 450:
        bad.append('认知索引守门编号没追到 450')
    for g in NEW_GUARDS:
        if g not in names:
            bad.append('索引漏登记 ' + g)
    # 老 Entry 不许被顺手删
    if 'r417_verify.py' not in names or 'r416_verify.py' not in names:
        bad.append('历史守门 Entry 被删')
    return bad


def check(s):
    e = []
    pub, nt, aoci = s['publish'], s['notes'], s['aoci']

    # ① 订阅源纯文本正空间
    for tok in ('def plain_note_line(line):',
                're.sub(r"^#{1,6}\\s*", "", s)',
                're.sub(r"^[-*+]\\s+", "", s)',
                're.sub(r"\\[([^\\]]+)\\]\\([^)]+\\)", r"\\1", s)',
                's.replace("**", "").replace("`", "")',
                'lines = [x for x in (plain_note_line(l) for l in sec.splitlines()) if x]',
                'html.escape("\\n".join(lines[:10])[:600])',
                '<content type="text">%s</content>',
                'R450 · 1.1.85 线上 updates.atom 实证'):
        if tok not in pub:
            e.append('订阅源纯文本口径被削: ' + tok[:60])
    if 'plain_note_line' not in pub.split('def note_text():')[-1] and 'plain_note_line' not in pub:
        e.append('note_text 没接上清洗函数')

    # ② Release 说明层级
    if 'print("## 本版更新")' not in nt:
        e.append('Release 本版更新没升 h2')
    if 'print("### 本版更新")' in nt:
        e.append('旧平级 h3 回潮')
    for tok in ('print("### 升级")', 'print("### 下载")',
                'tingben-v" + v + ".apk',
                'https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/app-debug.apk'):
        if tok not in nt:
            e.append('Release 说明其余口径被改: ' + tok[:58])

    # ③ 认知索引覆盖（14 个历史缺口 + 本脚本自己）
    _, mx = indexed_guards(aoci)
    if mx < 450:
        e.append('认知索引守门编号没追到 450')
    for g in NEW_GUARDS:
        if not re.search(r'^%s\[' % re.escape(g), aoci, re.M):
            e.append('认知索引漏登记 ' + g)
    if 'R450' not in aoci:
        e.append('认知卷头没登记 R450')
    # 老 Entry 一条不许少
    for g in ('r416_verify.py', 'r417_verify.py', 'r408_verify.py'):
        if not re.search(r'^%s\[' % g, aoci, re.M):
            e.append('历史守门 Entry 被删: ' + g)
    # 页面同步的真值源不许被本轮改坏
    if '一致  ting-ben-apk' in aoci:
        e.append('把核对输出写进认知索引了')
    for tok in ('docs/pages/index.html', 'R431'):
        if tok not in aoci:
            e.append('认知索引页面口径被削: ' + tok)

    # ④ 本脚本自身口径与能力边界
    for tok in ('def clean_line(line):', 'def note_text(sec, wash=True):',
                'def indexed_guards(text):', 'def logic_cases(s):',
                'def probe_self(text):', 'NEW_GUARDS = [',
                "'**先说好消息**'", "'list_dirty':",
                '不是 GitHub API / Atom 阅读器 / Release 渲染器'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:58])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in logic_cases(s))

    # ⑤ CI / 现行清单 / 文档 / 版本
    if not re.search(r'run: python3 scripts/r450_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r450')
    if 'python3 scripts/r450_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r450')
    if '"r450_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r450')
    # 写死当前版本会让下一轮恒红，语义是「不许低于本轮」，降回去照样拦。
    try:
        _v = tuple(int(x) for x in s['version'].strip().split('.'))
    except ValueError:
        _v = (0, 0, 0)
    if _v < (1, 1, 86):
        e.append('版本真值低于本轮 1.1.86')
    for k in ('status', 'roadmap', 'readme', 'changelog', 'map', 'guide', 'fixlist'):
        if 'R450' not in s[k]:
            e.append(k + ' 没登记 R450')
    # R459 等值迁移：真机基线按第五份日志更新到 1.1.93；「不许借本轮偷改基线」判据不放宽
    for k in ('status', 'roadmap'):
        if '用户真机基线 `1.1.93`' not in s[k]:
            e.append(k + ' 真机基线被改（本轮没有新日志）')
    return e


def probe_self(text):
    ns = {'__name__': 'r450_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r450_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    cl, nt_, ig = ns.get('clean_line'), ns.get('note_text'), ns.get('indexed_guards')
    lc = ns.get('logic_cases')
    if any(x is None for x in (cl, nt_, ig, lc)):
        return ['复刻行为探针: clean_line/note_text/indexed_guards/logic_cases 被摘']
    if cl(EVIDENCE['dirty']) != EVIDENCE['clean']:
        bad.append('复刻行为探针: 线上脏片段没洗干净')
    if '**' in nt_(EVIDENCE['dirty']):
        bad.append('复刻行为探针: 新口径仍带 Markdown')
    if '**' not in nt_(EVIDENCE['dirty'], wash=False):
        bad.append('复刻行为探针: 旧口径不该已洗')
    if ig('r417_verify.py[OV9M]: F:x\n')[1] != 417:
        bad.append('复刻行为探针: 索引编号抽取错了')
    try:
        if not lc({'aoci': ''}):
            bad.append('复刻行为探针: 注入空索引后逻辑用例仍恒绿')
    except Exception as ex:
        bad.append('复刻行为探针: logic_cases 抛 %s' % type(ex).__name__)
    return bad


BAD = [
    ('清洗函数被摘', lambda d: d.__setitem__('publish', d['publish'].replace(
        'def plain_note_line(line):', 'def gone():', 1)), '订阅源纯文本口径被削'),
    ('粗体/反引号不洗', lambda d: d.__setitem__('publish', d['publish'].replace(
        's.replace("**", "").replace("`", "")', '', 1)), '订阅源纯文本口径被削'),
    ('列表符不洗', lambda d: d.__setitem__('publish', d['publish'].replace(
        're.sub(r"^[-*+]\\s+", "", s)', '', 1)), '订阅源纯文本口径被削'),
    ('链接括号不洗', lambda d: d.__setitem__('publish', d['publish'].replace(
        're.sub(r"\\[([^\\]]+)\\]\\([^)]+\\)", r"\\1", s)', '', 1)), '订阅源纯文本口径被削'),
    ('note_text 不接清洗', lambda d: d.__setitem__('publish', d['publish'].replace(
        'lines = [x for x in (plain_note_line(l) for l in sec.splitlines()) if x]',
        'lines = [l.strip() for l in sec.splitlines() if l.strip()]', 1)),
     '订阅源纯文本口径被削'),
    ('600 字上限被摘', lambda d: d.__setitem__('publish', d['publish'].replace(
        'html.escape("\\n".join(lines[:10])[:600])', 'html.escape("\\n".join(lines))', 1)),
     '订阅源纯文本口径被削'),
    ('atom content 结构被摘', lambda d: d.__setitem__('publish', d['publish'].replace(
        '<content type="text">%s</content>', '', 1)), '订阅源纯文本口径被削'),
    ('Release 层级改回 h3', lambda d: d.__setitem__('notes', d['notes'].replace(
        'print("## 本版更新")', 'print("### 本版更新")', 1)), '旧平级 h3 回潮'),
    ('Release 下载段被摘', lambda d: d.__setitem__('notes', d['notes'].replace(
        'print("### 下载")', '', 1)), 'Release 说明其余口径被改'),
    ('索引删 r431 Entry', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r431_verify.py[', 'gone431.py[', 1)), '认知索引漏登记'),
    ('索引删 r440 Entry', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r440_verify.py[', 'gone440.py[', 1)), '认知索引漏登记'),
    ('索引删 r449 Entry', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r449_verify.py[', 'gone449.py[', 1)), '认知索引漏登记'),
    ('索引删本脚本 Entry', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r450_verify.py[', 'gone450.py[', 1)), '认知索引漏登记'),
    ('索引删历史 r417', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'r417_verify.py[', 'gone417.py[', 1)), '历史守门 Entry 被删'),
    ('卷头 R450 登记被删', lambda d: d.__setitem__('aoci', d['aoci'].replace(
        'R450', 'R000')), '认知卷头没登记 R450'),
    ('复刻清洗被改成不洗', lambda d: d.__setitem__('self', d['self'].replace(
        "s = s.replace('**', '').replace('`', '')", '', 1)), '复刻行为探针'),
    ('复刻旧口径被改', lambda d: d.__setitem__('self', d['self'].replace(
        "lines = [x for x in ((clean_line(l) if wash else l.strip()) for l in sec.splitlines()) if x]",
        "lines = [x for x in (clean_line(l) for l in sec.splitlines()) if x]")),
     '复刻行为探针'),
    ('复刻索引抽取被改', lambda d: d.__setitem__('self', d['self'].replace(
        "names = re.findall(r'^(r\\d+(?:_diag)?_verify\\.py)\\[', text, re.M)",
        "names = []")), '复刻行为探针'),
    ('证据脏片段被改', lambda d: d.__setitem__('self', d['self'].replace(
        "'**先说好消息**'", "'先说好消息'")), '复刻口径被改'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是 GitHub API / Atom 阅读器 / Release 渲染器', '已证明线上 atom 显示正常')),
     '复刻口径被改'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r450_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r450_verify.py --selftest', 'python3 scripts/r450_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r450_verify.py"', '', 1)), '现行清单'),
    ('版本号被改回', lambda d: d.__setitem__('version', '1.1.85\n'), '版本真值'),
    ('真机基线被偷改', lambda d: d.__setitem__('status', d['status'].replace(
        '用户真机基线 `1.1.93`', '用户真机基线 `1.1.86`', 1)), '真机基线被改'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R450', 'R000')), 'status'),
    ('ROADMAP 删登记', lambda d: d.__setitem__('roadmap', d['roadmap'].replace('R450', 'R000')), 'roadmap'),
    ('README 删登记', lambda d: d.__setitem__('readme', d['readme'].replace('R450', 'R000')), 'readme'),
    ('CHANGELOG 删登记', lambda d: d.__setitem__('changelog', d['changelog'].replace('R450', 'R000')), 'changelog'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R450', 'R000')), 'map'),
    ('使用指南删登记', lambda d: d.__setitem__('guide', d['guide'].replace('R450', 'R000')), 'guide'),
    ('修复清单删登记', lambda d: d.__setitem__('fixlist', d['fixlist'].replace('R450', 'R000')), 'fixlist'),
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
    print('R450 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R450 FAIL %d 项' % len(e))
        return 1
    print('R450 PASS · 认知索引补齐 14 个历史守门 + 本轮守门 / 订阅源 content 洗成纯文本 / '
          'Release 层级归位 / 页面与线上真值零改动 / 逻辑用例全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
