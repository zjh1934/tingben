# -*- coding: utf-8 -*-
"""R134 · 统一多选态验证。

用户要的不是「长按弹一个菜单」，而是：长按 → 进入多选态 → 小方块勾选 →
底部弹出的操作条里批量操作。守三处可达界面共用同一套组件：
章节列 / 可播列 / 分段看台。

沙盒无 Android SDK，静态绿 != 编译过；真编译由 CI 负责。
用法：python3 scripts/r134_verify.py [--selftest]
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ui_sources
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "app/src/main/java/com/tingben/app"
FILES = {
    "multi": SRC / "MultiSelect.kt",
    "hub": SRC / "ChapterHub.kt",
    "main": ui_sources.source(SRC),
    "queue": SRC / "core/PlayQueue.kt",
    "ci": ROOT / ".github/workflows/ci.yml",
}

# R195 · 退役：旧版独立进度页看台实现的专属锚点已随死页面删净
# 现行能力由 r151 / r132 / check_structure 按符号守
POS = {
    "multi": [
        "internal fun SelectBox(",
        "drawRoundRect(",
        "drawPath(p, boxColor",
        "onSelectAll: () -> Unit",
        "onCancel: () -> Unit",
        "horizontalArrangement = Arrangement.spacedBy(6.dp)",   # R365 · 单行等距
        "internal fun ActionChip(",
        "internal fun IconChip(",                                # R365 · 一排纯图标
        'IconChip("取消多选"',
    ],
    "hub": [
        # 第一列：长按也能勾选，底部换成统一条
        ".pointerInput(r.index, multi, checked)",
        "onLongPress = { onLong() }",
        '"取消全选"',
        '"全选章节"',
        # 第三列：多选态 + 方块 + 底部条 + 批量删除
        "var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }",
        "var segChecked by rememberSaveable(book.id) { mutableStateOf(setOf<Int>()) }",
        "fun enterMulti(i: Int)",
        "fun exitMulti()",
        "onThis, sg.pendingRedo) {",
        "onLongPress = { if (playable) onLong(sg.index) }",
        "SelectBox(",
        "confirmChDel = selected.associateWith { filesOf(it) }",
        "\"删除选中的 ${all.size} 章音频？\"",
        "BackHandler(enabled = multiMode) { exitMulti() }",
        # 陈旧状态捕获防护
        "章名左边常驻一枚勾",
    ],
    "main": [
        # 看台：小段多选
    ],
    "queue": [
        'private fun isPreview(id: String): Boolean = id == "seg" || id == "trial"',
    ],
    "ci": ["python3 scripts/r134_verify.py --selftest"],
}

BAN = {
    # 第三列的「点 ⋯ 弹一个界面选操作」整套撤掉，操作集中到底部条
    "hub": [
        "var menu by remember { mutableStateOf<Int?>(null) }",
        "Text(\"第 ${i + 1} 章 · 音频操作\"",
        'Text("已选 ${selected.size} 章"',
    ],
    # 看台格子不许退回单一 clickable（那样就没有长按进多选了）
    "main": [
        "..pointerInput(sg.index, multi, isChecked, playable, playing, onThis) {",
    ],
}


def load():
    return {k: p.read_text(encoding="utf-8", errors="replace")
                       for k, p in FILES.items()}


BAN_MULTI = ['TextButton(onClick = onMixer)', 'TextButton(onClick = onCancel)',
             'Text("合成音频", fontSize = 12.sp, color = HubPrimary)',
             # R363 / R365 · 横滑与三行带字两套旧口径都作废，只留单行图标
             'horizontalScroll(rememberScrollState())',
             'Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 8.dp))']

def check(f):
    e = []
    for key, needles in POS.items():
        for s in needles:
            if s not in f[key]:
                e.append("正向缺失[%s]: %s" % (key, s[:66]))
    for key, needles in BAN.items():
        for s in needles:
            if s in f[key]:
                e.append("旧形态残留[%s]: %s" % (key, s[:66]))
    for k in BAN_MULTI:
        if k in f["multi"] or k in f["hub"]:
            e.append("R224 回潮：多选动作又变回平铺文字 " + k[:40])
    return e


def selftest():
    f = load()
    assert not check(f), "基线自己就红了，先修基线"
    cuts = {
        "勾选方块被摘": ("multi", "internal fun SelectBox("),
        "方块不画勾": ("multi", "drawPath(p, boxColor"),
        "全选入口被摘": ("multi", "onSelectAll: () -> Unit"),
        "取消入口被摘": ("multi", "onCancel: () -> Unit"),
        "第一列长按被摘": ("hub", "onLongPress = { onLong() }"),
        "第一列底部条被摘": ("hub", '"取消全选"'),
        "第三列多选态被摘": ("hub", "var multiMode by rememberSaveable(book.id) { mutableStateOf(false) }"),
        "第三列不进多选": ("hub", "onLongPress = { if (playable) onLong(sg.index) }"),
        "第三列方块被摘": ("hub", "SelectBox("),
        "批量清单被摘": ("hub", "confirmChDel = selected.associateWith { filesOf(it) }"),
        "陈旧闭包防护被摘": ("hub", "章名左边常驻一枚勾"),
        "单行图标组件被摘": ("multi", "internal fun IconChip("),
        "单行等距被摘": ("multi", "horizontalArrangement = Arrangement.spacedBy(6.dp)"),
        # R195 · 旧页批量操作锚点随独立进度页删净，此例退役
        # R195 · 旧页批量操作锚点随独立进度页删净，此例退役
        # R195 · 旧页批量操作锚点随独立进度页删净，此例退役
        "两态判定被摘": ("queue", 'private fun isPreview(id: String): Boolean = id == "seg" || id == "trial"'),
    }
    bad = 0
    for name, (k, needle) in cuts.items():
        x = dict(f)
        x[k] = f[k].replace(needle, "/* removed */")
        if not check(x):
            bad += 1
            print("  反向注入漏放:", name)
    for k, olds in BAN.items():
        for old in olds:
            x = dict(f)
            x[k] = f[k] + chr(10) + "// " + old + chr(10)
            if not check(x):
                bad += 1
                print("  旧形态注入漏放:", old[:44])
    total = len(cuts) + sum(len(v) for v in BAN.values())
    print("反向注入 %d/%d 全拦下" % (total - bad, total))
    return bad


def main():
    if "--selftest" in sys.argv:
        return 1 if selftest() else 0
    e = check(load())
    if e:
        print("R134 FAIL %d" % len(e))
        for x in e:
            print(" -", x)
        return 1
    print("R134 统一多选态 正向 %d 条 / 旧形态 %d 条：PASS" %
          (sum(len(v) for v in POS.values()), sum(len(v) for v in BAN.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
