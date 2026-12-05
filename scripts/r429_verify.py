#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R429 · 仓库卫生守门：旧仓同步件归档 / 空守条目清零 / 负空间不回潮。

R393 脚本审计留下的两条尾巴，这轮一起收口：
  · `scripts/sync_remote.py` 推的是早已不存在的旧仓 tingben-android，
    是真「时文件」。按工程文件地图的归档约定移到 `dev/sync_remote_归档.py`，
    字节不动、保留史实；dev/ 在 curation_exclude 与 exclude_dirs 里，不进认知。
    `check_docs.py` 的 CI 依赖补集同步去掉它。
  · `r40` / `r46` 的守恒清单里列着一份早已删除的提示词资产，全靠
    `.exists()` 静默过滤 —— 看着像在守，其实什么都没守。两条空条目清掉，
    列表只留真实存在的文件，逐字节守恒的判据一条没放宽。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
ARCHIVED = ROOT / 'dev' / 'sync_remote_归档.py'
OLD_SCRIPT = ROOT / 'scripts' / 'sync_remote.py'

FILES = {
    'chk': ROOT / 'scripts/check_docs.py',
    'r40': ROOT / 'scripts/r40_verify.py',
    'r46': ROOT / 'scripts/r46_verify.py',
    'map': ROOT / '工程文件地图.md',
    'status': ROOT / 'STATUS.md',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'cfg': ROOT / '.aoci/config.json',
}

# 归档件必须留着的史实：旧仓名、Git Trees API 做法、本地独占与删除清单
HISTORY = ('tingben-android', 'Git Trees API', 'LOCAL_ONLY', 'DELETE_PATHS')


def sources():
    s = {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
         for k, p in FILES.items()}
    s['arch'] = ARCHIVED.read_text(encoding='utf-8', errors='replace') if ARCHIVED.exists() else ''
    s['sync_present'] = OLD_SCRIPT.exists()
    return s


def list_block(t, name):
    """取 `NAME = [ ... ]` 首个列表块；注释写在块外，不参与判据。"""
    m = re.search(r'\b' + name + r'\s*=\s*\[(.*?)\]', t, re.S)
    return m.group(1) if m else None


def deps_block(t):
    m = re.search(r'deps\s*\|=\s*\{(.*?)\}', t, re.S)
    return m.group(1) if m else None


def check(s):
    e = []

    # ① 旧仓同步件：离场 + 归档 + 史实完整
    if s.get('sync_present'):
        e.append('旧仓同步件回潮到 scripts/（应留在 dev/ 归档区）')
    if not s['arch']:
        e.append('归档件缺失：dev/sync_remote_归档.py')
    else:
        for tok in HISTORY:
            if tok not in s['arch']:
                e.append('归档件史实被削: ' + tok)

    # ② check_docs 的 CI 依赖补集不再登记归档件
    blk = deps_block(s['chk'])
    if blk is None:
        e.append('check_docs 的 CI 依赖补集块缺失')
    elif 'sync_remote.py' in blk:
        e.append('CI 依赖补集仍登记已归档的旧仓同步件')

    # ③ r40 / r46 守恒清单：空守条目清零，列表本身不能丢
    for key, name in (('r40', 'CONSERVE'), ('r46', 'KEEP')):
        blk = list_block(s[key], name)
        if blk is None:
            e.append('%s 守恒清单块缺失' % name)
            continue
        # 锚点防「块被换成列表推导式」这类偷换：真清单里必有这个不变文件
        if 'app/build.gradle.kts' not in blk:
            e.append('%s 守恒清单块缺失或不完整' % name)
        if 'prompt_zh.txt' in blk:
            e.append('%s 仍有空守条目（已删文件靠 .exists() 过滤）' % name)

    # ④ 负空间规则仍在：旧路径不许重新进认知
    if '"scripts/sync_remote.py"' not in s['cfg']:
        e.append('旧仓同步件的负空间 exclude 规则被摘')

    # ⑤ 文档口径
    # 审计结论段 + 归档清单段都要写明位置，只改一处不算同步
    if 'R429' not in s['map'] or s['map'].count('dev/sync_remote_归档.py') < 2:
        e.append('工程文件地图没登记 R429 的归档位置')
    if 'R429' not in s['status'] or '已归档' not in s['status']:
        e.append('STATUS 没写 R429 归档口径')

    # ⑥ 挂进 CI 正反向与现行清单
    if not re.search(r'run: python3 scripts/r429_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r429')
    if 'python3 scripts/r429_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r429')
    if '"r429_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r429')

    return e


BAD = [
    ('旧件回潮 scripts/',
     lambda d: d.__setitem__('sync_present', True), '回潮'),
    ('归档件被删',
     lambda d: d.__setitem__('arch', ''), '归档件缺失'),
    ('归档件旧仓名被洗掉',
     lambda d: d.__setitem__('arch', d['arch'].replace('tingben-android', 'tingben')),
     '史实被削'),
    ('归档件独占清单被摘',
     lambda d: d.__setitem__('arch', d['arch'].replace('LOCAL_ONLY', 'GONE_FLAG')),
     '史实被削'),
    ('CI 依赖补集登记回旧件',
     lambda d: d.__setitem__('chk', d['chk'].replace(
         "'check_docs.py', 'retired_pages.py'}",
         "'check_docs.py', 'sync_remote.py', 'retired_pages.py'}")),
     'CI 依赖补集'),
    ('r40 空守条目回潮',
     lambda d: d.__setitem__('r40', d['r40'].replace(
         'CONSERVE = [\n', 'CONSERVE = [\n    "app/src/main/assets/prompt_zh.txt",\n', 1)),
     '空守条目'),
    ('r46 空守条目回潮',
     lambda d: d.__setitem__('r46', d['r46'].replace(
         'KEEP = [\n', 'KEEP = [\n    "app/src/main/assets/prompt_zh.txt",\n', 1)),
     '空守条目'),
    ('r40 守恒清单整块被摘',
     lambda d: d.__setitem__('r40', d['r40'].replace('CONSERVE = [', 'CONSERVE_GONE = [', 1)),
     '守恒清单块缺失'),
    ('r46 守恒清单整块被摘',
     lambda d: d.__setitem__('r46', d['r46'].replace('KEEP = [', 'KEEP_GONE = [')),
     '守恒清单块缺失'),
    ('负空间规则被摘',
     lambda d: d.__setitem__('cfg', d['cfg'].replace(
         '"scripts/sync_remote.py"', '"scripts/gone.py"', 1)),
     '负空间'),
    ('地图归档位置被改掉',
     lambda d: d.__setitem__('map', d['map'].replace(
         'dev/sync_remote_归档.py', 'dev/旧同步件.py', 1)),
     '工程文件地图'),
    ('STATUS 删 R429 口径',
     lambda d: d.__setitem__('status', d['status'].replace('R429', 'R000')),
     'STATUS'),
    ('CI 漏挂正向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/r429_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂正向'),
    ('CI 漏挂反向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'python3 scripts/r429_verify.py --selftest',
         'python3 scripts/r429_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r429_verify.py"', '', 1)),
     '现行清单'),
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
    print('R429 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R429 FAIL %d 项' % len(e))
        return 1
    print('R429 PASS · 旧仓同步件已归档 / 空守条目清零 / 负空间与 CI 挂载守住')
    return 0


if __name__ == '__main__':
    sys.exit(main())
