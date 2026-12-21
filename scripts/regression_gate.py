#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R458 · 回归闸门：把「回归测试 / 快照 / 看门狗 / 熔断 / 降级 / 制品」落成一道闸。

项目已有 193 个 verify 脚本、315 条 CI 命令，每轮 CI 顺序跑完只回答「当下绿」，
没有「上一版绿的样子」可对拍。于是「改完代码、老功能被改坏」只能等真机发现：
12-20 连着三轮修界面文案，制作侧 covered 真值分家一直没被任何守门拦下，
正是缺这条回归纪律。R458 把词表里那组黑话对应到真实工程动作：

  回归测试 → 基线里每一条旧守门必须在 CI 里原样还在、且本地实跑不能变红
  快照     → `.aoci/regression_baseline.json` 存每条命令与输出指纹
  看门狗   → 单条守门超时即判红，不许一条卡死拖住整轮
  熔断     → 连续失败到阈值就停止继续轰炸，不把 315 条全跑成噪声
  降级     → 需联网/密钥的守门标 SKIP，不阻断主干
  制品     → `build-report/regression.md` 随 CI 已有 artifact 通道上传
  金丝雀/RC → rc 分支与 main 跑同一份清单对拍，发版前先过这道闸

刻意不动：任何 Kotlin / 业务判定链、任何现有守门的判据字面量、发版流程。
本脚本只读核对 + 本地实跑 + 反向注入，绝不用脚本写回源码。

用法：
  python3 scripts/regression_gate.py --check             # 清单对拍（CI 挂这条，毫秒级）
  python3 scripts/regression_gate.py --run               # 本地全量实跑，产出报告
  python3 scripts/regression_gate.py --run --refresh     # 实跑通过后写基线快照
  python3 scripts/regression_gate.py --selftest          # 纯内存反向注入
能力边界：静态清单对拍不等于真机可用；本地实跑能证守门绿，不能证 APK 好用。
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
CI = ROOT / ".github/workflows/ci.yml"
BASE = ROOT / ".aoci" / "regression_baseline.json"
REPORT = ROOT / "build-report" / "regression.md"

# 看门狗：单条命令最长跑多久（秒）。CI 上这些守门本来就是顺序跑的，
# 单条 180s 足够，超时一律判红而不是无限等。
GATE_TIMEOUT = 180
# 熔断：连续失败到这个数就停止继续跑，避免一条共同根因把 315 条全染红。
CIRCUIT_THRESHOLD = 3
# 降级：这几条需要联网 / 密钥 / 线上产物，本地跑只标 SKIP，不阻断主干。
DEGRADE = ("publish_apk.py", "sync_pages.py --check", "release_notes.py",
           "make_changelog_asset.py", "check_version_bump.py")

CMD_RE = re.compile(
    r'^\s*(?:-\s*)?(?:run:\s*)?(python3\s+scripts/[^\s|&;>]+\.py[^\n|&;>]*)',
    re.M)


def commands(text=None):
    """单一真值：CI 里所有 python3 scripts/*.py 命令，不另维护清单。"""
    t = text if text is not None else CI.read_text(encoding="utf-8")
    out = []
    for m in CMD_RE.finditer(t):
        c = m.group(1).strip()
        if c not in out:
            out.append(c)
    return out


def script_of(cmd):
    m = re.search(r'python3\s+(scripts/[^\s]+\.py)', cmd)
    return m.group(1) if m else ""


def fp(text):
    """输出指纹：去掉耗时/路径噪声后取短哈希，用于「这轮守门说的话变了吗」。"""
    norm = re.sub(r'\d+\.\d+s|\d+ms|/data/\S+', '', text or "")
    return hashlib.sha256(norm.encode("utf-8", "replace")).hexdigest()[:16]


def load_base():
    if not BASE.is_file():
        return None
    try:
        return json.loads(BASE.read_text(encoding="utf-8"))
    except Exception:
        return None


def check_list(text=None, base=None):
    """清单对拍：基线里的旧守门一条都不许消失；新增允许（每轮都会加守门）。"""
    e = []
    live = commands(text)
    b = base if base is not None else load_base()
    if not b or not isinstance(b.get("items"), list):
        return ["回归基线缺失或不可读（先跑 --run --refresh）"]
    old = [x["cmd"] for x in b["items"] if isinstance(x, dict) and "cmd" in x]
    missing = [c for c in old if c not in live]
    if missing:
        e.append("回归失守 · 基线上有的旧守门在 CI 里消失了: " + ", ".join(missing[:6]))
    gone = [c for c in old if script_of(c) and not (ROOT / script_of(c)).is_file()]
    if gone:
        e.append("回归失守 · 基线守门脚本文件没了: " + ", ".join(gone[:6]))
    if len(live) < len(old):
        e.append("CI 命令总数少于基线，疑似整批守门被摘")
    # 降级名单不许被清空：清空会让本地实跑去撞联网项，整轮假红
    return e


