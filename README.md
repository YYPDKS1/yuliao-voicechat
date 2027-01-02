<p align="center">
  <img src="docs/assets/icon.png" width="92" alt="语聊 VoiceChat 图标">
</p>

<h1 align="center">语聊 · VoiceChat 2.10.0</h1>

<p align="center"><strong>像打电话一样，和 AI 一起做事。</strong></p>

<p align="center">Windows 桌面 AI 语音伙伴：24+ 服务商与自定义 API、本地离线语音、全双工语音通话、电脑模式、长期记忆、外部 Agent 与防卡死持久终端。</p>

<p align="center">
  <a href="https://yypdks1.github.io/yuliao-voicechat/">官网</a> ·
  <a href="https://yypdks1.github.io/yuliao-voicechat/download.html">下载</a> ·
  <a href="https://yypdks1.github.io/yuliao-voicechat/changelog.html">更新日志</a> ·
  <a href="https://github.com/YYPDKS1/yuliao-voicechat/issues">Issues</a> ·
  <a href="https://yypdks1.github.io/yuliao-voicechat/#contact">加开发者微信</a>
</p>

<p align="center">
  <img alt="version 2.10.0" src="https://img.shields.io/badge/version-2.10.0-3b5bff?style=flat-square">
  <img alt="Windows 10 / 11 x64" src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-111111?style=flat-square">
  <img alt="MIT License" src="https://img.shields.io/badge/license-MIT-111111?style=flat-square">
  <img alt="local voice" src="https://img.shields.io/badge/voice-local--first-3b5bff?style=flat-square">
</p>

---

## 界面预览

| 对话 | 语音通话 |
| :---: | :---: |
| ![对话主界面](docs/assets/screenshots/chat-light.png) | ![沉浸式语音通话](docs/assets/screenshots/call-speaking.png) |
| **电脑模式** | **外观定制** |
| ![电脑模式](docs/assets/screenshots/computer-running.png) | ![外观定制](docs/assets/screenshots/appearance-frosted.png) |

## 2.10.0 更新

- **全双工语音通话**：通话期间麦克风、AudioContext 与 VAD 整场保持热状态，不再在「聆听 / 思考 / 说话 / 识别」之间反复切换采集管线；助手思考、朗读、操作电脑甚至转写上一句时，直接开口就能插话打断，短促的「停」「等等」也能在约 100 ms 内触发。VAD 单元测试覆盖 8 个场景（软音量短促打断、底噪自适应、预录保留开头音节、短暂噪声不锁死采集等）。
- **打断失效修复**：触发门槛从 0.032 RMS / 连续 320 ms 降为自适应底噪阈值 / 100 ms 确认，并保留 500 ms 预录防止吞掉首字；转写等待阶段同样可被新语音打断并作废旧识别；麦克风断连、设备切换、AudioContext 挂起或回调停滞会自动恢复；设置页与通话界面增加「全双工」标识。
- **内置终端防卡死**：PowerShell 会话改为非交互文件命令队列（stdin 为 NUL），`Read-Host`、`python input()`、分页器等会立即报错或 EOF 返回，不再把持久终端卡死到超时；命令输出逐行实时流式显示（不再等命令结束才一次性输出）；修复超时/重置后旧进程 EOF 误杀下一条命令、调用方取消（如语音打断 AI）导致终端永久 busy、并发命令排队阻塞等竞态；前端终端面板在 busy 时自动核对后端状态，漏收 WebSocket 事件也能自愈。CMD 会话同样享有超时/取消/竞态修复。
- **验证**：后端 160 项单元测试通过；CallVad 8 项单元测试通过；真实 Electron 完整 E2E（25 步）新增「流式输出先于结束显示」「Read-Host 快速失败并可继续输入」「全双工徽标」等断言；冻结后端与轻量打包版验证通过。

## 2.9.0 更新

