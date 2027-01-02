# 验证记录

本文件记录发布前的自动化测试、构建产物校验与网站回归结果。测试环境：Windows 11 x64、Python 3.12、Node.js 24、RTX 2070 SUPER 8GB（F16 实测）。自动化测试使用本地 Mock 服务模拟 OpenAI 兼容接口、模型列表与工具调用。

## 2.9.0

| 项目 | 结果 |
| --- | --- |
| TypeScript 类型检查 | `npm run typecheck` 通过 |
| 后端测试 | `pytest backend\tests -q`：**158 passed**（1 warning），含新增 7 项 Breeze F16 / 朗读长度测试与 9 项 UIA / `computer_batch` 测试 |
| 冻结后端 | `tools\test_packaged_backend.py`：`FROZEN BACKEND TEST PASSED`；真实 Windows/UIA 夹具完成 `observe` → `computer_batch`（Value + Invoke），并验证轻量模式（系统 TTS + API STT） |
| 轻量开发版 E2E | `node tests\e2e_lite.mjs`：**5 步通过**（无模型快速就绪、模型卡片、下载进度 / 取消、一键部署、热切换） |
| 完整开发版 E2E | `node tests\e2e.mjs`：**25 步全部通过**（`build\e2e-main-2.9.0-full.log`；含电脑模式 UIA / 批量、多鼠标、外部 Agent 与终端、语音通话等） |
| 完整版安装包 | 3,661,296,972 字节；SHA-256 `0210C0C59BEA93E61791453F5C686BF03408ECB1849AF1E3D1EE49541C99AE2A` |
| 轻量版安装包 | 144,706,426 字节；SHA-256 `4282DA99210C93CED200F8E0B7F9044E149DBC349C4ABAECD564FCA192F64102` |
| 分卷与合并 | 两个分卷各 1,830,648,486 字节；`Join-VoiceChat-Installer.ps1` 合并后大小与 SHA-256 校验通过（exit 0） |
| 网站 | 8 个页面（含 404）本地验证 200；320–1440 宽度无横向溢出；0 个控制台错误；新页面锚点 / 图片 / 下载链接完整；主题、画廊、图片查看器、移动菜单正常 |

- 完整开发版 E2E 本轮重新运行通过（25 步）；为避免旧断言误报，2.9.0 的 E2E 已同步更新为「复用最新截图」与「初始观察」新提示词。截图保存在 `screenshots/`。
- 电脑模式确认弹窗 / 横幅文案目前仍为「DeepSeek 会查看屏幕并操作鼠标键盘」「屏幕截图会发送给 DeepSeek」；2.9.0 实际会优先读取 UIA 结构树，官网与 README 的隐私说明已同步披露。该文案可在后续版本更新。

## 2.8.0（上一版记录）

- 后端 pytest **142 项通过**；开发版 E2E **25 步通过**；轻量开发版 E2E **5 步通过**。
- 完整安装版 E2E **13 步通过**；轻量安装版 E2E **5 步通过**；冻结后端验证通过（`build\installed-e2e-2.8.0.log`、`build\installed-e2e-lite-2.8.0.log`）。
- 2.6.0 / 2.5.0 等更早版本由 `tools\test_packaged_backend.py`、开发版 E2E 与安装版冒烟验证；详细历史见 git 历史与 [Releases](https://github.com/YYPDKS1/yuliao-voicechat/releases)。

## 说明

- 上线验证使用本地 Mock 服务模拟 OpenAI 兼容接口、模型列表与工具调用；真实服务商对话、联网搜索与电脑操作需要安装后填写自己的 API Key 并实际运行。
- 2.9.0 的 UIA / `observe` / `computer_batch` 已在真实 Windows 窗口与模拟服务下验证；Chromium 等稀疏界面自动回退截图有对应单元测试覆盖。
- 2.9.0 的安装版构建后未重新执行完整安装版 E2E；安装包哈希、分卷合并、冻结后端与轻量 E2E 已通过。2.8.0 的完整安装版 13 步 E2E 可作为上一版基线。
- 网站 2.9.0 的 `computer.html#structure`、`voice.html#quality`、`download.html` 与首页 release band 为本轮新增内容，已完成桌面与移动端回归。
