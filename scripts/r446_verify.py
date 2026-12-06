#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R446 · 「一个底座三个模式 = 四个模型文件」四条链接收口 + 一键复制。

用户 2026-12-06 原话：「软件里只有三个链接，出下一个版本，把链接核对好用上，
加一个一键复制四个链接的按钮方便一次全贴进下载器下载，中间回车隔开」。

**核对了什么（证据分级，别把「文件名核实」说成「直链实测 200」）**：
- 【实证·上游】HF 官方 `Serveurperso/Qwen3-TTS-GGUF` 的 `tree/main` 文件列表里
  四个 Q8_0 文件都在：`qwen-tokenizer-12hz-Q8_0.gguf`(291 MB)、
  `qwen-talker-1.7b-base-Q8_0.gguf`(2.08 GB)、
  `qwen-talker-1.7b-customvoice-Q8_0.gguf`(2.04 GB)、
  `qwen-talker-1.7b-voicedesign-Q8_0.gguf`(2.04 GB)。
- 【实证·上游】底座文件页 LFS 指针 `sha256:1883beee…fd94` / `size 291150624`
  与 `contracts/model-manifest.json` 逐字一致；voicedesign / customvoice 各有
  独立文件页；上游 README 的 Quick start 也写明 talker + tokenizer 两个都下。
- 【实证·镜像规则】HF-Mirror 官方说明：把 `huggingface.co` 换成
  `hf-mirror.com`、`resolve/main/<文件名>` 路径原样保留即可。
- 【未实测】沙盒出口对两个域名 HEAD 一律 403，镜像站 robots 禁止抓取，
  所以这一轮**没有**端到端拿到直链 200；真机下载手感待回执。

**代码落地**：
  ① `ModelStore.kt` 新增顶层 `ModelLinks`：名单由 `TOKENIZER` +
     `Mode.values()` 生成，不另写四个常量，杜绝再漏成三条；两个域名 +
     `resolve/main` 一处收口，`allCn()` / `allHf()` 用 `\\n` 拼四条。
  ② `ModelUi.kt` 的 `cnUrl` / `hfUrl` 改从 `ModelLinks` 取；模型页新增一张
     「4 个模型文件 · 一次复制全部地址」卡片，主按钮复制四条国内地址、
     次按钮复制四条原仓备用，回车分隔，贴进下载器就是四行；
     详情弹层里的单条复制一个没删。
  ③ `r136_verify.py` 两个域名锚等值迁移为 `ModelLinks.cn/hf/allCn/allHf`
     调用锚，域名与契约的逐字对拍交给本脚本。