- **F16 参考级音质**：Breeze TTS 2 新增 `q8_0`（默认，3.57 GB）与 `f16`（6.28 GB，不做量化）两档模型。F16 不随安装包附带，需先安装标准版 Breeze，再在「设置 → 语音 → 本地模型 → F16 参考级音质」下载约 5.85 GB 权重即可热切换；Q8_0 与 F16 可随时切换。
- **8GB 显卡自动省显存**：加载 F16 时，若检测到 NVIDIA 显存 ≤ 10 GB，会自动把文本编码器放到 CPU（实测 RTX 2070 SUPER 8GB 整卡约 6.1 GB 可运行）；12GB 以上显卡全速加载，也可用 `VOICECHAT_BREEZE_TE_CPU=1/0` 强制开关。
- **可调单次朗读长度**：设置 → 语音新增 80–600 字滑块与 120 / 300 / 450 / 600 字预设（默认 300），对应 Breeze 的 `split_chars`。调长让语气与停顿更连贯，调短让第一段更快出声；保存后立即生效，仅影响本地 Breeze。
- **结构优先电脑模式**：新增 `observe` 工具读取 Windows UI Automation 可访问性树，返回带唯一引用的交互元素；`e1`、`e2`… 引用 45 秒有效，`mouse_click` / `type_text` 可传 `ref` 走语义操作，不移动鼠标即可 Invoke 或写入输入框。原生应用只发送紧凑文本树，稀疏界面自动回退「树 + 截图」。
- **批量与自适应等待**：新增 `computer_batch`，一次最多 12 个连续步骤（click / type / key / scroll / drag / wait / launch / focus），一个模型往返内顺序执行；每步后按界面签名自适应等待，只读轮次复用截图。电脑工具由 13 个增至 **15 个**。