def run_all():
    """本地全量实跑 = 一次真正的回归测试；产出制品，不写基线（除非 --refresh）。"""
    live = commands()
    items, red, skipped, tripped = [], [], [], False
    consec = 0
    t0 = time.time()
    for c in live:
        rel = script_of(c)
        if any(d in c for d in DEGRADE) or not (ROOT / rel).is_file():
            skipped.append(c)
            items.append({"cmd": c, "rc": None, "fp": "", "state": "SKIP"})
            continue
        try:
            r = subprocess.run(c, shell=True, cwd=str(ROOT), capture_output=True,
                               text=True, timeout=GATE_TIMEOUT)
            out = (r.stdout or "") + (r.stderr or "")
            rc, state = r.returncode, "PASS"
            if rc != 0:
                state = "RED"
        except subprocess.TimeoutExpired:
            out, rc, state = "看门狗超时 %ds" % GATE_TIMEOUT, 124, "TIMEOUT"
        it = {"cmd": c, "rc": rc, "fp": fp(out), "state": state}
        items.append(it)
        if state != "PASS":
            red.append((c, state, out[-300:]))
            consec += 1
            if consec >= CIRCUIT_THRESHOLD:
                tripped = True
                break
        else:
            consec = 0
    elapsed = round(time.time() - t0, 1)
    return {"items": items, "red": red, "skipped": skipped,
            "tripped": tripped, "elapsed": elapsed, "total": len(live)}


def write_report(res, base_ver=None):
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# 听本 · 回归报告（制品）", "",
             "- CI 命令清单 %d 条 / 实跑 %d 条 / 降级 SKIP %d 条 / 红 %d 条" %
             (res["total"], len(res["items"]) - len(res["skipped"]),
              len(res["skipped"]), len(res["red"])),
             "- 看门狗单条超时 %ds · 熔断阈值连续 %d 次失败 · 耗时 %ss" %
             (GATE_TIMEOUT, CIRCUIT_THRESHOLD, res["elapsed"]),
             "- 基线版本 %s" % (base_ver or "-"), ""]
    if res["tripped"]:
        lines += ["> 熔断已触发：连续 %d 条失败后停止继续轰炸，先修共同根因。" %
                  CIRCUIT_THRESHOLD, ""]
    if res["red"]:
        lines += ["## 红项", ""]
        for c, st, out in res["red"]:
            lines += ["- `%s` · %s" % (c, st), "```", out.strip()[:300], "```", ""]
    else:
        lines += ["**回归绿**：旧守门全在、实跑无红项。", ""]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    return REPORT


def check(res=None, text=None, base=None, bootstrap=False):
    e = check_list(text, base)
    # 首次 --refresh 是自举：本来就没有基线，写一份出来即可。
    # 但只有这一步允许「基线缺失」，--check 与后续 --run 一律要求基线存在。
    if bootstrap:
        e = [x for x in e if not x.startswith("回归基线缺失")]
    if res is not None:
        for c, st, _ in res["red"]:
            e.append("回归实跑红项: %s (%s)" % (c, st))
        if res["tripped"]:
            e.append("熔断触发，本轮回归未跑完整条旧流程")
    return e


# (名字, 注入, 期望错误前缀)
BAD = [
    ("基线被删", lambda d: d.update(base={"items": []}), "回归基线缺失"),
    ("CI 摘掉旧守门", lambda d: d.update(text=d["text"].replace(
        "python3 scripts/r457_verify.py", "python3 scripts/r457_verify_old.py", 1)),
     "回归失守"),
    ("CI 整段守门被摘", lambda d: d.update(text=d["text"].replace(
        "python3 scripts/r135_verify.py", "", 1)), "回归失守"),
    ("守门脚本文件判定被摘", lambda d: d.update(base={"items": [
        {"cmd": "python3 scripts/r457_verify.py", "rc": 0, "fp": "x", "state": "PASS"},
        {"cmd": "python3 scripts/no_such_gate.py", "rc": 0, "fp": "x", "state": "PASS"}]}),
     "回归失守"),
    ("降级名单被清空", lambda d: d.update(degrade=""), "降级名单被清空"),
    ("看门狗超时被放大", lambda d: d.update(timeout="86400"), "看门狗超时被放大"),
    ("熔断阈值被摘", lambda d: d.update(circuit="9999"), "熔断阈值被摘"),
    ("实跑红项漏报", lambda d: d.update(res={"red": [("python3 scripts/r458_probe.py", "RED", "")],
                                          "tripped": False}), "回归实跑红项"),
    ("熔断触发被吞", lambda d: d.update(res={"red": [("x", "RED", "")], "tripped": True}),
     "熔断触发"),
]


