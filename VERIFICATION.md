# 验证记录

本文件记录发布前的自动化测试、构建产物校验与网站回归结果。测试环境：Windows 11 x64、Python 3.12、Node.js 24、RTX 2070 SUPER 8GB（F16 实测）。自动化测试使用本地 Mock 服务模拟 OpenAI 兼容接口、模型列表与工具调用。

## 2.10.0

| 项目 | 结果 |
| --- | --- |
| TypeScript 类型检查 | `npm run typecheck` 通过 |
| 后端测试 | `pytest backend\tests -q --ignore=backend\tests\test_e2e.py`：**160 passed**（1 warning），新增 2 项终端流式 / 非交互 / 超时竞态 / 调用取消测试 |
| 全双工 VAD 单测 | `tests\call_vad.test.mjs`：**8 passed**（RMS 0.016 软音量短促「停」约 100–140 ms 触发、预录保留、底噪自适应、短噪声不锁死、打断中切换模式、flush、pause） |
| 完整开发版 E2E | `node tests\e2e.mjs`：**25 步全部通过**（`build\e2e-2.10.log`）；新增断言：全双工徽标 `data-duplex=on`、终端运行中实时看到首行输出、`Read-Host` 快速失败并可继续执行命令 |
| 冻结后端 | `tools\test_packaged_backend.py`：`FROZEN BACKEND TEST PASSED`（`build\test-packaged-2.10.log`；含 UIA 夹具 observe → batch、终端命令、轻量模式） |
| 轻量打包版 E2E | `node tests\e2e_installed_lite.mjs`（`VOICECHAT_INSTALLED_EXE=release\win-unpacked-lite\VoiceChat.exe`）：**5 步通过**（`build\e2e-installed-lite-2.10.log`，appVersion 2.10.0） |
| 完整版安装包 | 3,660,338,498 字节（约 3.41 GiB）；SHA-256 `9F158F29910B99B62FB8C5B67F0C9A6BBC8D2327578C195B819D08224C8D1D46` |
| 轻量版安装包 | 144,723,253 字节（约 138.0 MB）；SHA-256 `D76F6EB626FC0627808CBBE65D2E27C538F4DD258AD934BC4FA341A9DE034E34` |
| 分卷与合并 | 两个分卷各 1,830,169,249 字节；`Join-VoiceChat-Installer.ps1` 合并后大小与 SHA-256 校验通过（OK） |
| 网站 2.10.0 | 8 个页面（含 404）本地/线上验证 200；320–1440 宽度无横向溢出；0 个控制台错误；新增 `voice.html#duplex`、首页 release band 与终端章节正常；下载链接指向 v2.10.0 |

- 终端专项探针 `build\probe_terminal_fixes.py`：实时输出首行 0.41s 到达（总耗时 1.36s）、`Read-Host` 0.09s 返回非交互错误、Python `input()` 0.12s EOF 退出、超时后立即恢复 ×3、并发 busy 0.00s 返回、调用方取消清除 busy、`exit` 后自动重启、`cd` 与 `$env:` 持久均通过。
- 全双工改动：新增 `src/lib/callVad.ts` 纯 VAD 状态机；重写 `src/hooks/useCallAudio.ts` 为整场热采集 + 500 ms 预录 + 100 ms 打断确认 + 70 ms AEC 冷却 + 麦克风/上下文看门狗自动恢复；`App.tsx` 允许在 `transcribing` 阶段被新语音打断并作废旧识别；`VoiceCallOverlay.tsx` 与设置页显示「全双工」。
- 终端改动：`backend/terminal.py` PowerShell 改用非交互文件命令队列（stdin=NUL）、实时流式输出、修复 `_on_eof` 陈旧进程误杀、调用方取消清理 busy、并发立即失败；`TerminalPanel.tsx` busy 时轮询后端状态自愈。
- 未做真实麦克风/扬声器声学回声测试（自动化环境无人工说话）；AEC 依赖 Chromium `echoCancellation: true`，建议佩戴耳机或使用带回声消除的麦克风获得最佳插话效果。
- 电脑模式确认弹窗与输入框横幅仍沿用「会查看屏幕 / 屏幕截图会发送」的旧文案；2.9.0 起实际会优先读取 UIA 可访问性树，官网与 README 的隐私说明已同步披露。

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
