#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R411 · 把源码仓 `docs/pages/` 两页同步到实际托管位置。

工程文件地图.md 从 R392 起就写「直链仓 docs/*.html 由 docs/pages/ 同步过去」，
但一直**没有同步机制**：发版脚本只推 APK / README / atom，两页每次改真值源
都不会到线上。R411 实测三处全漂移——

  · 分发仓 docs/index.html 少了「版本入口与检查更新」整块，还留着
    「不开启时 App 无出站流量」（R408 之后关于页会读一次公开订阅，已不成立）
  · 分发仓 docs/relay.html 少了 R401 的 busy 排队提示
  · 私有仓 docs/index.html 更旧，连 M4A 说明与「手机要开中继」都没有

Pages 实际托管在 **ting-ben-apk/docs/**（homepage 指向它），不是源码仓。
私有仓那份只是仓库内备份，不托管 Pages，所以相对链接要换成绝对地址。

R431 · 把「CI 里挂 --check 只读校验」这条欠账落地：
  · --check 从「只报告」改成**有差异就非零退出**，CI 才拦得住线上漂移；
  · 新增 --check --offline：不联网、不需要 GH_PAT，用 contracts/ 里手写固化的
    三处内容指纹校验「真值源改了但没同步」。静态阶段每次 push 都跑，稳定可复现；
  · 发版后另挂带 GH_PAT 的联网 --check，真查线上三处页面；两步都只读、不写。

用法：
  python3 scripts/sync_pages.py --check --offline  # 离线只读，无凭据
  python3 scripts/sync_pages.py --check           # 联网只读（GH_PAT），有差异红
  python3 scripts/sync_pages.py                  # 同步（GH_PAT 环境变量，CI Secret）

令牌只从环境变量读，不落盘、不打印。更新已存在文件必须带 sha（R404 教训）。
指纹快照由维护者手写，脚本只读不写盘。
"""
import base64
import hashlib
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
T = os.environ.get("GH_PAT")
HDR = {"Authorization": "token " + (T or ""), "User-Agent": "tingben-pages",
       "Accept": "application/vnd.github+json", "Content-Type": "application/json",
       "X-GitHub-Api-Version": "2022-11-28"}

PAGES_HOME = "https://zjh1934.github.io/ting-ben-apk/"

# 私有仓那份不托管 Pages：把相对首页链接换成绝对地址，并说明自己只是备份。
PRIVATE_BACKUP_NOTE = (
    '<p class="note">本页是私有仓内的备份，实际入口在 '
    '<a href="' + PAGES_HOME + 'relay.html">项目 Pages 的提交页</a>；'
    '两边内容由 <code>sync_pages.py</code> 保持一致。</p>'
)


def private_variant(relay: str) -> str:
    out = relay.replace(
        '<p class="note"><a href="index.html">← 听本首页</a> · 这一页才提交文字</p>',
        '<p class="note"><a href="' + PAGES_HOME + '">← 听本首页（项目 Pages）</a>'
        ' · 这一页才提交文字</p>', 1)
    out = out.replace('<body>', '<body>\n' + PRIVATE_BACKUP_NOTE, 1)
    return out


TARGETS = [
    ("ting-ben-apk", "docs/index.html", "index.html"),
    ("ting-ben-apk", "docs/relay.html", "relay.html"),
    ("tingben-relay", "docs/index.html", "@private"),
]

# R431 · 上次同步时三处内容的指纹，手写维护（脚本只读，不写盘、不联网）。
SNAPSHOT = ROOT / "contracts" / "pages_sync_baseline.json"


def local_targets():
    """三处托管位置应有的内容：两页真值源 + 私有仓备份变体。"""
    index = (ROOT / "docs/pages/index.html").read_text(encoding="utf-8")
    relay = (ROOT / "docs/pages/relay.html").read_text(encoding="utf-8")
    return {
        "ting-ben-apk/docs/index.html": index,
        "ting-ben-apk/docs/relay.html": relay,
        "tingben-relay/docs/index.html": private_variant(relay),
    }


def offline_check():
    """R431 · 无凭据、不联网：真值源相对上次同步是否漂移。

    抓的是 R411 之后最容易漏的一步——改了 docs/pages/ 却没跑同步，
    线上 Pages 会一直停在旧内容。联网 --check 抓「线上被人改了」，
    这一步抓「本地改了没推」，两者互补。
    """
    if not SNAPSHOT.exists():
        print("缺指纹快照：contracts/pages_sync_baseline.json")
        return 1
    try:
        targets = json.loads(SNAPSHOT.read_text(encoding="utf-8")).get("targets", {})
    except (ValueError, OSError) as ex:
        print("指纹快照不可读：%s" % ex)
        return 1
    local = local_targets()
    bad = []
    if set(targets) != set(local):
        bad.append("快照目标清单与三处托管位置不一致：%s"
                   % sorted(set(targets) ^ set(local)))
    for name, want in local.items():
        rec = targets.get(name)
        if not isinstance(rec, dict):
            continue
        raw = want.encode("utf-8")
        h = hashlib.sha256(raw).hexdigest()
        if rec.get("sha256") != h or rec.get("bytes") != len(raw):
            bad.append("%s 真值源已变（%dB / %s），需同步 Pages 后手写更新快照"
                       % (name, len(raw), h[:16]))
    if bad:
        for x in bad:
            print("漂移 " + x)
        print("离线校验 FAIL %d 项（--check --offline，未写入、未联网）" % len(bad))
        return 1
    for name in sorted(local):
        print("一致  %-36s %dB" % (name, len(local[name].encode("utf-8"))))
    print("离线校验 PASS · 三处真值源与上次同步快照零漂移")
    return 0


def api(repo, method, path, data=None, timeout=60):
    url = "https://api.github.com/repos/zjh1934/" + repo + path
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as x:
            return x.status, json.loads(x.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def remote(repo, path):
    st, d = api(repo, "GET", "/contents/" + path + "?ref=main")
    if st != 200:
        return None, None
    return base64.b64decode(d["content"]).decode("utf-8", "replace"), d["sha"]


def main():
    check = "--check" in sys.argv
    # R431 · 离线只读校验不需要凭据、不碰网络，必须排在令牌检查前面
    if "--offline" in sys.argv:
        return offline_check()
    if not T:
        sys.exit("缺少 GH_PAT（只读离线校验用 --check --offline，不需要凭据）")
    local = local_targets()
    src = {"index.html": local["ting-ben-apk/docs/index.html"],
           "relay.html": local["ting-ben-apk/docs/relay.html"],
           "@private": local["tingben-relay/docs/index.html"]}

    changed = 0
    for repo, path, key in TARGETS:
        want = src[key]
        cur, sha = remote(repo, path)
        if cur == want:
            print("一致  %-16s %s" % (repo, path))
            continue
        print("%s %-16s %s (%dB → %dB)" %
              ("将同步" if check else "同步", repo, path,
               len(cur or ""), len(want)))
        changed += 1
        if check:
            continue
        # R404 · 更新已存在文件必须带当前 sha，否则 422
        payload = {"message": "docs: R411 同步 docs/pages 真值源",
                   "content": base64.b64encode(want.encode()).decode(),
                   "encoding": "base64", "branch": "main"}
        if sha:
            payload["sha"] = sha
        st, d = api(repo, "PUT", "/contents/" + path, payload)
        if st not in (200, 201):
            sys.exit("写 %s/%s 失败 HTTP %s %s" %
                     (repo, path, st, str(d)[:180]))
        print("   已写入", st)
    print("差异 %d 处%s" % (changed, "（--check，未写入）" if check else "，已同步"))
    # R431 · 只读校验发现漂移必须让 CI 红；以前只打印、退出码恒 0，挂了也白挂。
    if check and changed:
        print("只读校验 FAIL：线上 Pages 落后于 docs/pages 真值源，请跑一次同步")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