> 完整更新记录见 [更新日志](https://yypdks1.github.io/yuliao-voicechat/changelog.html)；详细历史见 [CHANGELOG.md](CHANGELOG.md)。

## 下载

| 版本 | 大小 | 内置模型 | 下载 |
| --- | --- | --- | --- |
| **轻量版（推荐）** | 138 MB | 不含本地模型；首次启动使用 Windows 系统语音或 API 语音，可在应用内下载模型 | [VoiceChat-Setup-2.10.0-Lite.exe](https://github.com/YYPDKS1/yuliao-voicechat/releases/download/v2.10.0/VoiceChat-Setup-2.10.0-Lite.exe) |
| **完整版** | 3.41 GiB | 内置 Breeze TTS 2 Q8_0、Vulkan 运行时与 SenseVoice，安装后即离线可用 | [Releases v2.10.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.10.0) |

- 两个版本功能一致，区别只在是否随包附带 Q8_0 与 SenseVoice；F16 参考级均为可选的应用内下载。
- 系统要求：Windows 10 / 11 x64；建议 8 GB 以上内存。完整版安装后约 4.1 GiB，建议预留 8 GB；下载 F16 另需约 6.3 GB 空间并建议 8 GB 以上显存。
- 安装包未做代码签名，SmartScreen 提示时选择「更多信息 → 仍要运行」即可。

<details>
<summary><strong>完整版分卷下载与 SHA-256 校验</strong></summary>

完整版约 3.41 GiB，超过 GitHub 单个附件 2 GB 的限制，因此发布为两个分卷：

| 文件 | 大小 |
| --- | --- |
| `VoiceChat-Setup-2.10.0.exe.001` | 1,830,169,249 字节 |
| `VoiceChat-Setup-2.10.0.exe.002` | 1,830,169,249 字节 |
| [Join-VoiceChat-Installer.ps1](https://github.com/YYPDKS1/yuliao-voicechat/releases/download/v2.10.0/Join-VoiceChat-Installer.ps1) | 合并并校验脚本 |

把三个文件下载到同一目录，运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\Join-VoiceChat-Installer.ps1
```

脚本会合并分卷、校验大小与 SHA-256，生成 `VoiceChat-Setup-2.10.0.exe`（已存在时加 `-Force` 覆盖）。

- 完整版 SHA-256：`9F158F29910B99B62FB8C5B67F0C9A6BBC8D2327578C195B819D08224C8D1D46`
- 轻量版 SHA-256：`D76F6EB626FC0627808CBBE65D2E27C538F4DD258AD934BC4FA341A9DE034E34`
- 全部版本：[Releases](https://github.com/YYPDKS1/yuliao-voicechat/releases)

</details>

## 功能一览

| 模块 | 能力 |
| --- | --- |
| **AI 对话** | 24+ 服务商与自定义 API；OpenAI 兼容 / Anthropic 原生两种协议；自动获取模型列表、草稿测试连接；DeepSeek 官方联网搜索、内联引用与参考来源；实时输出速度、缓存命中率与 API 余额 |
| **语音** | 本地 SenseVoice 识别 + Breeze TTS 2 Q8_0 / F16 合成；12 种音色、7 种风格、参考音频克隆；全屏沉浸式全双工通话（麦克风持续热聆听、约 100 ms 语音插话打断）、实时字幕；Windows 系统语音与任意 OpenAI 兼容 API 语音 |
| **电脑模式** | 15 个工具；UIA 结构优先观察、唯一元素引用与语义动作、`computer_batch`；40 路多鼠标并发（1 主 + 39 虚拟子鼠标）；透明浮层与紧急停止 `Ctrl+Alt+Esc` |
| **Agent 与终端** | 接入 DeepSeek Harness（dsh）、Codex CLI、Claude Code、Gemini CLI、OpenCode、Qwen Code 与自定义 Agent（7 种）；内置持久 PowerShell / CMD 终端，非交互防卡死、实时流式输出与自动恢复，AI 也可通过 `terminal_run` 执行命令 |
| **记忆与角色** | 全局长期记忆（自动提炼 + 显式「记住：…」）、5 套内置人设与自定义 `SOUL.md`、可读镜像文件，全部仅保存在本机 |
| **外观** | 自定义背景与毛玻璃 / 液态玻璃、6 套整体配色、强调色、5 种 UI 风格（极简 / 圆润 / 硬朗 / 纸感 / 霓虹）；页面与弹窗 View Transition |
| **轻量优先** | 轻量版 138 MB；应用内下载 Q8_0 / SenseVoice / F16，支持断点续传、SHA-256 校验与热加载；无需模型也可用系统语音或 API 语音 |

<details>
<summary><strong>更多细节：音色、工具与模型</strong></summary>

- **12 种预设音色**：女声「晚晚、小满、南栀、晴川、晓晴、知夏」，男声「北辰、阿野、书言、老周、沉舟、临风」；7 种风格为自然、温柔、活泼、沉稳、治愈、深夜电台、元气。
- **15 个电脑工具**：`screenshot`、`observe`、`computer_batch`、`mouse_click`、`mouse_drag`、`mouse_scroll`、`multi_mouse`、`mouse_channels`、`type_text`、`press_key`、`list_windows`、`focus_window`、`launch_app`、`terminal_run`、`wait`。
- **外部 Agent**：dsh 使用无头模式 `dsh --profile headless "{prompt}"`（需 Node.js 24.9+），Codex 使用 `codex exec --skip-git-repo-check {prompt}`；可自定义命令、工作目录与 15–7200 秒超时。
- **Breeze TTS 2**：BreezeBlue 3B 双语模型，默认 Q8_0（3.57 GB），可选 F16（6.28 GB）；本地推理使用 HoppouAI/Breeze-TTS-2.cpp Vulkan 运行时；参考克隆与预设音色均使用固定声纹锚点。
- **联网搜索**：仅 DeepSeek 官方 `deepseek-flash` 使用官方 `deepseek_web_search` 工具，由模型自行判断是否搜索；深度思考时自动升级为深度思考搜索。

</details>

## 快速开始

1. **安装并启动**：下载轻量版直接安装，或按上方步骤合并完整版分卷后安装；首次启动会引导配置模型服务。
2. **选择模型服务**：默认使用 DeepSeek，粘贴你自己的 API Key 即可；也可以点「稍后再说」，在「设置 → 模型与 API」中选择 24+ 服务商、本地模型或自定义 API。Ollama / LM Studio / vLLM 与无需鉴权的接口可留空 Key。
3. **挑一个声音**：在「设置 → 语音」选择 12 种预设音色、7 种风格或上传参考音频克隆；需要本地语音时下载 Breeze 模型，并按显卡与喜好选择 Q8_0 / F16 与单次朗读长度。等待左下角显示「本地语音引擎就绪」后，就可以文字聊天、语音输入或进入全屏语音通话。

## 数据与隐私

- **本地优先**：对话历史、记忆、人设、自定义音色、API Key 与配置都保存在本机；本地语音识别与合成不经过网络。
- **模型请求**：只把最近的对话文本发送到你配置的服务商 Base URL。电脑模式会把屏幕截图和 / 或 UIA 可访问性树（可能包含窗口文字）发送到该接口用于识别界面；截图只用于当前任务内存，不写入历史。
- **联网搜索**：由 DeepSeek 官方服务端完成搜索与网页读取，应用只保存回答正文、引用与来源列表；后台记忆提炼与电脑模式请求不携带搜索工具。
- **外部 Agent 与终端**：以当前用户权限在本机执行命令；请只启用你信任的 Agent，并在了解其能力后使用。

> 开启电脑模式前请关闭或遮挡密码、验证码、聊天记录等敏感内容；完整数据说明见官网 [声音](https://yypdks1.github.io/yuliao-voicechat/voice.html)、[电脑模式](https://yypdks1.github.io/yuliao-voicechat/computer.html) 与 [下载](https://yypdks1.github.io/yuliao-voicechat/download.html) 章节。

## 交流与反馈

欢迎加开发者微信交流（添加时请备注「语聊」），也欢迎到 [GitHub Issues](https://github.com/YYPDKS1/yuliao-voicechat/issues) 反馈问题或提出建议。

<p>
  <img src="docs/assets/wechat-qr.png" width="240" alt="开发者微信二维码：微信扫码添加开发者">
</p>

## 开发与构建

- 技术栈：Electron 45、React 19、TypeScript、Vite 8、FastAPI、sherpa-onnx、Breeze TTS 2（Vulkan/CPU）、Windows UI Automation、Inno Setup 7。
- 源码位于 `backend/`（Python 本地服务）、`src/`（渲染层）、`electron/`（主进程）、`tests/`（E2E）、`tools/`（构建与测试工具）、`docs/`（官网）。
- 开发、测试、重新构建安装包、分卷与官网发布的完整步骤见 [DEVELOPMENT.md](DEVELOPMENT.md)。
- 已验证范围与测试记录见 [VERIFICATION.md](VERIFICATION.md)。

## 许可

- 本项目代码以 **MIT** 许可发布。
- **Breeze TTS 2 模型权重**及生成音频采用 **BreezeBlue Research and Non-Commercial License**（仅限研究与非商业用途），商用需另行取得授权；Q8_0 与 F16 权重均适用。
- Breeze TTS 2 本地推理运行时来自 `HoppouAI/Breeze-TTS-2.cpp` v0.1.7（Apache-2.0）；SenseVoice 与其对话服务商分别遵循其原始许可与服务条款。

---

<p align="center">
  <a href="https://yypdks1.github.io/yuliao-voicechat/">官网</a> ·
  <a href="https://yypdks1.github.io/yuliao-voicechat/download.html">下载</a> ·
  <a href="https://github.com/YYPDKS1/yuliao-voicechat/releases">Releases</a> ·
  <a href="CHANGELOG.md">更新日志</a> ·
  <a href="https://yypdks1.github.io/yuliao-voicechat/#contact">微信交流</a>
</p>