**能力边界**：纯内存复刻的是 URL 拼接口径、名单顺序与 `\n` 分隔，不是 Kotlin
运行时行为，也不是端到端下载验证；它证明判据不漏放、名单不会被削成三条。
--selftest 用源码注入 + 隔离 exec 行为探针证明判据不被同名锚顶替成假绿。
"""
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / 'app/src/main/java/com/tingben/app'

FILES = {
    'store': APP / 'core/ModelStore.kt',
    'ui': APP / 'ModelUi.kt',
    'manifest': ROOT / 'contracts/model-manifest.json',
    'baseline': ROOT / 'contracts/ui_function_baseline.json',
    'r136': ROOT / 'scripts/r136_verify.py',
    'r135': ROOT / 'scripts/r135_verify.py',
    'ci': ROOT / '.github/workflows/ci.yml',
    'status': ROOT / 'STATUS.md',
    'map': ROOT / '工程文件地图.md',
    'code': ROOT / 'aoci.code.txt',
    'readme': ROOT / 'README.md',
    'guide': ROOT / 'docs/使用指南.md',
    'self': pathlib.Path(__file__),
}


def sources():
    return {k: (p.read_text(encoding='utf-8', errors='replace') if p.exists() else '')
            for k, p in FILES.items()}


# 上游核对证据（只读，不作代码判据）
EVIDENCE = {
    'repo': 'Serveurperso/Qwen3-TTS-GGUF',
    'upstream_q8_files': (
        'qwen-tokenizer-12hz-Q8_0.gguf',
        'qwen-talker-1.7b-base-Q8_0.gguf',
        'qwen-talker-1.7b-customvoice-Q8_0.gguf',
        'qwen-talker-1.7b-voicedesign-Q8_0.gguf'),
    'tokenizer_lfs_sha': '1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94',
    'tokenizer_lfs_size': 291150624,
    'mirror_rule': 'huggingface.co → hf-mirror.com，resolve/main 路径原样保留',
    'head_result': '沙盒出口 403 / 镜像站 robots 禁止抓取，未实测直链 200',
}


REPO = EVIDENCE['repo']
CN_HOST = 'https://hf-mirror.com'
HF_HOST = 'https://huggingface.co'


def build_all(tokenizer, mode_files, repo=REPO, cn=CN_HOST, hf=HF_HOST):
    """复刻 ModelLinks.all：底座第一，之后按 Mode.values() 顺序。"""
    items = [('共用底座（12Hz）', tokenizer)]
    items += [('「模式」主文件', f) for f in mode_files]
    return [(label, f,
             '%s/%s/resolve/main/%s' % (cn, repo, f),
             '%s/%s/resolve/main/%s' % (hf, repo, f))
            for label, f in items]


def joined(items, which='cn'):
    """复刻 joinToString("\\n")：四条、回车分隔、末尾不补空行。"""
    idx = 2 if which == 'cn' else 3
    return '\n'.join(it[idx] for it in items)


def manifest_files(text):
    return [m['file'] for m in json.loads(text)['models']]


def kotlin_names(text):
    """从 ModelStore.kt 提取底座常量与 Mode 枚举的 file 字符串，顺序即枚举顺序。"""
    tok = re.search(r'const val TOKENIZER\s*=\s*"([^"]+)"', text)
    modes = re.findall(r'"(qwen-talker-[^"]+\.gguf)"\s*,\s*"[a-z]+"', text)
    return ([tok.group(1)] if tok else []) + modes


CASES = [
    ('四条 = 底座 + 三模式', 4, 1),
    ('国内四行、回车分隔', 4, 2),
    ('备用四行、回车分隔', 4, 3),
]


def run_cases(s=None):
    s = s if s is not None else sources()
    names = manifest_files(s['manifest'])
    kn = kotlin_names(s['store'])
    bad = []
    if len(names) != 4:
        bad.append('契约里应有 4 个模型文件，得 %d' % len(names))
    if kn != names:
        bad.append('Kotlin 名单与契约不一致: %s vs %s' % (kn, names))
    items = build_all(kn[0], kn[1:])
    if len(items) != 4:
        bad.append('一键复制应是 4 条，得 %d' % len(items))
    if s['store'].count('joinToString("\\n")') != 2:
        bad.append('allCn / allHf 必须各自用 \\n 分隔')
    if 'add(itemOf("共用底座（12Hz）", ModelStore.TOKENIZER))' not in s['store']:
        bad.append('名单里缺底座（会退回三条）')
    for which in ('cn', 'hf'):
        txt = joined(items, which)
        lines = txt.split('\n')
        if len(lines) != 4:
            bad.append('%s 应有 4 行，得 %d' % (which, len(lines)))
        if any(not x.strip() for x in lines):
            bad.append('%s 出现空行' % which)
        if txt.endswith('\n') or txt.startswith('\n'):
            bad.append('%s 首尾多了一个回车' % which)
        if len(set(lines)) != 4:
            bad.append('%s 有重复地址' % which)
        for f in kn:
            if sum(f in x for x in lines) != 1:
                bad.append('%s 里 %s 出现次数不对' % (which, f))
        for x in lines:
            if not x.startswith((CN_HOST, HF_HOST)) or '/resolve/main/' not in x:
                bad.append('%s 地址形态不对: %s' % (which, x[:60]))
    # 契约里的 8 条 URL 与复刻逐字一致
    models = json.loads(s['manifest'])['models']
    want = {}
    for m in models:
        want[m['file']] = set(m['links'])
    for it in items:
        if want.get(it[1]) != {it[2], it[3]}:
            bad.append('契约 links 与 ModelLinks 口径不一致: ' + it[1])
    # 上游实证自洽
    if set(names) != set(EVIDENCE['upstream_q8_files']):
        bad.append('证据常量：契约四个文件名与 HF tree/main 不一致')
    return bad


def probe_self(text):
    ns = {'__name__': 'r446_probe', '__file__': str(pathlib.Path(__file__))}
    try:
        exec(compile(text, 'r446_probe', 'exec'), ns)
    except Exception as ex:
        return ['复刻行为探针: 注入后不可执行 %s' % type(ex).__name__]
    bad = []
    b, j, rc = ns.get('build_all'), ns.get('joined'), ns.get('run_cases')
    if b is None or j is None or rc is None:
        return ['复刻行为探针: build_all / joined / run_cases 被摘']
    items = b('tok.gguf', ['a.gguf', 'b.gguf', 'c.gguf'])
    if len(items) != 4 or items[0][1] != 'tok.gguf':
        bad.append('复刻行为探针: 底座没排第一或条数不是 4')
    for w, host in (('cn', 'hf-mirror.com'), ('hf', 'huggingface.co')):
        txt = j(items, w)
        if len(txt.split('\n')) != 4 or any(host not in x for x in txt.split('\n')):
            bad.append('复刻行为探针: %s 口径错' % w)
    try:
        r = rc()
        if r:
            bad.append('复刻行为探针: 注入后用例红 ' + r[0][:56])
    except Exception as ex:
        bad.append('复刻行为探针: run_cases 抛 %s' % type(ex).__name__)
    return bad


def check(s):
    e = []
    st, ui = s['store'], s['ui']

    # ① 四条清单只由底座 + 三个模式生成，不许另写四个常量
    for tok in ('object ModelLinks {',
                'const val REPO = "Serveurperso/Qwen3-TTS-GGUF"',
                'private const val CN_HOST = "https://hf-mirror.com"',
                'private const val HF_HOST = "https://huggingface.co"',
                'data class Item(val label: String, val file: String, val cn: String, val hf: String)',
                '"$CN_HOST/$REPO/resolve/main/$file"',
                '"$HF_HOST/$REPO/resolve/main/$file"',
                'val all: List<Item> = mutableListOf<Item>().apply {',
                'add(itemOf("共用底座（12Hz）", ModelStore.TOKENIZER))',
                'ModelStore.Mode.values().forEach {',
                '}.toList()',
                'fun cn(name: String) = "$CN_HOST/$REPO/resolve/main/$name"',
                'fun hf(name: String) = "$HF_HOST/$REPO/resolve/main/$name"',
                'fun allCn() = all.joinToString("\\n") { it.cn }',
                'fun allHf() = all.joinToString("\\n") { it.hf }'):
        if tok not in st:
            e.append('ModelLinks 清单被削: ' + tok[:62])
    # 底座必须先 add，模式后 forEach，杜绝「只有三个链接」回潮
    a0 = st.find('val all: List<Item> =')
    a1 = st.find('}.toList()', a0)
    block = st[a0:a1] if a0 >= 0 and a1 >= 0 else ''
    if not (block.find('TOKENIZER') >= 0 and
            block.find('Mode.values()') > block.find('TOKENIZER') >= 0):
        e.append('ModelLinks 名单顺序被改（底座必须先于三个模式）')
    if st.count('qwen-talker-') < 3 or 'const val TOKENIZER' not in st:
        e.append('ModelStore 四个文件名被削')

    # ② 契约与上游实证
    try:
        names = manifest_files(s['manifest'])
    except Exception as ex:
        return e + ['contracts/model-manifest.json 不可解析: ' + str(ex)[:60]]
    if len(names) != 4:
        e.append('契约模型数不是 4')
    if kotlin_names(st) != names:
        e.append('代码名单与契约四个文件名不一致')
    for m in json.loads(s['manifest'])['models']:
        if len(m.get('links', [])) != 2:
            e.append('契约每个文件应有国内 + 备用两条: ' + m['file'])
    if EVIDENCE['tokenizer_lfs_sha'] not in s['self']:
        e.append('底座 LFS 实证常量被摘')

    # ③ 一键复制卡片
    for tok in ('fun cnUrl(name: String) = ModelLinks.cn(name)',
                'fun hfUrl(name: String) = ModelLinks.hf(name)',
                '4 个模型文件 · 一次复制全部地址',
                '底座 + 3 个模式 · 回车隔开',
                'clipboard.setText(AnnotatedString(ModelLinks.allCn()))',
                'clipboard.setText(AnnotatedString(ModelLinks.allHf()))',
                'EventLog.ui("MODEL_COPY_ALL", "n=${ModelLinks.all.size} src=cn")',
                'EventLog.ui("MODEL_COPY_ALL", "n=${ModelLinks.all.size} src=hf")',
                '"4 个国内地址已复制 · 回车分隔"',
                '"4 个备用地址已复制 · 回车分隔"',
                'Text("复制 4 个", fontSize = 11.sp)',
                'Text("备用 4 个 ›", fontSize = 11.sp, color = Primary)',
                'copyUrl(cnUrl(ModelStore.TOKENIZER))',
                'copyUrl(hfUrl(ModelStore.TOKENIZER))',
                'copyUrl(cnUrl(mode.file))',
                'copyUrl(hfUrl(mode.file))'):
        if tok not in ui:
            e.append('一键复制 / 单条复制被削: ' + tok[:62])
    a = ui.find('internal fun ModelScreen')
    b = ui.find('\n@OptIn(ExperimentalLayoutApi::class)', a)
    mb = ui[a:b if b > 0 else len(ui)]
    if 'verticalScroll' in mb:
        e.append('模型页一屏约束被破（r136）')

    # ④ r136 等值迁移，不许两边都不管
    for tok in ('ModelLinks.cn(name)', 'ModelLinks.hf(name)',
                'ModelLinks.allCn()', 'ModelLinks.allHf()'):
        if tok not in s['r136']:
            e.append('r136 等值迁移锚缺失: ' + tok)
    if re.search(r'^\s*"hf-mirror\.com", "huggingface\.co",', s['r136'], re.M):
        e.append('r136 还留着旧域名硬写锚（等值迁移没做完）')

    # ⑤ 功能守恒基线「改准不放宽」：R446 新增 1 个 Button + 1 个 TextButton
    #    + 2 个 onClick（一键复制国内 / 备用），基线必须精确落在新事实，
    #    既不许留在旧值把 16 个老守门全染红，也不许被顺手放宽成别的数。
    try:
        bl = json.loads(s['baseline'])
    except Exception as ex:
        return e + ['功能守恒基线不可读: ' + str(ex)[:60]]
    if bl.get('version') != 'R446':
        e.append('功能守恒基线版本没标 R446')
    want = {'Button': 3, 'TextButton': 14, 'onClick': 17,
            'OutlinedButton': 0, 'clickable': 0}
    if bl.get('files', {}).get('ModelUi.kt') != want:
        e.append('功能守恒基线 ModelUi 计数不是 R446 的 3/14/17')
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'r396_for_r446', ROOT / 'scripts/r396_verify.py')
        r396 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(r396)
        live_hash = r396.callback_hash(ui)
    except Exception:
        live_hash = None
    if live_hash and bl.get('callback_bodies', {}).get('ModelUi.kt') != live_hash:
        e.append('功能守恒基线回调体哈希与当前 ModelUi 不一致')
    if bl.get('callback_bodies', {}).get('ModelUi.kt') == 'eb48e20d096a90a2':
        e.append('功能守恒基线还停在 R446 之前的旧回调体')

    # ⑥ 老链路与文档
    if 'R446' not in s['readme'] or 'R446' not in s['guide']:
        e.append('README / 使用指南没写「一次复制四个地址」')
    if '4 份已就绪' not in ui or 'missing(c)' not in st:
        e.append('四份模型计数被削')

    # ⑥ 本脚本自身口径
    for tok in ('def build_all(tokenizer, mode_files, repo=REPO, cn=CN_HOST, hf=HF_HOST):',
                "def joined(items, which='cn'):",
                'def manifest_files(text):', 'def kotlin_names(text):',
                'def run_cases():', 'def probe_self(text):',
                '不是端到端下载验证'):
        if tok not in s['self']:
            e.append('复刻口径被改: ' + tok[:56])
    e.extend(probe_self(s['self']))
    e.extend('逻辑用例: ' + x for x in run_cases(s))
    for fn, tail in (('fun allCn() = ', '{ it.cn }'), ('fun allHf() = ', '{ it.hf }')):
        line = next((l.strip() for l in st.splitlines() if l.strip().startswith(fn)), '')
        if not line.endswith(tail):
            e.append('一键复制末尾补了空行或改了拼法: ' + fn)

    # ⑦ 挂载与登记
    if not re.search(r'run: python3 scripts/r446_verify\.py\s*$', s['ci'], re.M):
        e.append('CI 漏挂正向 r446')
    if 'python3 scripts/r446_verify.py --selftest' not in s['ci']:
        e.append('CI 漏挂反向 r446')
    if '"r446_verify.py"' not in s['r135']:
        e.append('现行清单漏登记 r446')
    for k in ('status', 'map', 'code'):
        if 'R446' not in s[k]:
            e.append(k + ' 没登记 R446')
    return e


BAD = [
    ('清单对象被摘', lambda d: d.__setitem__('store', d['store'].replace(
        'object ModelLinks {', '')), 'ModelLinks 清单被削'),
    ('底座被摘（只剩三条）', lambda d: d.__setitem__('store', d['store'].replace(
        'add(itemOf("共用底座（12Hz）", ModelStore.TOKENIZER))', '')), 'ModelLinks 清单被削'),
    ('模式枚举被摘', lambda d: d.__setitem__('store', d['store'].replace(
        'ModelStore.Mode.values().forEach {', 'listOf<Int>().forEach {')), 'ModelLinks 清单被削'),
    ('名单改硬写三条', lambda d: d.__setitem__('store', d['store'].replace(
        'val all: List<Item> = mutableListOf<Item>().apply {',
        'val all: List<Item> = listOf(itemOf("旧", "a.gguf")) //')), 'ModelLinks 清单被削'),
    ('国内域名被改', lambda d: d.__setitem__('store', d['store'].replace(
        'private const val CN_HOST = "https://hf-mirror.com"',
        'private const val CN_HOST = "https://example.com"')), 'ModelLinks 清单被削'),
    ('备用域名被改', lambda d: d.__setitem__('store', d['store'].replace(
        'private const val HF_HOST = "https://huggingface.co"',
        'private const val HF_HOST = "https://example.com"')), 'ModelLinks 清单被削'),
    ('仓库路径被改', lambda d: d.__setitem__('store', d['store'].replace(
        'const val REPO = "Serveurperso/Qwen3-TTS-GGUF"',
        'const val REPO = "Someone/Else"')), 'ModelLinks 清单被削'),
    ('resolve/main 被改', lambda d: d.__setitem__('store', d['store'].replace(
        '"$CN_HOST/$REPO/resolve/main/$file"', '"$CN_HOST/$REPO/blob/main/$file"')), 'ModelLinks 清单被削'),
    ('回车改成逗号', lambda d: d.__setitem__('store', d['store'].replace(
        'fun allCn() = all.joinToString("\\n") { it.cn }',
        'fun allCn() = all.joinToString(",") { it.cn }')), 'ModelLinks 清单被削'),
    ('回车改成空格', lambda d: d.__setitem__('store', d['store'].replace(
        'fun allHf() = all.joinToString("\\n") { it.hf }',
        'fun allHf() = all.joinToString(" ") { it.hf }')), 'ModelLinks 清单被削'),
    ('末尾补空行', lambda d: d.__setitem__('store', d['store'].replace(
        'fun allCn() = all.joinToString("\\n") { it.cn }',
        'fun allCn() = all.joinToString("\\n") { it.cn } + "\\n"')), '末尾补了空行'),
    ('底座文件名被改', lambda d: d.__setitem__('store', d['store'].replace(
        'const val TOKENIZER = "qwen-tokenizer-12hz-Q8_0.gguf"',
        'const val TOKENIZER = "wrong.gguf"')), '代码名单'),
    ('模式文件名被改', lambda d: d.__setitem__('store', d['store'].replace(
        '"qwen-talker-1.7b-voicedesign-Q8_0.gguf", "voicedesign"',
        '"wrong-voicedesign.gguf", "voicedesign"')), '代码名单'),
    ('契约删一个文件', lambda d: d.__setitem__('manifest', json.dumps(
        {'models': json.loads(d['manifest'])['models'][:3]}, ensure_ascii=False)), '契约模型数'),
    ('契约链接改域名', lambda d: d.__setitem__('manifest', d['manifest'].replace(
        'hf-mirror.com', 'example.com', 1)), '契约 links'),
    ('一键复制主按钮被摘', lambda d: d.__setitem__('ui', d['ui'].replace(
        'clipboard.setText(AnnotatedString(ModelLinks.allCn()))', '')), '一键复制'),
    ('一键复制备用被摘', lambda d: d.__setitem__('ui', d['ui'].replace(
        'clipboard.setText(AnnotatedString(ModelLinks.allHf()))', '')), '一键复制'),
    ('主按钮回退成单条', lambda d: d.__setitem__('ui', d['ui'].replace(
        'clipboard.setText(AnnotatedString(ModelLinks.allCn()))',
        'clipboard.setText(AnnotatedString(cnUrl(ModelStore.TOKENIZER)))')), '一键复制'),
    ('cnUrl 不收口', lambda d: d.__setitem__('ui', d['ui'].replace(
        'fun cnUrl(name: String) = ModelLinks.cn(name)',
        'fun cnUrl(name: String) = "https://hf-mirror.com/x/$name"')), '一键复制'),
    ('hfUrl 不收口', lambda d: d.__setitem__('ui', d['ui'].replace(
        'fun hfUrl(name: String) = ModelLinks.hf(name)',
        'fun hfUrl(name: String) = "https://huggingface.co/x/$name"')), '一键复制'),
    ('单条复制被删', lambda d: d.__setitem__('ui', d['ui'].replace(
        'copyUrl(cnUrl(mode.file))', 'Unit')), '一键复制'),
    ('Toast 不写回车分隔', lambda d: d.__setitem__('ui', d['ui'].replace(
        '"4 个国内地址已复制 · 回车分隔"', '"已复制"')), '一键复制'),
    ('计数不读 all.size', lambda d: d.__setitem__('ui', d['ui'].replace(
        '"n=${ModelLinks.all.size} src=cn"', '"n=3 src=cn"')), '一键复制'),
    ('r136 迁移锚被摘', lambda d: d.__setitem__('r136', d['r136'].replace(
        '"ModelLinks.cn(name)", "ModelLinks.hf(name)",', '')), 'r136 等值迁移'),
    ('r136 旧域名锚回潮', lambda d: d.__setitem__('r136', d['r136'].replace(
        '# R446 等值迁移', '# R446 等值迁移\n    "hf-mirror.com", "huggingface.co",')), 'r136 还留着'),
    ('基线计数回潮', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"Button": 3,\n      "OutlinedButton": 0,\n      "TextButton": 14,',
        '"Button": 2,\n      "OutlinedButton": 0,\n      "TextButton": 13,', 1)), '功能守恒基线'),
    ('基线被放宽', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"onClick": 17\n    },\n    "MultiSelect.kt"', '"onClick": 99\n    },\n    "MultiSelect.kt"')), '功能守恒基线'),
    ('基线版本回潮', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"version": "R446"', '"version": "R396"')), '功能守恒基线'),
    ('基线回调体回潮', lambda d: d.__setitem__('baseline', d['baseline'].replace(
        '"ModelUi.kt": "3618bec7ed81472c"', '"ModelUi.kt": "eb48e20d096a90a2"')), '功能守恒基线'),
    ('README 不写', lambda d: d.__setitem__('readme', d['readme'].replace('R446', 'R000', 1)), 'README'),
    ('使用指南不写', lambda d: d.__setitem__('guide', d['guide'].replace('R446', 'R000', 1)), '使用指南'),
    ('复刻名单削成三条', lambda d: d.__setitem__('self', d['self'].replace(
        "    items = [('共用底座（12Hz）', tokenizer)]\n", "    items = []\n")), '复刻行为探针'),
    ('复刻分隔符改逗号', lambda d: d.__setitem__('self', d['self'].replace(
        "    return '\\n'.join(it[idx] for it in items)", "    return ','.join(it[idx] for it in items)")), '复刻行为探针'),
    ('能力边界被摘', lambda d: d.__setitem__('self', d['self'].replace(
        '不是端到端下载验证', '已实测直链 200')), '复刻口径被改'),
    ('LFS 实证常量被摘', lambda d: d.__setitem__('self', d['self'].replace(
        "'tokenizer_lfs_sha': '1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94'",
        "'tokenizer_lfs_sha': 'x'")), '底座 LFS'),
    ('CI 漏挂正向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'run: python3 scripts/r446_verify.py\n', 'run: echo skip\n', 1)), 'CI 漏挂正向'),
    ('CI 漏挂反向', lambda d: d.__setitem__('ci', d['ci'].replace(
        'python3 scripts/r446_verify.py --selftest', 'python3 scripts/r446_verify.py', 1)), 'CI 漏挂反向'),
    ('现行清单漏登记', lambda d: d.__setitem__('r135', d['r135'].replace(
        '"r446_verify.py"', '', 1)), '现行清单'),
    ('STATUS 删登记', lambda d: d.__setitem__('status', d['status'].replace('R446', 'R000')), 'status'),
    ('地图删登记', lambda d: d.__setitem__('map', d['map'].replace('R446', 'R000')), 'map'),
    ('认知索引删登记', lambda d: d.__setitem__('code', d['code'].replace('R446', 'R000')), 'code'),
]


def case_mutations():
    """把契约 / 代码名单 / 分隔符各削一刀，run_cases 必须红。"""
    base = sources()
    out = []
    variants = [
        ('契约削成三个', 'manifest', lambda t: json.dumps(
            {'models': json.loads(t)['models'][:3]}, ensure_ascii=False)),
        ('契约链接改域名', 'manifest', lambda t: t.replace('hf-mirror.com', 'example.com', 1)),
        ('契约删一条链接', 'manifest', lambda t: t.replace(
            '"https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/resolve/main/qwen-tokenizer-12hz-Q8_0.gguf",', '', 1)),
        ('代码名单削成三条', 'store', lambda t: t.replace(
            '"qwen-talker-1.7b-base-Q8_0.gguf", "base",', '"x.gguf", "base",')),
        ('底座被摘', 'store', lambda t: t.replace(
            'add(itemOf("共用底座（12Hz）", ModelStore.TOKENIZER))', '')),
        ('分隔符改成逗号', 'store', lambda t: t.replace(
            'joinToString("\\n")', 'joinToString(",")')),
    ]
    for label, key, mut in variants:
        d = dict(base)
        d[key] = mut(base[key])
        out.append((label, bool(run_cases(d))))
    return out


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
    for label, ok in case_mutations():
        print(('  OK   ' if ok else '  FAIL ') + label)
        if not ok:
            failed.append(label)
    total = len(BAD) + len(case_mutations())
    print('R446 反向注入 %d/%d 全拦' % (total - len(failed), total))
    return 1 if failed else 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    e = check(sources())
    if e:
        for x in e:
            print(' -', x)
        print('R446 FAIL %d 项' % len(e))
        return 1
    print('R446 PASS · 四条链接由底座+三模式生成 / 国内与备用各四条回车分隔 / '
          '契约 8 条 URL 逐字对拍 / 一键复制两个入口 / 单条复制守恒 / '
          'r136 等值迁移 / 逻辑用例全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
