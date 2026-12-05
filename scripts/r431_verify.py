#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R431 · 页面同步 CI 只读校验守门。

R411 建的 sync_pages.py 一直只有「手动跑同步」和「--check 只打印」两种形态，
STATUS 欠账里明写「CI 里挂 --check 只读校验仍排在下轮」。这轮收口：
  · 新增 --check --offline：不联网、不需要 GH_PAT，用 contracts/ 里手写固化的
    三处内容指纹校验「真值源改了但没同步」；静态阶段每次 push 都跑；
  · --check 有差异必须非零退出，挂上去才拦得住；
  · 发版后另挂带 GH_PAT 的联网 --check，真查线上三处 Pages；两步都只读不写。

本脚本只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
"""
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FILES = {
    'sync': ROOT / 'scripts/sync_pages.py',
    'snap': ROOT / 'contracts/pages_sync_baseline.json',
    'index': ROOT / 'docs/pages/index.html',
    'relay': ROOT / 'docs/pages/relay.html',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
}

PAGES_HOME = 'https://zjh1934.github.io/ting-ben-apk/'
PRIVATE_BACKUP_NOTE = (
    '<p class="note">本页是私有仓内的备份，实际入口在 '
    '<a href="' + PAGES_HOME + 'relay.html">项目 Pages 的提交页</a>；'
    '两边内容由 <code>sync_pages.py</code> 保持一致。</p>'
)


def private_variant(relay):
    """与 sync_pages.private_variant 同构；守门自己算，不 import 被守对象。"""
    out = relay.replace(
        '<p class="note"><a href="index.html">← 听本首页</a> · 这一页才提交文字</p>',
        '<p class="note"><a href="' + PAGES_HOME + '">← 听本首页（项目 Pages）</a>'
        ' · 这一页才提交文字</p>', 1)
    return out.replace('<body>', '<body>\n' + PRIVATE_BACKUP_NOTE, 1)


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def local_targets(s):
    return {
        'ting-ben-apk/docs/index.html': s['index'],
        'ting-ben-apk/docs/relay.html': s['relay'],
        'tingben-relay/docs/index.html': private_variant(s['relay']),
    }


def check(s):
    e = []
    sync, ci = s['sync'], s['ci']

    # ① 指纹快照与三处真值源逐字节对拍
    try:
        snap = json.loads(s['snap'])
        targets = snap.get('targets', {})
    except (ValueError, TypeError):
        e.append('指纹快照不可读')
        snap, targets = {}, {}
    local = local_targets(s)
    if set(targets) != set(local):
        e.append('快照目标清单不是三处托管位置')
    for name, want in local.items():
        rec = targets.get(name)
        if not isinstance(rec, dict):
            continue
        raw = want.encode('utf-8')
        h = hashlib.sha256(raw).hexdigest()
        if rec.get('sha256') != h or rec.get('bytes') != len(raw):
            e.append('真值源与快照不一致（改了没同步）: ' + name)
    if not snap.get('version'):
        e.append('指纹快照缺版本标记')

    # ② 同步脚本：离线模式 / 严格退出码 / 原有 R404 口径不削
    for tok in ('SNAPSHOT', 'def local_targets()', 'def offline_check()',
                'if check and changed:', 'payload["sha"] = sha', 'sys.exit(main())',
                'PRIVATE_BACKUP_NOTE', 'def private_variant('):
        if tok not in sync:
            e.append('sync_pages 缺 R431 判据: ' + tok)
    # 离线分支必须存在，且必须排在令牌检查前面（无凭据的静态 CI 不能卡死）
    off_pos, tok_pos = sync.find('"--offline" in sys.argv'), sync.find('if not T:')
    if off_pos < 0 or tok_pos < 0 or off_pos > tok_pos:
        e.append('离线模式缺失或排在令牌检查后面（无凭据 CI 会卡死）')
    if 'return 1' not in sync.split('if check and changed:', 1)[-1][:200]:
        e.append('--check 有差异没有非零退出')

    # ③ CI：离线静态校验 + 正反向守门 + 发版后联网复核，四步齐全
    if not re.search(r'run: python3 scripts/sync_pages\.py --check --offline\s*$', ci, re.M):
        e.append('CI 漏挂离线只读校验')
    if not re.search(r'run: python3 scripts/sync_pages\.py --check\s*$', ci, re.M):
        e.append('CI 漏挂发版后联网只读复核')
    if not re.search(r'run: python3 scripts/r431_verify\.py\s*$', ci, re.M):
        e.append('CI 漏挂 r431 正向')
    if 'python3 scripts/r431_verify.py --selftest' not in ci:
        e.append('CI 漏挂 r431 反向')

    # ④ 清单与文档口径
    if '"r431_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r431')
    if 'R431' not in s['status'] or '--check --offline' not in s['status']:
        e.append('STATUS 没写 R431 页面同步口径')
    # 表格行与页面段两处都要写明快照，只改一处不算同步（R429 同名锚的教训）
    if 'R431' not in s['map'] or s['map'].count('pages_sync_baseline.json') < 2:
        e.append('工程文件地图没登记 R431 快照与校验')
    if s['index'] == s['relay']:
        e.append('Pages 两页又变成同一份（R392 分工被抹掉）')

    return e


BAD = [
    ('快照被删',
     lambda d: d.__setitem__('snap', ''), '快照'),
    ('快照哈希被改',
     lambda d: d.__setitem__('snap', d['snap'].replace('b5b85ac8', '00000000', 1)),
     '真值源与快照不一致'),
    ('快照少一处目标',
     lambda d: d.__setitem__('snap', json.dumps(
         {'version': 'R431', 'targets': {k: v for k, v in
          json.loads(d['snap'])['targets'].items()
          if k != 'tingben-relay/docs/index.html'}}, ensure_ascii=False)),
     '快照目标清单'),
    ('真值源首页被改',
     lambda d: d.__setitem__('index', d['index'] + '\n<!-- drift -->\n'),
     '真值源与快照不一致'),
    ('真值源调用页被改',
     lambda d: d.__setitem__('relay', d['relay'] + '\n<!-- drift -->\n'),
     '真值源与快照不一致'),
    ('离线模式被摘',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         'if "--offline" in sys.argv:', 'if False:', 1)),
     '离线模式缺失或排在令牌检查后面'),
    ('有差异仍返回 0',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         'if check and changed:', 'if False and check and changed:', 1)),
     'sync_pages 缺 R431 判据'),
    ('非零退出被摘',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         '        return 1\n    return 0', '        pass\n    return 0', 1)),
     '有差异没有非零退出'),
    ('同步丢 sha（R404 回潮）',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         'payload["sha"] = sha', 'pass  # no sha', 1)),
     'sync_pages 缺 R431 判据'),
    ('私有备份说明被摘',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         'PRIVATE_BACKUP_NOTE', 'NO_BACKUP_NOTE')),
     'sync_pages 缺 R431 判据'),
    ('退出码没传出去',
     lambda d: d.__setitem__('sync', d['sync'].replace(
         'sys.exit(main())', 'main()', 1)),
     'sync_pages 缺 R431 判据'),
    ('CI 离线校验被摘',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/sync_pages.py --check --offline', 'run: echo skip', 1)),
     'CI 漏挂离线只读校验'),
    ('CI 联网复核被摘',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/sync_pages.py --check\n', 'run: echo skip\n', 1)),
     'CI 漏挂发版后联网只读复核'),
    ('CI 漏挂正向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/r431_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂 r431 正向'),
    ('CI 漏挂反向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'python3 scripts/r431_verify.py --selftest',
         'python3 scripts/r431_verify.py', 1)),
     'CI 漏挂 r431 反向'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r431_verify.py"', '', 1)),
     '现行清单漏登记'),
    ('STATUS 删口径',
     lambda d: d.__setitem__('status', d['status'].replace('R431', 'R000')),
     'STATUS'),
    ('地图删快照登记',
     lambda d: d.__setitem__('map', d['map'].replace('pages_sync_baseline.json', '')),
     '工程文件地图'),
    ('两页又变一样',
     lambda d: d.__setitem__('relay', d['index']),
     'Pages 两页'),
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
    print('R431 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R431 FAIL %d 项' % len(e))
        return 1
    print('R431 PASS · 离线快照 / 严格退出码 / 联网复核 / CI 挂载与清单守住')
    return 0


if __name__ == '__main__':
    sys.exit(main())
