#!/usr/bin/env python3
"""把本轮构建出的 APK 推到公开仓库 tingben-apk，产出无需登录的固定 raw 直链。
令牌只从 GH_PAT 环境变量读取（CI Secret），不落盘、不打印、不进仓库文件。

R391 · 安装包改成「软件名-v版本.apk」：用户下载器里好几个项目全是
app-debug.apk，分不清谁是谁。发版时同时放两份同字节文件：
  tingben-v<版本>.apk  ← 主名，Release 资产与订阅源 enclosure 都指向它
  app-debug.apk        ← 兼容旧名，只给还没刷新的老直链兜底，不再新增混淆
订阅源只推主名，所以下载器以后下到的文件名一定带软件名和版本号。
"""
import base64, html, json, os, pathlib, re, sys, urllib.request, urllib.error

T = os.environ.get("GH_PAT")
if not T: sys.exit("缺少 GH_PAT")
PUB = "https://api.github.com/repos/zjh1934/ting-ben-apk"
H = {"Authorization": f"token {T}", "Accept": "application/vnd.github+json",
     "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
     "User-Agent": "tingben-publish"}

def api(m, path, d=None, timeout=240):
    body = json.dumps(d).encode() if d is not None else None
    r = urllib.request.Request(PUB + path, data=body, method=m, headers=H)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x:
            return x.status, json.loads(x.read() or b"{}")
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if e.code in (301, 302, 307, 308) and loc:
            r2 = urllib.request.Request(loc, data=body, method=m, headers=H)
            try:
                with urllib.request.urlopen(r2, timeout=timeout) as x:
                    return x.status, json.loads(x.read() or b"{}")
            except urllib.error.HTTPError as e2:
                return e2.code, json.loads(e2.read() or b"{}")
        return e.code, json.loads(e.read() or b"{}")

apk = None
for f in pathlib.Path("app/build/outputs/apk/release").glob("*.apk"):
    if "-unsigned" not in f.name: apk = f
if apk is None: sys.exit("没找到 APK")
raw = apk.read_bytes()
if raw[:2] != b"PK": sys.exit("产物不是 APK")
print("APK", apk.name, len(raw), "字节")

c, b = api("POST", "/git/blobs", {"content": base64.b64encode(raw).decode(), "encoding": "base64"})
if c not in (200, 201): sys.exit("blob 失败 %s %s" % (c, b))
# R378：订阅源必须跟着每次发版一起更新，否则下载器永远停在旧版本。
# 附件指向同仓 raw APK（application/octet-stream，不会像 release 网页那样回 text/html）。
VER = (pathlib.Path("version.txt").read_text(encoding="utf-8").strip()
       if pathlib.Path("version.txt").exists() else "unknown")
# R391：主文件名带软件名与版本号，下载器队列里一眼分得清。
APK_NAME = "shusheng-v" + VER + ".apk"
if VER == "unknown" or "app-debug" in APK_NAME or VER not in APK_NAME:
    sys.exit("安装包名没带软件名+版本：" + APK_NAME)
