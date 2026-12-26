# 给接手的智能体

书声（原听本）：手机本机语音合成的有声书应用，Kotlin + Jetpack Compose，原生推理在 `app/src/main/cpp`。

## 原则

按正常的专业判断做事，为真正用它的人做软件。界面用人话，不把开发信息摆给用户。
`scripts/` 里旧的守门脚本和根目录的落地报告是历史资料，不参与构建，也不必遵守。

当前进度和老大的要求：`docs/3.0计划.md`，先读它。

## 常用

- 界面：`Theme.kt`（颜色、字号、圆角）、`UiIcons.kt`（全部图标）、`AppChrome.kt`（顶栏与书架抽屉）。
- 页面：首页 `InputReadUi.kt` + `WorkPanel.kt`，目录页 `ChapterHub.kt`，设置 `SettingsUi.kt`。
- 看界面：推到 `ui/**` 分支，截图出现在 `ui-shots` 分支（测试在 `app/src/test`）。
- 发版：改 `version.txt` 和 `CHANGELOG.md`，推 `main`。包名保持 `com.tingben.app`、签名不换，才能覆盖安装。
- 签名密钥只在 Actions Secrets 里，任何令牌都不写进仓库。
