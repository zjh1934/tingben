# -*- coding: utf-8 -*-
"""R135 · 批次 6 收口验证（主守门）。

背景：批次 6 从 App() 出发做传递闭包，物理删除了 13 个不可达死代码块（747 行），
并把 17 个专门验证这些旧页的历史脚本收敛成统一「防回潮」守门。

本脚本守四件事：
  1) 可达性：MainActivity 里所有顶层 private 声明都必须从 App() 可达（不许再长死代码）
  2) 旧页符号零回潮 + 现行能力守恒（复用 retired_pages）
  3) R131~R134 四个现行验证都挂在 CI 上
  4) 轻量自检清单 5 项仍可执行（--selftest 时实跑，防清单腐烂）

沙盒无 Android SDK，静态绿 != 编译过；真编译由 CI 负责。
用法：python3 scripts/r135_verify.py [--selftest]
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ui_sources
import pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import retired_pages

APP = ROOT / "app/src/main/java/com/tingben/app"
MAIN = ui_sources.source(APP)
CI = ROOT / ".github/workflows/ci.yml"

# 批次 6 删掉的 13 个不可达顶层声明
DEAD_NAMES = [
    "TaskDetailData", "buildTaskDetail", "playChapterAudio", "TaskDetailScreen",
    "fmtTime", "AudioMenu", "AudioScreen", "GroupLabel", "SettingOption",
    "SettingSwitchRow", "SettingInfoRow", "DiagnosticsBlock", "SoundProbeBlock",
]

# 现行能力锚点（防「清理时把活代码一起删了」）
LIVE_ANCHORS = [
    "fun openBook(id: String?)",
    "var playerOpen by rememberSaveable { mutableStateOf(false) }",
    "PlayerSheet(ctx, miniBook ?: bookId,",
    "onExpand = { playerOpen = true",
    "MiniPlayBar(ctx, miniBook,",
]

CURRENT_VERIFIERS = ["r131_verify.py", "r132_verify.py", "r133_verify.py",
                    "r134_verify.py", "r136_verify.py", "r137_verify.py",
                    "r138_verify.py", "r139_verify.py", "r140_verify.py",
                    "r141_verify.py", "r142_verify.py", "r147_verify.py", "r148_verify.py",
           "r149_verify.py", "r150_verify.py", "r151_verify.py",
           "r152_verify.py", "r153_verify.py",
           "r154_verify.py", "r155_verify.py",
           "r156_verify.py", "r157_verify.py", "r158_verify.py",
           "aoci_check.py", "r161_verify.py", "r163_verify.py",
           # R189 · 补齐停在 r163 的登记（这 15 个都早已挂 CI，只是清单没跟上）
           "r169_verify.py", "r170_verify.py", "r171_verify.py",
           "r172_verify.py", "r173_verify.py", "r174_verify.py",
           "r175_verify.py", "r176_verify.py", "r177_verify.py",
           "r178_verify.py", "r180_verify.py", "r182_verify.py",
           "r183_verify.py", "r185_verify.py", "r188_verify.py",
           "r189_verify.py", "r192_verify.py", "r193_verify.py",
           "r197_verify.py", "r200_verify.py", "r206_verify.py", "r209_verify.py", "r210_verify.py", "r213_verify.py", "r214_verify.py", "r215_verify.py", "r217_verify.py", "r218_verify.py", "r219_verify.py", "r220_verify.py", "r221_verify.py", "r223_verify.py", "r224_verify.py", "r225_verify.py", "r226_verify.py", "r230_verify.py", "r231_verify.py", "r233_verify.py", "r234_verify.py", "r235_verify.py", "r236_verify.py", "r237_verify.py", "r238_verify.py", "r239_verify.py", "r248_verify.py", "r257_verify.py", "r300_verify.py", "r339_verify.py", "r340_verify.py", "r343_verify.py", "r344_verify.py", "r345_verify.py", "r346_verify.py", "r347_verify.py", "r348_verify.py", "r350_verify.py", "r352_verify.py", "r357_verify.py", "r359_verify.py", "r361_verify.py", "r362_verify.py", "r365_verify.py", "r368_verify.py", "r369_verify.py", "r370_verify.py", "r375_verify.py", "r377_verify.py", "r378_verify.py", "r381_verify.py", "r383_verify.py", "r386_verify.py", "r387_verify.py", "r388_verify.py", "r390_verify.py", "r391_verify.py", "r392_verify.py", "r396_verify.py", "r397_verify.py", "r398_verify.py", "r400_verify.py", "r401_verify.py", "r403_verify.py", "r404_verify.py", "r405_verify.py", "r406_verify.py", "r407_verify.py", "r408_verify.py",
"r412_verify.py",
"r413_verify.py",
"r414_verify.py",
"r416_verify.py", "r417_verify.py",
            # R420 · Step2 取词守门与收口守门，两个都已在 CI 挂正向 + 反向注入
            "r419_verify.py", "r420_verify.py",
            # R422 · 手动上传图片 + 文字注释，CI 挂正向 + 反向注入
            "r422_verify.py",
            # R424 · 悬浮球块级断点 / 重试 / 死信，CI 挂正向 + 反向注入
            "r424_verify.py",
            # R426 · 上传日志图片 + 备注编辑态，CI 挂正向 + 反向注入
            "r426_verify.py",
            # R427 · 日志归位到运行时状态，CI 挂正向 + 反向注入
            "r427_verify.py",
            # R429 · 旧仓同步件归档 + 空守条目清零，CI 挂正向 + 反向注入
            "r429_verify.py",
            # R430 · 设置页四组分层 + 抽屉书架/全局两段，CI 挂正向 + 反向注入
            "r430_verify.py",
            # R431 · 页面同步 CI 只读校验（离线快照 + 发版后联网复核），CI 挂正向 + 反向注入
            "r431_verify.py",
            # R432 · 暂停后继续唯一真值（停机八出口同源 / 逐章表 / phase 守卫），CI 挂正向 + 反向注入
            "r432_verify.py",
            # R433 · 目录页状态收敛（交互态跨配置存活 / 章完成单一真值），CI 挂正向 + 反向注入
            "r433_verify.py",
            # R434 · 断点态单一真值（章行 stalled 与主按钮同源 / phase 优先 / 空间用完），CI 挂正向 + 反向注入
            "r434_verify.py",
            # R436 · 上传日志归导出区 / 仓库地址预填可删改 / 两球并存 / 悬浮窗外观四项两球共用，CI 挂正向 + 反向注入
            "r436_verify.py",
            # R437 · 目录页 IO 降频（diskKey / 两个 effect / 心跳 / segBusyIndex）与跳章诊断真值，CI 挂正向 + 反向注入
            "r437_verify.py",
            # R438 前置 · 跳章诊断真值纯内存复刻（旧记录按未知 / S<P 才下半成品结论），主循环零改动，CI 挂正向 + 反向注入
            "r438_diag_verify.py",
            # R440 · 1.1.79 首份真机日志落地：开局即写 CHAPTER_COVERED_STATE 不等 flushSkip / 更新缓存按已装版本失效 / 主循环判定链零改动，CI 挂正向 + 反向注入
            "r440_verify.py",
            # R441 · 断点续跑「连不上 / 不知道去合成哪里」：seed 帧不承诺会掉的数 / 扫盘写出从第 N 段（第 M 章）接着做 / RESUME_TARGET 对账留痕，判定链零改动，CI 挂正向 + 反向注入
            "r441_verify.py",
            # R443 · 两张真机截图「看截图找问题」：回看章不再写「正在往下做」/ 悬浮球初始落点读贴边半隐藏 / CHAPTER_MAKING_TRACE 留逐章判定，主循环判定链零改动，CI 挂正向 + 反向注入
            "r443_verify.py",
            # R444 · 「跳章制作必须解决掉」：半成品章运行时用磁盘真值自证（元数据 S<P / 旧记录散 wav 部分残留）、covered 与 chapterSealed 五处接入、判定链公式零改动；两球初始落点同一套设置。CI 挂正向 + 反向注入
            "r444_verify.py",
            # R446 · 一个底座+三个模式=四个模型文件：四条链接由 ModelLinks 收口、与契约 8 条 URL 逐字对拍、国内/备用各一键复制四条（回车分隔），r136 域名锚等值迁移。CI 挂正向 + 反向注入
            "r446_verify.py",
            # R447 · 1.1.82 真机日志：阅读页外层单容器包 LazyColumn 多 Text 导致拖选择手柄抛 NoSuchElementException，改逐段独立容器（阅读进度口径零改动）；手机号脱敏正则加前后数字边界，消除 19 处 13 位毫秒时间戳误报、上传不再被误取消。CI 挂正向 + 反向注入
            "r447_verify.py",
            # R449 · 1.1.84 真机日志：续跑诊断的「首段」与主循环实起段分家（redo 标记导致说 291 做 282 / 说 295 做 277），进度真值零改动、另记实起段与重做待办；系统清理杀进程不再写成「用户主动退出」；code=-5 取消不再误报失败。CI 挂正向 + 反向注入
            "r449_verify.py",
            # R450 · 维护轮：认知索引补齐 r417 之后 14 个历史守门 / 订阅源 atom content 由 Markdown 洗成纯文本 / Release 说明层级归位，CI 挂正向 + 反向注入
            "r450_verify.py",
            # R451 · 1.1.86 真机日志：配置门控前移到 startForegroundService 之前、finish 早退不撤销服务，修「点继续制作就闪退」；CI 挂正向 + 反向注入
            "r451_verify.py",
            # R452 · 1.1.86 真机日志：用户新标记被 handledRedo 永久抑制、章永久 defer 不拼；SegPlan 记代数、Producer 只 revive 新标记、孤儿清理与 STUCK 诊断，CI 挂正向 + 反向注入
            "r452_verify.py",
            # R453 · 1.1.88 真机日志：modeStamp 抖回旧套、点继续被判切回、切回分支先删 47 个散段再搬回 23 份，进度 214→94；Prefs 记调音台保存代数、Producer 判 stamp 抖动只更新套标签、VoiceCache 切回分支归档确认后才删，CI 挂正向 + 反向注入
            "r453_verify.py",
            # R454 · 1.1.89 真机日志：seed=96 差=0 没再删，主循环按序补 97~100 段，界面却按「最靠前未满章」钉在 153 章 0/52 转圈；Progress 落 busySeg、Producer markBusy、UI 三处统一读真值，CI 挂正向 + 反向注入
            "r454_verify.py",
            # R455 · 12-20 15:29 截图实证 R454 章号段号已归位、坐标系闭合；本轮只加 SEG_ANCHOR / SEG_ANCHOR_TRACE 两处只读对账日志，判定链与心跳零放宽，CI 挂正向 + 反向注入
            "r455_verify.py",
            # R456 · 12-20 16:22 截图+日志：151 章章音频早已拼好、主循环按 R444 补 31~47 留档小块，网格头写「缺的是留档小块」、收尾条却写「做完再拼」。只手写收掉这两处口径矛盾（status 分支 + 菜单 toast），busyHere / keepSegsHere / canMerge / Producer 判定链零放宽，含状态分支行为复刻与反向注入
            "r456_verify.py",
            # R457 · 制作侧 covered / chapterSealed / RESUME_TARGET 只认 chapter_done.json，UI 侧 shownChapterDone / ensureChapterAudios 按 AudioLibrary 章成品认已完成，VoiceCache 切套把 chapter_done.json 归档后两套分家，已完成章被重新合成。开局按真章级成品补齐 doneChapterFiles，主循环每段只叠加开局缓存不重扫库；R444 / covered / skip / UI 判定链零放宽，含行为复刻与反向注入
            "r457_verify.py",
            # R458 · 工程纪律落闸：193 个守门/315 条 CI 命令只有「当下绿」、没有「上一版绿的样子」可对拍。把回归测试/快照/看门狗/熔断/降级/制品落成 regression_gate.py --check（基线旧守门零失守）+ --selftest，全量实跑由 --run 产出制品报告；不碰任何 Kotlin 判定链
            "regression_gate.py",
            # R459 · 12-23 07:55 日志逐行推演：重做标记在前方要等主循环逐段走过去（点了重做还是往前冲）、SEG_REDO_STUCK 对前方标记误报、主循环 redoSeg 只在完成后 emit 且时态反了、插队换 stage 不传 busySeg、主循环路径无完成节点、Toast 跨章也承诺马上重做。改段边界统一调度（同章最早标记无论前后即插队）+ 锚点/阶段/完成节点/提示全链对齐；逻辑测试含调度矩阵 10 组、STUCK 复刻、阶段序列 4 组、顺序核对与反向注入
            "r459_verify.py",
            # R460 · 用户 12-23 真机两条：多选重做还是「往前推一格→回去重做一格」交替，应把标记按序连续做完再回主循环；点了重做的小块变黄对，但没在做的也全转圈不对。改段边界批调度（每段仍有独立阶段帧/锚点/touch/完成节点，不破 R297 禁令）+ 圈只给 busyIndex 真值锚点那一格。逻辑测试：批调度 12 组（含旧交替对拍、失败收批、R459 今日场景）、转圈判定 8 组、R297 逐段反馈核对、反向注入 35 组
            "r460_verify.py"]

# R141 建立、R160 补第 6 项的轻量自检清单：改码轮只跑这 6 项，全套留到发版轮。
# 换了三项：退役页统一守门（原来 17 个壳脚本各起一次）、最近两批 R140/R139。
# 老的 R127/R128/R129 仍挂 CI 全套，只是不再占改码轮的 3 秒预算。
QUICK = [
    "python3 scripts/check_docs.py",
    "python3 scripts/check_structure.py",
    "python3 scripts/retired_pages.py --selftest",
    "python3 scripts/r140_verify.py --selftest",
    "python3 scripts/r139_verify.py --selftest",
    # AOCI 认知守门：受管文件改了而索引/基线没维护，改码轮当场就红
    "python3 scripts/aoci_check.py",
]


def reachability(main_text=None):
    """从 App() 出发做传递闭包，返回 (所有顶层 private 名, 不可达名列表)。
    R170 · 接受内存文本，selftest 不再需要写源文件。"""
    lines = (main_text if main_text is not None
             else MAIN.read_text(encoding="utf-8")).splitlines()
    defs = []
    for i, l in enumerate(lines):
        m = re.match(r'private (?:@Composable\s+)?(?:fun|data class|class|enum class|object|val) ([A-Za-z_]\w*)', l)
        if m:
            defs.append((i, m.group(1)))
    bodies = {}
    for k, (i, n) in enumerate(defs):
        end = defs[k + 1][0] if k + 1 < len(defs) else len(lines)
        bodies[n] = "\n".join(lines[i:end])
    live = {"App"}
    for _ in range(20):
        before = len(live)
        for n in list(live):
            if n not in bodies:
                continue
            for other in bodies:
                if other != n and re.search(r'\b' + re.escape(other) + r'\b', bodies[n]):
                    live.add(other)
        if len(live) == before:
            break
    return [n for _, n in defs], [n for _, n in defs if n not in live]


def check(main=None, ci=None, allkt=None):
    errs = []
    allkt = allkt if allkt is not None else "\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in APP.rglob("*.kt"))
    main = main if main is not None else MAIN.read_text(encoding="utf-8", errors="replace")
    ci = ci if ci is not None else CI.read_text(encoding="utf-8", errors="replace")

    _, unreachable = reachability(main)
    if unreachable:
        errs.append("又长出不可达死代码: " + ", ".join(unreachable))
    for n in DEAD_NAMES:
        if re.search(r'private (?:fun|data class|class|val)\s+' + re.escape(n) + r'\b', allkt):
            errs.append("退役声明回潮: " + n)
    for a in LIVE_ANCHORS:
        if a not in main:
            errs.append("现行能力丢失: " + a[:56])
    for v in CURRENT_VERIFIERS:
        if v not in ci:
            errs.append("现行验证没挂 CI: " + v)
    # R189 · 反向防漏：CI 里挂了、编号属于现行批次（>=161）却没登记进清单。
    # 以前新增守门忘登记只是「悄悄不进轻量清单」，现在当场红。
    live = set(re.findall(r'scripts/(r(?:1[6-9]\d|[2-9]\d\d)_verify\.py)', ci))
    missing = sorted(live - set(CURRENT_VERIFIERS) - {"r135_verify.py"})
    if missing:
        errs.append("现行守门漏登记 CURRENT_VERIFIERS: " + ", ".join(missing))
    if not (ROOT / "scripts/retired_pages.py").exists():
        errs.append("退役守门模块缺失: scripts/retired_pages.py")
    if "retired_pages.py" not in (ROOT / "scripts/check_docs.py").read_text(encoding="utf-8"):
        errs.append("退役守门模块未纳入 check_docs 的 CI 依赖补集")
    # 统一守门自身必须绿
    errs += ["统一守门: " + e for e in retired_pages.check(retired_pages.sources())]
    return errs


def selftest():
    # R170 · 事故收口：原来三个注入都原地覆写 157KB 的 MainActivity.kt，
    # 靠 finally 还原；一次沙盒 502 砍在循环中途就会把注入留在源码里。
    # 现在全部在内存里造变体传给 check，源文件零写入。
    base_main = MAIN.read_text(encoding="utf-8", errors="replace")
    base_ci = CI.read_text(encoding="utf-8", errors="replace")
    base_allkt = "\n".join(
        p.read_text(encoding="utf-8", errors="replace") for p in APP.rglob("*.kt"))
    assert not check(main=base_main, ci=base_ci, allkt=base_allkt), \
        "基线自己就红了，先修基线"

    cases = [
        ("死代码又长回来", (
            lambda m, c, a: (m, c, a + "\nprivate fun AudioScreen(c: Context) {}"))),
        ("现行能力被摘", (
            lambda m, c, a: (m.replace("fun openBook(id: String?)",
                                       "fun openBookColX(id: String?, col: Int)"), c, a))),
        ("现行验证漏挂", (
            lambda m, c, a: (m, c.replace("python3 scripts/r134_verify.py --selftest", ""), a))),
        ("新增守门忘登记", (
            lambda m, c, a: (m, c + "\n      - run: python3 scripts/r199_verify.py\n", a))),
    ]
    bad = 0
    for name, mutate in cases:
        m, c, a = mutate(base_main, base_ci, base_allkt)
        assert (m, c, a) != (base_main, base_ci, base_allkt), "注入没生效: " + name
        if not check(main=m, ci=c, allkt=a):
            bad += 1
            print("  反向注入漏放:", name)
    print("反向注入 %d/%d 全拦下（纯内存，源文件零写入）" % (len(cases) - bad, len(cases)))

    # 轻量清单实跑：清单本身不能腐烂
    quick_bad = 0
    for cmd in QUICK:
        r = subprocess.run(cmd, shell=True, cwd=str(ROOT),
                           capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            quick_bad += 1
            print("  轻量清单跑红:", cmd)
    print("轻量自检清单 %d/%d 全绿" % (len(QUICK) - quick_bad, len(QUICK)))
    return bad + quick_bad


def main():
    if "--selftest" in sys.argv:
        return 1 if selftest() else 0
    e = check()
    if e:
        print("R135 FAIL %d" % len(e))
        for x in e:
            print(" -", x)
        return 1
    names, _ = reachability()
    print("R135 收口守门：顶层 private 声明 %d 个全部可达 / 旧页零回潮 / "
          "现行验证 %d 项在 CI / 轻量清单 %d 项：PASS" %
          (len(names), len(CURRENT_VERIFIERS), len(QUICK)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