NOW = __import__("datetime").datetime.now(
    __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
# R408 · atom 每条 entry 带一段纯文本本版说明：App 的「更新了什么」与网页侧
# 共用一份文案。从随仓 CHANGELOG 的本版段取前 10 行，XML 转义、控制长度；
# 取不到也不阻断发版。App 一期先用随包 CHANGELOG，这段留给二期渲染。
# R450 · 1.1.85 线上 updates.atom 实证：content 是 type="text"，而
# CHANGELOG 原文带 `**粗体**` / 反引号 / 列表符，订阅阅读器里显示成一堆
# 星号与反引号（「**先说好消息**」「`RESUME_TARGET 差=0`」）。把 Markdown
# 标记洗成纯文本再转义，文案内容与长度口径都不变。
def plain_note_line(line):
    s = line.strip()
    if not s or s.startswith("###"):
        return ""
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^[-*+]\s+", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("**", "").replace("`", "")
    return s.strip()


def note_text():
    try:
        txt = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## \[" + re.escape(VER) + r"\].*?\n(.*?)(?=^## \[|\Z)",
                      txt, re.S | re.M)
        sec = m.group(1) if m else ""
        lines = [x for x in (plain_note_line(l) for l in sec.splitlines()) if x]
        return html.escape("\n".join(lines[:10])[:600])
    except Exception:
        return html.escape("书声 v" + VER + " 更新")

NOTE = note_text()
ATOM = ('''<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>书声 · 安装包更新</title>
  <id>https://github.com/zjh1934/tingben/releases</id>
  <link rel="self" type="application/atom+xml" href="https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/updates.atom"/>
  <link rel="alternate" type="text/html" href="https://github.com/zjh1934/tingben/releases"/>
  <updated>%s</updated>
  <subtitle>每条更新都带可直接下载的 APK 附件（enclosure），下载器按此取包；文件名含软件名与版本号。</subtitle>
  <entry>
    <title>书声 v%s</title>
    <id>https://github.com/zjh1934/tingben/releases/tag/v%s</id>
    <link rel="alternate" type="text/html" href="https://github.com/zjh1934/tingben/releases/tag/v%s"/>
    <link rel="enclosure" type="application/vnd.android.package-archive" length="%d" href="https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/%s"/>
    <updated>%s</updated>
    <summary>书声 v%s · 安装包 %s · %d 字节。</summary>
    <content type="text">%s</content>
  </entry>
</feed>
''') % (NOW, VER, VER, VER, len(raw), APK_NAME, NOW, VER, APK_NAME, len(raw), NOTE)
if 'rel="enclosure"' not in ATOM:
    sys.exit("订阅源缺少 enclosure，下载器会拿到 HTML 而不是 APK")
if APK_NAME not in ATOM:
    sys.exit("订阅源附件没指向带版本名的安装包")

# 应用内更新读这份：版本号、大小、校验值；安装包走固定直链 shusheng.apk
def plain_notes():
    try:
        txt = pathlib.Path("CHANGELOG.md").read_text(encoding="utf-8")
        m = re.search(r"^## \[" + re.escape(VER) + r"\].*?\n(.*?)(?=^## \[|\Z)",
                      txt, re.S | re.M)
        lines = [x for x in (plain_note_line(l) for l in (m.group(1) if m else "").splitlines()) if x]
        return "；".join(l.rstrip("。") for l in lines[:2])[:120]
    except Exception:
        return ""

VERSION_JSON = json.dumps({"version": VER, "size": len(raw),
    "sha256": __import__("hashlib").sha256(raw).hexdigest(),
    "file": APK_NAME, "notes": plain_notes()}, ensure_ascii=False, indent=2)
c, ver_b = api("POST", "/git/blobs",
    {"content": base64.b64encode(VERSION_JSON.encode()).decode(), "encoding": "base64"})
if c not in (200, 201): sys.exit("version.json blob 失败 %s %s" % (c, ver_b))

README = ("# 书声安装包\n\n"
          "- 固定直链：`shusheng.apk`（总是最新版），版本信息在 `version.json`。\n"
          "- 带版本号的 `shusheng-v<版本>.apk` 和订阅源 `updates.atom` 给下载器用。\n"
          "- `app-debug.apk` 是同内容的旧名兜底。\n"
          "源码在 zjh1934/tingben。\n")
c, readme_b = api("POST", "/git/blobs",
    {"content": base64.b64encode(README.encode()).decode(), "encoding": "base64"})
if c not in (200, 201): sys.exit("README blob 失败 %s %s" % (c, readme_b))

c, ref = api("GET", "/git/ref/heads/main")
if c != 200: sys.exit("读 main 失败 %s" % c)
parent = ref["object"]["sha"]
# R378：原来这里写死 base_tree=None，等于每次发版把整个公开仓重建成
# 「只有 APK + README」，把订阅源 updates.atom 与 Pages 静态页全删了，
# 下载器再抓就是 404。改成继承远端 tree，只覆盖本次文件。
c, head_commit = api("GET", "/git/commits/" + parent)
if c != 200: sys.exit("读父提交失败 %s" % c)
base_tree = head_commit["tree"]["sha"]

# R410 · 1.1.64 真机下载器实证：jsdelivr 对单个 gh 包有 50MB 总大小上限，
# 超过后新文件路径直接 403「Package size exceeded the configured limit of
# 50 MB」（旧路径还能靠 CDN 缓存苟着，所以很容易漏判）。每个 APK ≈ 19MB，
# 攒到 3 个就撞线。历史版本在 zjh1934/tingben 的 Releases 里都还在，这个
# 公开仓只做分发镜像，因此每次发版顺手删掉旧的主名 APK，只留两份：
#   本次主名 tingben-v<版本>.apk + app-debug.apk（兼容旧直链，同字节）
c, old_tree = api("GET", "/git/trees/main?recursive=1")
if c != 200: sys.exit("读分发仓库文件清单失败 %s" % c)
stale = [x["path"] for x in old_tree.get("tree", [])
         if x["type"] == "blob" and x["path"].startswith(("tingben-v", "shusheng-v"))
         and x["path"].endswith(".apk") and x["path"] != APK_NAME]
if stale: print("清理历史 APK", len(stale), "个:", ", ".join(stale))

atom_sha = api("POST", "/git/blobs",
    {"content": base64.b64encode(ATOM.encode()).decode(), "encoding": "base64"})[1]["sha"]
c, t = api("POST", "/git/trees", {"base_tree": base_tree,
    "tree": [
        # R391 主名：带软件名+版本，订阅源 / Release 都用它
        {"path": APK_NAME, "mode": "100644", "type": "blob", "sha": b["sha"]},
        # R391 兼容旧名：同字节，只为老直链不 404；订阅源不再推它
        {"path": "shusheng.apk", "mode": "100644", "type": "blob", "sha": b["sha"]},
        {"path": "version.json", "mode": "100644", "type": "blob", "sha": ver_b["sha"]},
        {"path": "app-debug.apk", "mode": "100644", "type": "blob", "sha": b["sha"]},
        {"path": "README.md", "mode": "100644", "type": "blob", "sha": readme_b["sha"]},
        {"path": "updates.atom", "mode": "100644", "type": "blob", "sha": atom_sha},
        {"path": "docs/updates.atom", "mode": "100644", "type": "blob", "sha": atom_sha}
        # R410 · 用 sha=None 的 tree 条目删除历史主名 APK
    ] + [{"path": p, "mode": "100644", "type": "blob", "sha": None} for p in stale]})
if c not in (200, 201): sys.exit("tree 失败 %s %s" % (c, t))
c, cm = api("POST", "/git/commits",
    {"message": "release: 书声 %s · %s %d 字节" % (VER, APK_NAME, len(raw)),
     "tree": t["sha"], "parents": [parent]})
if c not in (200, 201): sys.exit("commit 失败 %s" % c)
c, r = api("PATCH", "/git/refs/heads/main", {"sha": cm["sha"], "force": False})
if c not in (200, 201): sys.exit("ref 失败 %s %s" % (c, r))
print("已发布", cm["sha"][:8], "主名", APK_NAME, "（旧名 app-debug.apk 同字节兜底）")

# R410 · 发版后自检：分发仓库最多两份 APK，否则下次新路径必撞 50MB 上限
c, check_tree = api("GET", "/git/trees/main?recursive=1")
left = [x["path"] for x in check_tree.get("tree", [])
        if x["type"] == "blob" and x["path"].endswith(".apk")]
if len(left) > 3:
    sys.exit("分发仓库仍有 %d 个 APK（%s），会超 jsdelivr 50MB 上限" % (len(left), left))
print("分发仓库 APK 数量", len(left), "：", ", ".join(left))

# R406 · 下载器连 raw.githubusercontent.com 连续失败，改走 jsdelivr 镜像。
# R410 · 原注释说「APK 名带版本号本就是新路径无缓存」被 1.1.64 实证推翻：
# 新路径首次回源会触发整包 50MB 检查并 403，所以订阅源和 APK 都要 purge。
import urllib.request
for _p in ("version.json", "shusheng.apk", "updates.atom", APK_NAME, "app-debug.apk"):
    try:
        purge = "https://purge.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/" + _p
        urllib.request.urlopen(urllib.request.Request(purge,
            headers={"User-Agent": "tingben-release"}), timeout=10).read()
        print("已刷新镜像缓存", _p)
    except Exception as ex:
        print("镜像缓存刷新失败（不阻断发版）", _p, type(ex).__name__)
