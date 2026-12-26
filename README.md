# 书声

把书念给你听。在手机本机把文字和小说合成声音的 Android 应用（原名听本）。

![版本](https://img.shields.io/badge/version-2.0.0-2B5074) [![许可](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

- 粘一段文字，或导入 TXT / EPUB，本机合成，不上传。
- 按章制作、随时接着做、后台播放、批量导出。
- 三种声音：文字描述造音色、预设音色、参考一段人声。
- 可选的局域网语音网关和跨网中继，默认关闭。

## 下载

- 最新版：<https://github.com/zjh1934/tingben/releases/latest>
- 镜像直链：`https://cdn.jsdelivr.net/gh/zjh1934/ting-ben-apk@main/shusheng-v2.0.0.apk`

固定签名，直接覆盖安装，模型和做好的音频都保留。首次使用需导入模型文件，下载地址在应用的「模型」页里。

## 构建与发版

全部在 GitHub Actions 上完成：

- 改 `version.txt`，在 `CHANGELOG.md` 写本版说明，推到 `main` 就自动编译、核对签名并发版。
- 推到 `ui/**` 分支只渲染各页面截图（结果在 `ui-shots` 分支），改界面时对着看。

## 许可与致谢

[MIT](LICENSE) © 2026 zjh1934。第三方组件与模型的版权声明见 [第三方声明](docs/THIRD_PARTY_NOTICES.md)。
感谢 Qwen3-TTS 及其 GGUF 量化生态、llama.cpp，以及 `reference/` 里参考过的开源实现。
