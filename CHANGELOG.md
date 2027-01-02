# 更新日志

完整图文版见官网 [更新日志](https://yypdks1.github.io/yuliao-voicechat/changelog.html)。这里是各版本要点，安装包与完整说明见 [Releases](https://github.com/YYPDKS1/yuliao-voicechat/releases)。

## 2.10.0 — 2027.01

- **全双工语音通话**：麦克风管线整场保持热状态，新增 CallVad 持续 VAD：助手思考、朗读、操作电脑以及转写上一句时均可直接开口打断；确认窗口约 100 ms（原 320 ms），自适应底噪阈值（原固定 0.032 RMS），保留 500 ms 预录不吞首字；转写中打断会作废旧识别并继续采集新语音；麦克风断连/挂起/回调停滞自动恢复；界面新增「全双工」徽标与设置说明。
- **内置终端防卡死**：PowerShell 改用非交互文件命令队列（stdin=NUL，`-NonInteractive`），`Read-Host`、`python input()`、pager 等立即失败/EOF，不再阻塞 shell；输出逐行实时流式显示；超时/重置后旧进程 EOF 不再误杀新命令；修复调用方取消（语音打断/停止 AI）导致终端永久 busy；并发命令立即返回 busy 不排队；`exit` 后自动重启；前端 busy 时轮询后端状态自动自愈。CMD 同步获得超时/取消/竞态修复。
- 验证：后端 160 项单测、CallVad 8 项单测、Electron 完整 E2E 与冻结后端测试通过。
- 下载：[v2.10.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.10.0) · 轻量版 138 MB · 完整版 3.41 GiB。

## 2.9.0 — 2027.01

- **Breeze TTS 2 F16 参考级音质**：新增 `q8_0`（默认 3.57 GB）与 `f16`（6.28 GB，不做量化）两档；F16 可在应用内下载（约 5.85 GB，断点续传 + SHA-256），完成后自动热切换。8GB 显卡检测到显存 ≤ 10 GB 时自动把文本编码器放到 CPU，12GB 以上显卡全速加载。
- **可调单次朗读长度**：80–600 字，默认 300，预设 120 / 300 / 450 / 600；对应 Breeze `split_chars`，保存后立即生效，仅影响本地 Breeze。
- **结构优先电脑模式**：新增 `observe`（Windows UI Automation 可访问性树、唯一 `e1` 引用）、`mouse_click` / `type_text` 的 `ref` 语义动作、`computer_batch`（最多 12 步）、自适应等待与只读截图复用；电脑工具增至 15 个。
- 配置新增 `tts_model_quality`、`tts_input_chars`；`/api/tts` 与 WebSocket 朗读透传 `split_chars`。
- 下载：[v2.9.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.9.0) · 轻量版 138 MB · 完整版 3.41 GiB。

## 2.8.0 — 2026.12

- **外部 Agent 接入**：DeepSeek Harness（dsh）、Codex CLI、Claude Code、Gemini CLI、OpenCode、Qwen Code 与自定义 Agent 共 7 种；支持工作目录、超时、测试连接与自动注入 API Key。
- **应用自带持久终端**：内嵌 PowerShell / CMD 面板，历史、停止、清空、中文兼容；电脑模式新增 `terminal_run`，工具增至 13 个。
- **轻量版**：137 MB 安装包，应用内一键下载 Breeze TTS 2 与 SenseVoice。
- 下载：[v2.8.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.8.0)。

## 2.7.0 — 2026.12

- 外观定制：自定义背景图、模糊 / 暗化、毛玻璃 / 液态玻璃、6 套整体配色（经典黑白、奶油暖阳、清冷雾蓝、森系青绿、樱粉柔光、紫罗兰梦）、自定义强调色。
- 5 种 UI 风格：极简 / 圆润 / 硬朗 / 纸感 / 霓虹；页签、弹窗与主界面平移 + 缩放 View Transition。

## 2.6.0 — 2026.11

- API 余额查询；实时 token 输出速度、首字延迟与提示词缓存命中率。
- Windows 系统语音（SAPI）、任意 OpenAI 兼容 API 语音合成 / 识别；Breeze 与 SenseVoice 惰性加载。

## 2.5.0 — 2026.11

- DeepSeek 官方联网搜索：模型自行判断是否搜索，深度思考自动升级深度思考搜索；内联引用与参考来源。
- 下载：[v2.5.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.5.0)。

## 2.4.0 — 2026.10

- 全局长期记忆（自动提炼 + 显式「记住：…」）与 5 套内置人设 / 自定义 `SOUL.md`。

## 2.3.0 — 2026.10

- 本地参考音频克隆：上传 2–60 秒参考音频，在本机固定为命名自定义音色（最多 50 个）。
- 下载：[v2.3.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.3.0)。

## 2.2.0 — 2026.09

- 多鼠标并发：最多 40 路鼠标通道（1 主 + 39 虚拟子鼠标），`multi_mouse` / `mouse_channels`，桌面透明浮层与实时预览。
- 下载：[v2.2.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.2.0)。

## 2.1.0 — 2026.09

- 多服务商与自定义 API：24+ 服务商、OpenAI 兼容与 Anthropic 原生协议、自动获取模型列表、草稿测试连接。
- 下载：[v2.1.0](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.1.0)。

## 2.0.1 — 2026.08

- 每个基础音色固定为 Breeze 声纹锚点，跨分句 / 跨回复 / 跨通话保持同一声音并加快合成。
- 下载：[v2.0.1](https://github.com/YYPDKS1/yuliao-voicechat/releases/tag/v2.0.1)。

## 2.0.0 — 2026.08

- 电脑模式：AI 看见屏幕并通过鼠标、键盘、窗口与应用工具操作电脑；实时预览、步骤面板与 `Ctrl+Alt+Esc` 紧急停止。

## 1.3.0 — 2026.07

- 全屏沉浸式语音通话、免点击语音打断、流式分句朗读、12 音色 / 7 风格与麦克风降级重试。
