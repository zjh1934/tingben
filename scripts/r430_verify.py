#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R430 · 设置页信息架构 / 侧边抽屉层级守门。

依据研究员调研（Apple HIG、Android Developers Settings、AOSP 设置指南、
Material 3 抽屉、NN/g 渐进披露）落到本仓的硬判据：
  · 一级设置按用户任务分 4 组，每组 2–3 行，组名用名词短语，
    不许「设置分类 / 全部 / 其他设置 / 高级 / 常规设置」这类废话；
  · 层级锁死两级：首页只放入口行，子页里绝不再出现 SettingsEntry；
  · 九条入口与 settingsPageTitle 的九个分支一一对应，防孤儿 / 防漏页；
  · 抽屉只做导航层级：「书架」内容段与「全局」目的地段分开，
    设置是主目的地（带进级箭头），关于/版本是次要信息入口，抽屉内禁止开关；
  · 文档与 CI / 现行清单同步登记。

只读，不写回任何代码。--selftest 用反向注入证明每条判据都被真拦下。
沙盒无 Android SDK，静态绿 != 编译过；真编译由 rc / main 两次 CI 负责。
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'settings': APP / 'SettingsUi.kt',
    'chrome': APP / 'AppChrome.kt',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'ci': ROOT / '.github/workflows/ci.yml',
    'r135': ROOT / 'scripts/r135_verify.py',
}

GROUPS = ('听与显示', '制作与朗读', '文件与记录', '权限与排查')
ENTRIES = ('外观设置', '运行与通知', '制作设置', '语音网关', '跨网中继',
           '音频文件', '请求文本', '权限管理', '开发者工具')
BAD_GROUP_WORDS = ('设置分类', '"全部"', '其他设置', '常规设置', '"高级"', '更多设置')


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


def screen_block(t):
    """限定在 SettingsScreen 函数体内：文件更早的地方也有 `} else {`。"""
    a = t.find('internal fun SettingsScreen(')
    return t[a:] if a >= 0 else ''


def overview_block(t):
    """一级概览：page.isEmpty() 到 } else { 之间。"""
    s = screen_block(t)
    a = s.find('if (page.isEmpty()) {')
    b = s.find('} else {', a)
    return s[a:b] if a >= 0 and b > a else ''


def sub_block(t):
    """二级子页：与概览共用同一个 else 锚点（函数里还有别的 else）。"""
    s = screen_block(t)
    a = s.find('if (page.isEmpty()) {')
    b = s.find('} else {', a)
    return s[b:] if a >= 0 and b > a else ''


def check(s):
    e = []
    st, ch = s['settings'], s['chrome']
    ov, sub = overview_block(st), sub_block(st)

    # ① 一级分组：4 组、名词短语、无废话组名、单屏 ≤15 行
    if not ov:
        e.append('一级概览块缺失（首页/子页互斥结构被摘）')
    else:
        groups = re.findall(r'SettingsSection\("([^"]+)"', ov)
        if len(groups) != 4 or tuple(groups) != GROUPS:
            e.append('一级分组不是按任务的四组（听与显示→制作与朗读→文件与记录→权限与排查）')
        if len(groups) > 8:
            e.append('一级分组超过 8 组（一屏扫不过来）')
        # 只扫 SettingsSection 调用行，别把注释里引用旧组名的说明误判成回潮
        calls = re.findall(r'SettingsSection\([^\n]*', ov)
        for w in BAD_GROUP_WORDS:
            if any(w in c for c in calls):
                e.append('废话/技术兜底组名回潮: ' + w)
        entries = re.findall(r'SettingsEntry\(', ov)
        if len(entries) != 9:
            e.append('一级入口不是 9 条（能力守恒）')
        if len(entries) > 15:
            e.append('一级可见行超过 15 条（该收进子屏）')

    # ② 九入口 ↔ 九个子页标题一一对应（防孤儿 / 防漏页）
    ids = set(re.findall(r'onPageChange\("([a-z]+)"\)', st))
    titles = set(re.findall(r'"([a-z]+)"\s*->\s*"', st))
    if ids != titles or len(ids) != 9:
        e.append('入口 page id 与 settingsPageTitle 分支不一一对应')
    for name in ENTRIES:
        if name not in ov:
            e.append('一级入口被摘: ' + name)

    # ③ 两级封顶：子页里不许再出现入口行（出现即第三层）
    # 只认「SettingsEntry(UiIcon.」这种调用；文件末尾的函数定义是
    # internal fun SettingsEntry(icon: UiIcon, ...)，不算第三层。
    if 'SettingsEntry(UiIcon.' in sub:
        e.append('子页里出现 SettingsEntry（层级到第三级了）')
    if 'if (page.isEmpty()) {' not in st or '} else {' not in st:
        e.append('首页/子页互斥结构被摘')

    # ④ 抽屉：两段分组 / 主次入口 / 禁开关
    if 'internal fun AppDrawerSheet(' not in ch:
        e.append('抽屉函数被摘')
    if 'Text("书架", fontSize = 11.sp' not in ch or 'Text("全局", fontSize = 11.sp' not in ch:
        e.append('抽屉缺「书架 / 全局」两段分组标签')
    i_shelf = ch.find('Text("书架", fontSize = 11.sp')
    i_global = ch.find('Text("全局", fontSize = 11.sp')
    i_box = ch.find('Box(Modifier.weight(1f)) { content() }')
    if not (0 <= i_shelf < i_box < i_global):
        e.append('抽屉三段顺序错（分组标签没把书单夹在中间）')
    if 'Switch(' in ch:
        e.append('抽屉里塞了开关（抽屉只做导航，不做面板）')
    if '.clickable { onSettings() }' not in ch or 'Text("›", fontSize = 14.sp, color = primary)' not in ch:
        e.append('设置主目的地缺进级箭头或被摘')
    if 'contentDescription = "关于听本，版本 "' not in ch:
        e.append('关于/版本次要入口的读屏文案被摘')

    # ⑤ 文档与挂载
    if 'R430' not in s['status'] or '四组' not in s['status']:
        e.append('STATUS 没登记 R430 层级口径')
    if 'R430' not in s['map'] or '四组' not in s['map']:
        e.append('工程文件地图没登记 R430 层级口径')
    if not re.search(r'run: python3 scripts/r430_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r430')
    if 'python3 scripts/r430_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r430')
    if '"r430_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r430')

    return e


