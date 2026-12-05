#!/usr/bin/env python3
"""R46 · V1 抽屉壳验证：正向形态 / 旧壳零残留 / 反向注入 / 业务守恒。

只依赖标准库。CI 挂独立 step；本地 `python3 scripts/r46_verify.py`。
口径：抽屉是一整页不是浮层；返回键优先关抽屉；底栏 Tab 收进抽屉；
App() 之外的业务代码、Screen 9 分支、外部导入落地、通知回跳全部与 HEAD 一致。
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ui_sources
import clip_view
import os, pathlib, re, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from r45_common import canon
import nav_semantics as nav
import screen_enum as se
import shell_semantics as shell

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAIN_P = "app/src/main/java/com/tingben/app/MainActivity.kt"
CHROME_P = "app/src/main/java/com/tingben/app/AppChrome.kt"
MAIN = clip_view.merged(ROOT)  # R215 · 含合成真源
CHROME = (ROOT / CHROME_P).read_text(encoding="utf-8")

CHROME_POS = [
    "internal fun AppDrawerSheet(",
    "requiredWidth(272.dp)",
    "private fun GearIcon(",
    "showSettings: Boolean = false",
    "onSettings: () -> Unit",
    "IconButton(onClick = onMenu)",
    "internal fun RefreshStrip(",
    "if (acc > 55f) onRefresh()",
]
# R396 · 四向 inset 单一真值源（供基线校验）
INSET_SRC = (ROOT / "app/src/main/java/com/tingben/app/UiInsets.kt").read_text(encoding="utf-8")

MAIN_POS = [
    "DismissibleNavigationDrawer(",
    "drawerState = drawerState",
    "gesturesEnabled = screen == Screen.LIBRARY",
    "drawerContent = {",
    "AppDrawerSheet(",
    "rememberDrawerState(DrawerValue.Closed)",
    "BackHandler(enabled = drawerState.isOpen)",
    "scope.launch { drawerState.close() }",
    'EventLog.ui("DRAWER_NAV", "open")',
    ".tbContentInsets()",
]
OLD_SHELL = ["AppBottomBar(", "DropdownMenu(expanded = false, onDismissRequest = {}) {}",
             "MENU_ITEMS", "TOP_TABS", "AppTab(",
             "onMenu = { idx ->", "ModalNavigationDrawer("]

def enum_count(s):
    m = re.search(r"private enum class Screen \{([^}]*)\}", s)
    return len(set(re.findall(r"\b[A-Z_]+\b", m.group(1)))) if m else -1

def dispatch_count(s):
    head = "Box(Modifier.weight(1f)) {\n            when (screen) {"
    i = s.find(head)
    if i < 0: return -1
    start = i + len(head) - 1
    depth = 0
    for k in range(start, len(s)):
        if s[k] == "{": depth += 1
        elif s[k] == "}":
            depth -= 1
            if depth == 0:
                return len(re.findall(r"Screen\.[A-Z_]+\s*->", s[start:k + 1]))
    return -1

def chrome_set(s):
    m = re.search(r"private fun chromeOf\(s: Screen\): ChromeSpec = when \(s\) \{(.*?)\n\}", s, re.S)
    return set(re.findall(r"Screen\.([A-Z_]+)\s*->", m.group(1))) if m else set()

def chrome_count(s):
    return len(chrome_set(s))

def check(main, chrome, tag):
    e = []
    def ck(c, m):
        if not c: e.append("[%s] %s" % (tag, m))
    for s in MAIN_POS:
        ck(s in main, "MainActivity 缺符号: " + s[:60])
    for s in CHROME_POS:
        ck(s in chrome, "AppChrome 缺符号: " + s[:60])
    for s in OLD_SHELL:
        ck(s not in main and s not in chrome, "旧壳残留: " + s)
    for msg in shell.checks(main, chrome):
        ck(False, "新壳层语义: " + msg)
    for msg in nav.semantics(main):
        ck(False, "导航语义: " + msg)
    ck(nav.back_order_ok(main), "抽屉 BackHandler 没排在全局回退之后")
    # R195 · 动态解析，不再写死 8 值
    EXPECTED_SCREENS = se.declared(main)
    for x in se.consistency(main):
        ck(False, "Screen 导航: " + x)
    n = len(EXPECTED_SCREENS)
    ck(enum_count(main) == n, "Screen 枚举不是 %d 值" % n)
    ck(dispatch_count(main) == n, "when(screen) 分发不是 %d 分支" % n)
    ck(chrome_count(main) == n, "chromeOf 没覆盖 %d 个目的地" % n)
    ck(chrome_set(main) == EXPECTED_SCREENS, "chromeOf 目的地集合与枚举不一致")
    for s in ["fun importBook(uri: Uri?", "incoming: String?", "EXTERNAL_INTENT",
              "InputReadScreen("]:
        ck(s in main, "外部导入/通知回跳落地丢失: " + s)
    ck(nav.library_reachable(main), "书架不再是可达目的地")
    # R396 · 旧连写形态已收进 UiInsets.tbContentInsets()（多两向：挖孔 + 键盘），
    # 判据按新形态改准且更严：接入点 + 四向契约必须同时在。
    ck(".tbContentInsets()" in main,
       "根外框没走四向 inset 契约")
    for k in [".statusBarsPadding()", ".displayCutoutPadding()",
              ".navigationBarsPadding()", ".imePadding()"]:
        ck(k in INSET_SRC, "四向 inset 契约缺: " + k)
    return e

errs = check(MAIN, CHROME, "基线")

_mixer_back_lit = "chapterMixerOpen = false"   # R196 · 浮层关闭归位
_mixer_line = re.search(r"^\s*Screen\.MODELS -> ModelScreen.*$", MAIN, re.M).group(0) + "\n"
_global_frag = nav.global_back(MAIN)[2]
INJECT = [
    ("删抽屉返回键", MAIN, "    BackHandler(enabled = drawerState.isOpen) {\n        scope.launch { drawerState.close() }\n    }\n", ""),
    ("关掉官方手势", MAIN, "gesturesEnabled = screen == Screen.LIBRARY", "gesturesEnabled = false"),
    ("恢复底栏", MAIN, "gesturesEnabled = screen == Screen.LIBRARY",
     "AppBottomBar(active = 0, onTab = {}, surface = Card, primary = Primary, primarySoft = PrimarySoft, sub = Sub)\n        gesturesEnabled = screen == Screen.LIBRARY"),
    ("☰ 回退成浮层菜单", CHROME, "IconButton(onClick = onMenu)", "DropdownMenu(expanded = false, onDismissRequest = {}) {}; IconButton(onClick = onMenu)"),
    ("去掉底部安全区", MAIN, ".tbContentInsets()", ""),
    ("调音台浮层关闭没归位", MAIN, _mixer_back_lit, ""),
    ("旧功能菜单回潮", CHROME, "internal const val NAV_INPUT = 6",
     "internal const val NAV_INPUT = 6\nprivate val DRAWER_TOP = listOf(\n    NAV_MIXER to \"调音台\",\n)"),
    ("删一个分发分支", MAIN, _mixer_line, ""),
    ("全局回退失效", MAIN, _global_frag, "(enabled = false)"),
]
for name, which, old, new in INJECT:
    if old not in which:
        errs.append("反向注入锚点失效: " + name)
        continue
    m2, c2 = (which.replace(old, new, 1), CHROME) if which == MAIN else (MAIN, which.replace(old, new, 1))
    got = check(m2, c2, name)
    if not got:
        errs.append("反向注入没拦下: " + name)
    else:
        print("  反向注入 %-18s 拦下 %d 条" % (name, len(got)))

KEEP = [
    # R429 · 与 r40 同源：删掉的提示词资产不再列进守恒清单，
    # 不留靠 .exists() 过滤的空条目；下面只列真实存在的文件。
    "app/src/main/java/com/tingben/app/core/Pipeline.kt",
    "app/src/main/java/com/tingben/app/core/AudioLibrary.kt",
    "app/src/main/java/com/tingben/app/core/PlayQueue.kt",
    "app/src/main/java/com/tingben/app/core/VoiceProfile.kt",
    "app/src/main/java/com/tingben/app/ProduceService.kt",
    "app/src/main/java/com/tingben/app/engine/NativeEngine.kt",
    "app/src/main/cpp/tingben_native.cpp",
    "app/src/main/AndroidManifest.xml",
    "app/build.gradle.kts",
]
KEEP = [p for p in KEEP if (ROOT / p).exists()]

# R141 · 批次 E：原来本地每轮都拿 git HEAD 对拍全部 KEEP 文件与 MainActivity，
# 结果是「每改一行必须先 commit 才绿」。MAIN_POS 正向符号 + INJECT 反向注入
# 才是真正的防线；逐字节守恒降级为发版轮的可选项（TINGBEN_STRICT=1）。
if os.environ.get("TINGBEN_STRICT") == "1":
    def head(p):
        try:
            return subprocess.check_output(["git", "-C", str(ROOT), "show", "HEAD:" + p],
                                           stderr=subprocess.DEVNULL)
        except subprocess.CalledProcessError:
            return None
    for p in KEEP:
        h = head(p)
        if h is not None and h != (ROOT / p).read_bytes():
            errs.append("[STRICT] 守恒文件被改动: " + p)
    # R210 · 修正 R208 的过度守恒：把「拆分前 canon 哈希」写死成常量，
    # 等于宣布业务代码从此不许改 —— 任何正常修复都会永久假红。
    # 文件已全部拆开，业务代码本来就该随每轮演进；完整性由 r206 守
    # （占位行 / 片段 / 可见性 / 写回不污染），业务语义由各 r1xx 专项守门守。
    # 这里只保留不变文件（Manifest / gradle 等）的逐字节守恒。
    print("  STRICT：逐字节守恒 %d 文件（业务代码由 r206 + 专项守门守）" % len(KEEP))
else:
    print("  语义守恒：正向 %d 符号 / 旧壳 %d 项零残留 / 反向注入（逐字节对拍仅 TINGBEN_STRICT=1）"
          % (len(MAIN_POS) + len(CHROME_POS), len(OLD_SHELL)))

if errs:
    print("\n".join("ERROR " + e for e in errs))
    sys.exit(1)
print("R46 验证 PASS：正向 %d 符号 / 旧壳 %d 项零残留 / 反向注入 %d 例 / 语义守恒（逐字节仅 STRICT）"
      % (len(MAIN_POS) + len(CHROME_POS), len(OLD_SHELL), len(INJECT)))
