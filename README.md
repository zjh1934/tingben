<div align="center">
  <img src="docs/images/hero.png" alt="听本 · 把一本书变成能听的音频" width="100%">
</div>

# 听本 · Tingben

> 本地离线把 txt / md / epub 变成能听的音频。端侧合成、正文一字不改、模型自己导入、默认零联网；本机网关与跨网中继要你手动开启，抽屉里点版本号进「关于听本」可手动检查更新（只读公开订阅文件，不上传任何信息）。

[![版本](https://img.shields.io/badge/version-1.1.76-4F46E5)](https://github.com/zjh1934/tingben/releases/latest)
[![CI](https://github.com/zjh1934/tingben/actions/workflows/ci.yml/badge.svg)](https://github.com/zjh1934/tingben/actions/workflows/ci.yml)
[![Android](https://img.shields.io/badge/Android-8.0%2B-3DDC84)](https://www.android.com/)
[![许可](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[下载](#下载) · [看看界面](#看看界面) · [功能](#功能) · [30-秒开始](#30-秒开始) · [模型文件](#模型文件后导入不进包) · [技术栈](#技术栈与架构) · [文档](#文档) · [更新记录](#更新记录) · [如实说](#如实说) · [参与](#参与) · [许可](#许可)

## 为什么做这个

想听一本本地的小说，不想把正文上传到任何服务器、也不想装几个 G 的模型进 APK。
听本把整条链路都放在手机里：导入书 → 勾要做的章 → 逐段端侧合成 → 这一章的小块一做完就拼成这一章的音频。
没有文本改写，正文一个字都不动。R375 起清单含 `INTERNET`，用于默认关闭的本机网关；R377 起同一个权限也用于默认关闭的「跨网中继」；R408 起第三处显式白名单是「关于听本」里手动/节流的公开订阅检查（固定单域名、零凭据，细节见下表）——借你自己的 GitHub 免费私有仓库当中转，0 元 / 0 域名 / 0 服务器，任何拿到地址的人用浏览器或标准库脚本就能把文字发到这台手机合成，拿到的是手机本地压缩好的音频。文字会经过 GitHub（合成完立刻删请求文件），这一点在设置页写清；除 `relay/` 包外 App 仍零出站。只支持 arm64-v8a 机型。

## 下载

**当前版本 `1.1.76`**（Android 8.0+ / arm64-v8a，固定签名，覆盖安装保留模型与已做好的音频）：

R391 起安装包文件名带**软件名 + 版本号**，下载器里再也不用在一堆 `app-debug.apk` 里猜哪个项目：

```
https://github.com/zjh1934/tingben/releases/download/v1.1.76/tingben-v1.1.76.apk
```

同内容的直链（同样带版本名）：

```
https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/tingben-v1.1.76.apk
```

兼容旧直链 `.../main/app-debug.apk` 仍是同一份字节，只给没刷新的老链接兜底；订阅源已改推上面带版本名的文件。

抽屉底部点「v1.1.76」进**关于听本**：检查更新、版本信息（含 Git 短哈希与构建时间）、一键复制诊断信息、**上传诊断日志**、项目主页（打不开网页时给可复制/可重试/可分享的面板）、随包发版说明与开源组件。

> 1.1.76 账号下新建多软件共用的私有诊断日志仓并写死使用规则，听本先占一个位置；关于页加「上传诊断日志」，第一次填仓库地址和令牌、以后免填，令牌失效给可点的中文提示；**手动上传可带不限张数的图片并给每张写一句注释**（单次会话 16 MiB、长边 1080、JPEG q82 起、目标 320 KB，装不下的留在列表再点一次；确认勾选可选，绝不自动上传）；设置里新开「剪贴板朗读球」悬浮窗，点红喇叭读剪贴板、按小说切块逻辑合成、追加到首页粘贴朗读并顺序播放；长文本中断后再点一次只补缺失块，不整段重做，失败块记短码不假装完整。关于页「上传诊断日志」可一张图配一句注释：缩略图在左、备注输入框在右，逐张压好再传，上传完给仓内目录回执。
>
> 1.1.70 按真机日志收掉续跑归零的最后一处根子：点「继续」一路显示真实进度、下球跟着当前章、远端开始两下与完成长震动分得清；设置首页去掉两行重复信息，版本号进「关于听本」看。
>
> 1.1.69 维护轮：报错 / 配置失败不再把断点清成 0/0，续跑真值一路不断；文档基线统一到日志实证；中继调用页 busy 会显示还要等多少秒。
>
> 1.1.68 补掉 1.1.67 的漏网：点「继续」后中间那 9 秒不再归零，片段合成/预览浮窗也不再多画一个空下球。
>
> 1.1.67 按真机日志收了开局进度（-100 / 0/0 / 203→0）、章进度下球口径、章转码 4~5 分钟零反馈三处；续跑一开局就是「已续上 N/M 段」。
>
> 1.1.66 修了续跑转圈：关闭或更新后再续跑，转圈跟着**真实正在做的那一章**走，已拼好转码完的章不再转；进度卡直接写「正在制作第 N 章 · 已做 X/Y 段」。低电保护也加了开关，在**设置 → 运行与通知**（默认开，可关）。
>
> 1.1.65 加了低电保护：**电量低于 20% 时只拦本地电子书制作**（远端中继、语音网关、试听、首页单段合成都不受影响），已跑起来的书不打断，断点数据一条不丢。
>
> 1.1.64 修的是真机截图里的两处：atom 标题带中文前缀导致检查更新必报「格式异常」，以及失败态画出两个「再查一次」。老 1.1.63 包已发出，只能升级。

> 平台解析器读不了 GB 级二进制时会报「资源解析服务请求失败」，不是坏链，用浏览器打开即可。

R408 起左滑抽屉底部那枚版本号不再跳浏览器，点它进「关于听本」：查看版本与构建信息、一键复制脱敏诊断、检查更新（只读 jsdelivr 公开订阅，24 小时最多自动查一次）、离线看发版说明；项目主页打不开时会给可复制、可重试、可分享的面板，不会再留一句「没找到浏览器」就结束。

## 看看界面

下面的图按当前代码画出界面形态（书名、段数、进度是模拟数据），不是真机截屏。

<p align="center">
  <img src="docs/screenshots/home.png" alt="首页" width="38%">
  <img src="docs/screenshots/chapters.png" alt="章节目录页" width="38%">
</p>
<p align="center">
  <img src="docs/screenshots/tasks.png" alt="任务页" width="38%">
  <img src="docs/screenshots/player.png" alt="播放器" width="38%">
</p>
<p align="center">
  <img src="docs/screenshots/mixer.png" alt="调音台" width="38%">
  <img src="docs/screenshots/settings.png" alt="设置页" width="38%">
</p>

更多形态（书架、制作中的小块、调音台三模式、设置、模型、播放列表等）在 [`docs/screenshots/`](docs/screenshots/) 与 [`docs/界面形态清单.md`](docs/界面形态清单.md)。

## 功能

| 能力 | 说明 |
|---|---|
| 离线端侧合成 | 合成不联网；一套 Qwen3-TTS 模型在手机里跑。`INTERNET` 只给三处显式白名单：默认关的本机网关、默认关的跨网中继、以及关于页手动/节流的公开订阅检查 |
| 正文不改 | 不做改写、不做角色切分；导入 txt / md / epub 或粘贴文字建书 |
| 按章制作 | 设置里定「怎么做」，目录页勾「做哪几章」，顺着勾选一次做完 |
| 逐章出成品 | 这一章小块做完立刻拼成一个音频，转 64kbps 单声道 AAC-LC M4A，校验通过才删内部 WAV；失败留手动另存兜底 |
| 三种音色模式 | 描述音色（预设的详细描述真正喂给模型）/ 九种中文预设音色 / 参考音频克隆 |
| 任务页 | 合成中 · 队列中 · 已完成三段，一条就是一份音频（一章或首页粘贴合成的一段） |
| 全局播放器 | 底部常驻条上滑展开、下滑跟手收起；顺序 / 随机 / 循环三态；播放列表按当前上下文切 |
| 进度与续跑 | 制作中小块转圈、章名盖「正在拼接中 / 正在转码中」；长任务逐块落盘，中断可续 |

## 30 秒开始

1. 装上面的 APK → 设置 → **模型**：按缺件提示逐份导入（1 份共用底座 + 至少 1 份模式主文件）。
2. 首页粘贴文字点「合成这段」，或右上角 **＋** 导入 txt / md / epub；左滑抽屉里能找到书。
3. 进书 → 目录页勾章 → 底部菜单「制作选中 N 章」。制作参数在设置页定，声音在调音台里调。

完整步骤与常见问题见 [使用指南](docs/使用指南.md) 与 [FAQ](docs/FAQ.md)。

## 模型文件（后导入，不进包）

| 文件 | 角色 |
|---|---|
| `qwen-tokenizer-12hz-Q8_0.gguf` | 共用底座，三种模式都要 |
| `qwen-talker-1.7b-voicedesign-Q8_0.gguf` | 自然语言描述造音色 |
| `qwen-talker-1.7b-customvoice-Q8_0.gguf` | 预设音色编号 + 语气指令 |
| `qwen-talker-1.7b-base-Q8_0.gguf` | 一小段参考音频克隆 |

上游：`Serveurperso/Qwen3-TTS-GGUF`（国内可把域名换成 `hf-mirror.com`）。
能调什么以随包 [`app/src/main/cpp/qwen.h`](app/src/main/cpp/qwen.h) 与 [模型调教逻辑](docs/01_音频模型调教逻辑.md) 为准。

## 技术栈与架构

Android · Kotlin + Jetpack Compose（单 Activity）· JNI/C++ · minSdk 26 / targetSdk 35 · 仅 arm64-v8a。
制作走前台服务逐段落盘，播放走常驻条与全屏浮层，四类 JSON 共用原子落盘。
源码地图见 [STATUS.md](STATUS.md#分层与守恒)，动代码前先读 [现行契约](docs/00_现行契约.md)。

## 文档

| 想找什么 | 去哪 |
|---|---|
| 装好之后怎么用 | [使用指南](docs/使用指南.md) · [FAQ](docs/FAQ.md) |
| 每个版本改了什么 | [CHANGELOG.md](CHANGELOG.md) · [Releases](https://github.com/zjh1934/tingben/releases) |
| 现在是什么 / 接下来做什么 | [STATUS.md](STATUS.md) · [ROADMAP.md](ROADMAP.md) |
| 契约、模型、排期 | [docs/00_现行契约.md](docs/00_现行契约.md) · [docs/修复清单_按优先级.md](docs/修复清单_按优先级.md) |
| 第三方许可 | [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) |

## 更新记录

版本真值只在根目录 [`version.txt`](version.txt)。Gradle、CI 的 Release 标签与名称都从它读；
每次发版修订号加一，`README` / `STATUS.md` / `ROADMAP.md` / `CHANGELOG.md` 一起对齐。
发版流程：本地收口 → rc 分支跑全套静态守门 + Gradle 真编译 → 绿了才快进 main → 自动发布 Release 并同步固定直链。

完整记录见 [CHANGELOG.md](CHANGELOG.md)，最新一版见 [Releases](https://github.com/zjh1934/tingben/releases/latest)。

## 如实说

- 静态自检绿 ≠ 编译过 ≠ 好用；沙盒无 Android SDK，真编译由 CI 完成，手感要装包后才知道。
- 界面截图是按代码绘制的形态示意，不是真机截屏；模拟数据不对应任何真实书目。
- 点停止后要等当前那一小段推理跑完才真正结束；模型出声本身较慢，不是界面卡死。
- 平台解析器打不开 APK 二进制时请用浏览器，不是坏链。

## 参与

欢迎提 [Issue](https://github.com/zjh1934/tingben/issues) 或 PR。动手前请看 [CONTRIBUTING.md](CONTRIBUTING.md)；
安全与隐私问题见 [SECURITY.md](SECURITY.md)。日志只留最近 24 小时，不落正文、书名、音色描述、中继请求正文与 Token，提交问题时也请不要贴这些内容。

## 许可

[MIT](LICENSE) © 2026 zjh1934。移植改写与上游模型的版权声明另见 [第三方声明](docs/THIRD_PARTY_NOTICES.md)。

## 致谢

Qwen3-TTS 与其 GGUF 量化生态、llama.cpp、以及 `reference/` 里参考过的开源实现。