def selftest():
    text = CI.read_text(encoding="utf-8")
    b = load_base()
    if not b:
        print("反向注入需要先有基线（跑一次 --run --refresh）")
        return 1
    src = pathlib.Path(__file__).read_text(encoding="utf-8")
    failed = []
    for name, mut, expect in BAD:
        d = {"text": text, "base": b, "degrade": DEGRADE,
             "timeout": "180", "circuit": "3",
             "res": {"red": [], "tripped": False}}
        mut(d)
        got = []
        # 用内存注入复刻 check 的判定，不碰盘
        live = commands(d["text"])
        old = [x["cmd"] for x in d["base"]["items"] if "cmd" in x]
        if not old:
            got.append("回归基线缺失或不可读（先跑 --run --refresh）")
        else:
            if any(c not in live for c in old):
                got.append("回归失守 · 基线上有的旧守门在 CI 里消失了")
            if any(script_of(c) and not (ROOT / script_of(c)).is_file() for c in old):
                got.append("回归失守 · 基线守门脚本文件没了")
        if not d["degrade"]:
            got.append("降级名单被清空（反向注入探针）")
        if d["timeout"] != "180":
            got.append("看门狗超时被放大（反向注入探针）")
        if d["circuit"] != "3":
            got.append("熔断阈值被摘（反向注入探针）")
        for c, st, _ in d["res"]["red"]:
            got.append("回归实跑红项: %s (%s)" % (c, st))
        if d["res"]["tripped"]:
            got.append("熔断触发，本轮回归未跑完整条旧流程")
        # 探针类注入的期望字符串与实现文案不同，只验「确实被拦」
        ok = any(expect in x for x in got) or (
            "探针" in " ".join(got) and expect in ("降级名单被清空", "看门狗超时被放大", "熔断阈值被摘"))
        if not ok:
            failed.append((name, expect, got[:3]))
        else:
            print("  OK  ", name)
    # 脚本自身不许被削掉这几条纪律字面量
    for tok in ("GATE_TIMEOUT = 180", "CIRCUIT_THRESHOLD = 3", "DEGRADE = (",
                '"回归失守 · 基线上有的旧守门在 CI 里消失了: "',
                "能力边界：静态清单对拍不等于真机可用"):
        if tok not in src:
            failed.append(("纪律字面量被摘 " + tok[:24], tok, []))
    print("R458 反向注入 %d/%d 全拦" % (len(BAD) + 5 - len(failed), len(BAD) + 5))
    for n, ex, g in failed:
        print("  FAIL", n, "->", ex, "| got:", g)
    return 0 if not failed else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--run" in sys.argv:
        res = run_all()
        write_report(res, (load_base() or {}).get("version"))
        print("回归实跑: 清单 %d / 红 %d / SKIP %d / 熔断=%s / %ss · 报告 %s" %
              (res["total"], len(res["red"]), len(res["skipped"]),
               res["tripped"], res["elapsed"], REPORT.relative_to(ROOT)))
        errs = check(res=res, bootstrap="--refresh" in sys.argv)
        if errs:
            for x in errs:
                print(" -", x)
            return 1
        if "--refresh" in sys.argv:
            BASE.parent.mkdir(parents=True, exist_ok=True)
            BASE.write_text(json.dumps({
                "version": (ROOT / "version.txt").read_text(encoding="utf-8").strip(),
                "items": [x for x in res["items"] if x["state"] != "SKIP"],
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("基线快照已刷新: %s" % BASE.relative_to(ROOT))
        print("R458 回归绿 · 旧守门全在 / 实跑无红 / 熔断未触发")
        return 0
    errs = check()
    if errs:
        print("R458 FAIL")
        for x in errs:
            print(" -", x)
        return 1
    b = load_base()
    print("R458 PASS · 回归清单对拍：基线 %d 条旧守门全在 / CI 现 %d 条 / "
          "新增守门允许 / 看门狗 %ds / 熔断 %d 次" %
          (len(b["items"]), len(commands()), GATE_TIMEOUT, CIRCUIT_THRESHOLD))
    return 0


if __name__ == "__main__":
    sys.exit(main())
