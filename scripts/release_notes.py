#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 CHANGELOG.md 抽出当前版本段落，生成结构化 Release 说明到 stdout。"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
v = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
t = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
m = re.search(r"^## \[" + re.escape(v) + r"\].*?$(.*?)(?=^## \[|\Z)",
              t, re.M | re.S)
section = m.group(1).strip() if m else "本版改动见仓库 CHANGELOG.md。"
print("## 书声 " + v)
print()
print("本地离线把小说变成能听的音频 · 端侧 TTS · 网络能力默认关闭（仅用于你手动开启的网关 / 跨网中继）· 模型后导入。")
print()
# R450 · CHANGELOG 本版段自带 `### Rxxx` 小节，模板原来也用 ### 平级，
# Release 页出现两个同级标题、层级压平。升一级让小节挂在本版更新下。
print("## 本版更新")
print()
print(section)
print()
print("### 升级")
print()
print("固定签名，直接覆盖安装即可；已导入的模型与做好的音频都保留。**无需额外操作**。")
print()
print("### 下载")
print()
# R391 · 安装包带软件名+版本，下载器里不再一堆 app-debug.apk 分不清
print("- 本版安装包：https://github.com/zjh1934/tingben/releases/download/v" + v + "/shusheng-v" + v + ".apk")
print("- 镜像直链：https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/shusheng-v" + v + ".apk")
print("- 兼容旧直链（同内容，仅给没刷新的老链接兜底）：https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/app-debug.apk")
print()
print("完整记录：[CHANGELOG.md](https://github.com/zjh1934/tingben/blob/main/CHANGELOG.md) · "
      "使用说明：[使用指南](https://github.com/zjh1934/tingben/blob/main/docs/使用指南.md)")