BAD = [
    ('退回单组九行大杂烩',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         'SettingsSection("听与显示", "主题 · 续跑 · 低电保护", collapsible = false) {',
         'SettingsSection("设置分类", "全部", collapsible = false) {', 1)),
     '一级分组不是按任务的四组'),
    ('废话组名回潮',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         '"权限与排查", "系统权限 · 诊断工具"', '"其他设置", "系统权限 · 诊断工具"', 1)),
     '废话/技术兜底组名回潮'),
    ('组数膨胀到 9 组',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         '        SettingsSection("权限与排查", "系统权限 · 诊断工具", collapsible = false) {',
         '        SettingsSection("权限与排查", "系统权限 · 诊断工具", collapsible = false) {\n'
         + '\n'.join('        SettingsSection("多余第%d组", "兜底", collapsible = false) { }' % i
                     for i in range(5)), 1)),
     '一级分组不是按任务的四组'),
    ('一条入口被摘',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         'SettingsEntry(UiIcon.M4A, "跨网中继", "GitHub 免费仓库 · 零付费 · 压缩音频回传") {\n                onPageChange("relay")\n            }\n', '', 1)),
     '一级入口不是 9 条'),
    ('孤儿 page id',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         'onPageChange("appearance")', 'onPageChange("ghost")', 1)),
     '入口 page id'),
    ('子页里冒出第三层入口',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         '        if (page == "gateway") {',
         '        SettingsEntry(UiIcon.PALETTE, "三级页", "不该有") { }\n        if (page == "gateway") {', 1)),
     '子页里出现 SettingsEntry'),
    ('首页/子页互斥被摘',
     lambda d: d.__setitem__('settings', d['settings'].replace(
         'if (page.isEmpty()) {', 'if (true) {', 1)),
     '一级概览块缺失'),
    ('抽屉书架分组被摘',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'Text("书架", fontSize = 11.sp', 'Text("", fontSize = 11.sp', 1)),
     '抽屉缺「书架 / 全局」'),
    ('抽屉全局分组被摘',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'Text("全局", fontSize = 11.sp', 'Text("", fontSize = 11.sp', 1)),
     '抽屉缺「书架 / 全局」'),
    ('抽屉三段顺序错',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'Box(Modifier.weight(1f)) { content() }', '', 1)),
     '抽屉三段顺序错'),
    ('抽屉塞开关',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'ModalDrawerSheet(', 'Switch(checked = false, onCheckedChange = { })\n    ModalDrawerSheet(', 1)),
     '抽屉里塞了开关'),
    ('设置主入口箭头被摘',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'Text("›", fontSize = 14.sp, color = primary)', '', 1)),
     '设置主目的地缺进级箭头'),
    ('关于读屏文案被摘',
     lambda d: d.__setitem__('chrome', d['chrome'].replace(
         'contentDescription = "关于听本，版本 "', 'contentDescription = ""', 1)),
     '关于/版本次要入口的读屏文案被摘'),
    ('STATUS 删 R430',
     lambda d: d.__setitem__('status', d['status'].replace('R430', 'R000')),
     'STATUS 没登记'),
    ('地图删 R430',
     lambda d: d.__setitem__('map', d['map'].replace('R430', 'R000')),
     '工程文件地图没登记'),
    ('CI 漏挂正向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'run: python3 scripts/r430_verify.py\n', 'run: echo skip\n', 1)),
     'CI 漏挂正向'),
    ('CI 漏挂反向',
     lambda d: d.__setitem__('ci', d['ci'].replace(
         'python3 scripts/r430_verify.py --selftest',
         'python3 scripts/r430_verify.py', 1)),
     'CI 漏挂反向'),
    ('现行清单漏登记',
     lambda d: d.__setitem__('r135', d['r135'].replace('"r430_verify.py"', '', 1)),
     '现行清单漏登记'),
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
    print('R430 反向注入 %d/%d 全拦' % (len(BAD) - len(failed), len(BAD)))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R430 FAIL %d 项' % len(e))
        return 1
    print('R430 PASS · 设置页四组按任务分层 / 两级封顶 / 抽屉书架-全局两段 / 主次入口分清')
    return 0


if __name__ == '__main__':
    sys.exit(main())
