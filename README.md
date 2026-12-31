# 语聊 · VoiceChat 2.8.0

> **官网**：<https://yypdks1.github.io/yuliao-voicechat/>　|　**源码**：<https://github.com/YYPDKS1/yuliao-voicechat>

一款简约黑白（ChatGPT 风格）的 Windows 桌面语音聊天应用：**对话支持 DeepSeek、OpenAI、Anthropic Claude 等 24+ 服务商与任意自定义 API，语音识别（SenseVoice）与语音合成（Breeze TTS 2）默认在本机离线运行**，模型与推理运行时随安装包内嵌，装好即用。支持类似 ChatGPT 的**全屏沉浸式语音通话**（动态光球、实时字幕、连续对话、随时语音打断）、12 种预设音色与 7 种声音风格；2.0.0 新增**电脑模式**——AI 可以看见你的电脑屏幕，并通过鼠标、键盘、打开应用等工具替你完成电脑任务；2.0.1 修复**音色不稳定**并加快语音合成；2.1.0 新增**多服务商与自定义 API**——内置 24+ 服务商预设，支持 OpenAI 兼容与 Anthropic 原生协议，可**自动获取模型列表**并**一键测试连接**，本地模型（Ollama / LM Studio / vLLM）与无需 Key 的自定义接口也能直接使用；2.2.0 新增**多鼠标并发**——AI 操作电脑时最多可同时使用 40 路鼠标（1 个主鼠标 + 39 个虚拟子鼠标），在屏幕透明浮层与实时预览中显示各自指针并并发移动、点击、拖动与滚动；2.3.0 新增**本地参考音频克隆**——上传 2–60 秒 wav/mp3/m4a/flac/ogg 参考音频（可选参考文本），在本机离线固定为命名自定义音色并持久保存，可随时试听、选用与删除；2.4.0 新增类似 OpenClaw 的**全局长期记忆与自定义人设**——跨会话记住你的身份、偏好与重要事项（自动提炼 + 显式「记住：…」），内置 5 套人设并支持自由创建角色（SOUL.md），在「设置 → 人设与记忆」中统一管理；2.5.0 新增**联网搜索**——由模型自行判断是否需要联网，搜索通过 **DeepSeek 官方通道**（Chat Completions 服务端工具 `deepseek_web_search`）完成，开启深度思考时自动升级为深度思考搜索，回答附内联引用与参考来源；2.6.0 新增**API 余额查询**、**实时 token 输出速度与提示词缓存命中率**，以及面向轻薄本的**轻量 Windows 系统语音**与**全 API 语音合成 / 语音识别**（本地 Breeze / SenseVoice 按需惰性加载）；2.7.0 新增**外观定制**——自定义背景图片、背景模糊与暗化、毛玻璃 / 液态玻璃材质、强调色、整体配色与 5 种 UI 风格（简约 / 圆润 / 纸感 / 霓虹 / 硬朗），并带来平移缩放的丝滑界面过渡；2.8.0 新增**外部 Agent 接入**（DeepSeek Harness / dsh、Codex CLI、Claude Code、Gemini CLI、OpenCode、Qwen Code 与自定义命令）与**应用自带持久 PowerShell / CMD 终端**（手动面板 + 电脑模式 `terminal_run` 工具，电脑工具增至 13 个）。

- 仓库只包含源码、脚本、测试、官网与少量截图；模型、Breeze 运行时、Electron 依赖、打包产物与安装包体积过大，已通过 `.gitignore` 排除。本地构建或从 [Releases](https://github.com/YYPDKS1/yuliao-voicechat/releases) 获取安装包。
- 完整版安装包：`release/VoiceChat-Setup-2.8.0.exe`（Windows 10/11 x64，3659346431 字节 / 约 3.41 GiB，自带 Breeze TTS 2 与 SenseVoice 模型，安装后约 4.1 GiB）
- 完整版 SHA-256：`C8B48DE9760D70E2E922F4FC6883B2077B63A954898F7EA2A875117315363DD3`（未做代码签名，SmartScreen 提示属正常）
- 轻量版安装包：`release/VoiceChat-Setup-2.8.0-Lite.exe`（143,590,006 字节 / 约 136.9 MB，不带本地语音模型，安装后约 0.45 GiB；可在应用内一键下载并在本地部署 Breeze TTS 2 与 SenseVoice，也可直接使用 Windows 系统语音或 API 语音）
- 轻量版 SHA-256：`321404FB1B480D5B53C250FFF94A377B966CB5A5BE24FBDB7940BFA52217C1E4`
- 语音合成：**Breeze TTS 2**（BreezeBlue 3B 双语自然语言音色设计模型，Q8_0 GGUF，经社区 C++ Vulkan 运行时在本机推理）
- 应用图标：黑底白色声波，与界面 Logo 一致
- 未配置代码签名：首次运行 SmartScreen 可能提示“Windows 已保护你的电脑”，点“更多信息 → 仍要运行”即可

## 交流与反馈

欢迎加开发者微信交流（添加时请备注「语聊」），也可以到 [GitHub Issues](https://github.com/YYPDKS1/yuliao-voicechat/issues) 反馈问题或提出建议。

<img src="docs/assets/wechat-qr.png" width="240" alt="开发者微信二维码：微信扫码添加开发者">

### 2.8.0 更新：外部 Agent 接入（DeepSeek Harness / Codex 等）与自带 PowerShell / CMD 终端

- **接入外部 Agent 软件**：设置新增「Agent 与终端」页，内置 DeepSeek Harness（`dsh`）、Codex CLI、Claude Code、Gemini CLI、OpenCode、Qwen Code 与「自定义 Agent」7 种选择。应用会自动探测 PATH 及常见 npm / pnpm / bun / cargo / scoop 目录中的命令是否已安装并显示版本，给出对应安装命令与官方文档链接；dsh 使用无头模式 `dsh --profile headless "{prompt}"`（需 Node.js 24.9+），Codex 使用 `codex exec --skip-git-repo-check {prompt}`。未安装的 Agent 会显示为不可用，可复制安装命令自行安装后再点「重新检测」。
- **作为语音 / 对话前端**：可设置工作目录、自定义命令（用 `{prompt}` 指定任务插入位置，未写则追加到末尾）与执行超时（15–7200 秒），并「测试连接」检查命令是否可用。启用后顶栏显示 Agent 标识、输入框横幅提示外部 Agent 正在接管对话；每条消息直接启动本机 Agent 无头子进程并把流式输出显示在聊天中，不调用内置模型 API；对话期间电脑模式与联网搜索自动暂停并提示，切回「内置模型」即恢复。若当前保存的 API Key 属于对应服务商且目标环境变量不存在，会自动注入 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY`。
- **应用自带持久终端**：输入框工具栏新增终端按钮，点击后在聊天区与输入框之间打开内嵌终端面板；支持 PowerShell 与 CMD 一键切换、与当前目录一致的启动目录、持久会话（`cd` / 环境变量保持）、中文输出、命令历史（↑ / ↓）、Enter 运行、Shift+Enter 换行、停止当前命令（含子进程）、清空与刷新，PowerShell 默认 UTF-8、CMD 使用 GBK 兼容中文。
- **AI 也能用终端**：电脑模式工具由 12 个增至 **13 个**，新增 `terminal_run`（执行命令并返回退出码、耗时与输出，支持 5–1800 秒超时与随时取消）；可在「Agent 与终端」里单独关闭「允许 AI 使用终端」。终端命令直接以当前用户权限在本机执行，请留意运行步骤。
- **数据路径**：`config.json` 新增 `agent_engine`、`agent_workspace`、`agent_command_custom`、`agent_timeout_sec`、`terminal_shell`、`terminal_cwd`、`terminal_ai_enabled`、`terminal_timeout_sec`；新增 REST `GET /api/agents`、`POST /api/agents/detect`、`POST /api/agents/test`、`GET /api/terminal/state` 与 WebSocket `terminal_exec` / `terminal_cancel` / `terminal_set_shell` / `terminal_clear`。
- **双版本安装包**：2.8.0 同时提供**完整版**（内嵌 Breeze TTS 2 约 3.4 GB 权重 + Breeze 运行时 + SenseVoice，装好即用）与**轻量版**（`VoiceChat-Setup-2.8.0-Lite.exe`，约 137 MB / 安装后约 450 MB，不含本地模型与 Breeze 运行时）。轻量版启动时若本地引擎不可用会自动切到「Windows 系统语音 + API 语音识别」或用户已配置的 API 语音，旧电脑和轻薄本也能秒开；12 个预置音色锚点仍随包附带。
- **一键下载并在本地部署模型**：轻量版在「设置 → 语音」顶部显示「本地语音模型」卡片，可分别或一键下载并部署 **Breeze TTS 2**（GGUF 权重走 ModelScope、Vulkan 运行时走 GitHub Releases，共约 3.6 GB）与 **SenseVoice** 语音识别（约 230 MB）；支持断点续传、SHA-256 校验、解压进度、实时速度与取消/重试，数据默认放在 `%LOCALAPPDATA%\VoiceChat\models`（可用环境变量 `VOICECHAT_LOCAL_MODELS_DIR` 改位置）。部署完成后后端热加载模型、自动切回 Breeze / SenseVoice 本地语音，无需重启应用。完整版在设置页对应位置显示「已随安装包内置」。
- **兼容保留**：2.7.0 外观定制、2.6.0 余额 / 实时速度与缓存命中 / 轻量语音 / API 语音、2.5.0 联网搜索、全局记忆与人设、参考音频克隆、40 路多鼠标并发与外部 Agent 以外的内置模型全部能力保持可用。

### 2.7.0 更新：外观定制与丝滑平移动效

- **背景与材质**：设置 → 通用 → 外观支持上传一张本地背景图片，并可独立调节背景模糊（0–40）与暗化（0–80）；材质可选「关闭 / 毛玻璃 / 液态玻璃」并调节强度（0–100），浅色与深色主题分别适配通透层次与高光。
- **强调色、整体配色与风格**：可从 6 套整体色调（黑白极简、奶油暖阳、清冷雾蓝、森系薄荷、紫罗兰夜、极光青）中选择，也可自定义整体色调与强调色；5 种 UI 风格（简约 / 圆润 / 纸感 / 霓虹 / 硬朗）会改变圆角、阴影、描边、字体与光效。页签切换、弹窗打开与主界面切换使用平移 + 缩放的 View Transition 过渡，并尊重「减少动态效果」系统设置。
- **设置页实时预览与还原**：在设置页改动即时预览，保存后写入 `config.json`（`appearance_bg_image`、`appearance_bg_blur`、`appearance_bg_dim`、`appearance_glass_mode`、`appearance_glass_strength`、`appearance_accent`、`appearance_palette`、`appearance_tone`、`appearance_ui_style`），取消关闭则还原为此前外观。其余 2.6.0 及更早版本的全部能力保持不变。

### 2.6.0 更新：余额查询 · 实时输出速度与缓存命中 · 轻薄本轻量语音与全 API 语音

- **API 余额查询**：在「设置 → 模型与 API」新增「API 余额」卡片，打开设置即自动查询一次（也可点「查询余额」按当前表单草稿查询），显示可用余额、赠送/充值明细、账户是否可用与更新时间。内置 DeepSeek 官方 `/user/balance`、OpenRouter `/api/v1/credits`、Moonshot `/v1/users/me/balance`、硅基流动 `/v1/user/info` 适配，其他 OpenAI 兼容服务按常见余额端点依次尝试；不支持或 Key 无效时给出明确中文原因（不报错崩溃）。
- **实时 token 输出速度**：每条助手回复下方新增统计条——流式生成时实时显示「输出速度（tok/s）」「首字延迟（ms）」与缓存检测状态；生成完成后显示最终输出速度、输出 tokens、缓存命中率与命中/总数（如 `76% · 32/42`），悬停可查看输入 / 输出 / 推理 tokens 明细。速度按实际活跃生成时间计算，不会把首字等待或工具调用等待算进去；极短回复自动退化为按估算 tokens 计算，保证读数稳定。
- **提示词缓存命中率**：兼容 DeepSeek 的 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`、OpenAI 的 `prompt_tokens_details.cached_tokens` 与 Anthropic 的 `cache_read_input_tokens` / `cache_creation_input_tokens`；无缓存字段的服务商显示「—」或流式「检测中」，不会误报。
- **轻薄本轻量本地 TTS（Windows 系统语音）**：设置 → 语音新增「语音引擎」三选一——**Breeze TTS 2 本地高质** / **Windows 系统语音（轻量本地）** / **API 语音合成**。系统语音直接调用 Windows 内置 SAPI（无需安装任何模型与显存），自动列出本机语音包并优先选择中文音色（如 Microsoft Huihui），支持选择音色、试听与语速；不启动 3.4GB Breeze 模型，内存与显存占用极低，断网可用。另有「轻薄本轻量配置」一键按钮（系统语音 + 本地识别）。
- **任意用户对接 API 做 TTS / STT**：**API 语音合成**支持任意 OpenAI 兼容 `/audio/speech` 接口（模型如 `tts-1` / `gpt-4o-mini-tts`、音色如 `alloy` / `nova`、格式 wav / mp3）；**API 语音识别**支持任意 OpenAI 兼容 `/audio/transcriptions` 接口（模型如 `whisper-1` / `whisper-large-v3`）。两项均可单独填 Base URL 与 Key，**留空则复用当前对话 API 的地址与 Key**（对话使用 Anthropic 原生协议时需单独配置；单独填写其他地址时不会沿用对话 Key）；提供草稿试听、测试连接与密钥脱敏/清除，表单改动无需先保存即可验证。
- **本地重资产引擎惰性加载**：切换为系统语音或 API 语音后，后端不再启动 Breeze TTS 2 进程并释放其占用（SenseVoice 也会在选 API 识别时不加载）；切回 Breeze / 本地识别时再按需加载。`/health` 返回 `tts_mode` / `asr_mode` / 标签，界面状态相应显示「Windows 系统语音 · 轻量」「自定义 TTS API」「SenseVoice 本地」或「自定义语音识别 API」，轻薄本无需等待 1 分钟模型加载即可开始语音聊天。
- **调用与计费边界**：API 语音合成/识别走你配置的服务商并由其计费；自动朗读（含沉浸式通话）与麦克风识别都会走所选引擎。系统语音与 API 模式不支持 Breeze 参考音频克隆与声音风格，界面会提示；切回 Breeze 后原有自定义音色仍可继续使用。
- **兼容保留**：2.5.0 的全部能力（DeepSeek 官方联网搜索、全局长期记忆与自定义人设、本地参考音频克隆、40 路多鼠标并发、24+ 服务商与自定义 API、自动获取模型列表与测试连接、Breeze TTS 2 固定音色、全屏沉浸式语音通话、随时打断、电脑模式）保持可用，旧配置默认仍为 Breeze + 本地 SenseVoice。

### 2.5.0 更新：联网搜索（DeepSeek 官方通道，模型按需判断）

- **模型自己决定要不要搜**：使用 DeepSeek 官方服务端联网工具 `deepseek_web_search`，只声明工具、不强制 `tool_choice`、不靠关键词触发。普通闲聊由模型直接作答，不产生任何搜索步骤与来源；需要最新信息时模型自行搜索并带引用回答。开启「深度思考」后自动升级为**深度思考搜索**，可在多步推理中自主搜索、打开网页、页内查找（最多约 20 次工具调用）后作答。
- **只走 DeepSeek 官方通道**：仅 DeepSeek 官方服务的 `deepseek-flash`（OpenAI 兼容协议）生效；自定义 API、其他服务商、`deepseek-v4-pro` 与 Anthropic 协议会自动跳过联网搜索且不报错（输入框按钮呈灰色，点击会提示原因）。若官方接口返回不支持联网工具的 400，应用会给出中文提示并引导切换模型或关闭联网搜索。搜索服务本身不额外计费，仅按模型 Token 计费。
- **看得见的搜索过程**：输入框工具栏新增「联网搜索」开关（默认开启，可一键关闭并持久化）；设置 → 模型与 API 中也有独立开关与说明。聊天消息内实时展示「联网搜索」活动面板——正在联网搜索 / 深度思考搜索、每次搜索的关键词、打开网页、页内查找与结果数量、失败原因；正文开始输出后自动收起，完成后面板显示「已联网搜索 · N 次搜索 · M 个来源」，可随时点开查看。
- **内联引用与参考来源**：解析官方 `annotations`（按回答的 Unicode 码点位置）在正文对应位置渲染可点击的 `[1]` `[2]` 引用角标，并在回答下方展示编号对应的「参考来源」卡片（标题、站点、摘要，点击新窗口打开）；没有引用时也会列出搜索来源。复制与朗读仍使用不含角标标记的纯文本回答。
- **沉浸式语音通话同步支持**：通话中模型按需搜索时，光球下方显示「正在联网搜索：关键词…」状态胶囊与旋转图标，搜索结果完成后继续流式字幕与本地 Breeze 朗读，随时可打断。
- **边界与隐私**：DeepSeek 官方联网工具不能与电脑模式/其他 function tools 同时声明，因此**电脑模式开启时不启用联网搜索**（按钮置灰并说明原因）；后台自动提炼长期记忆的请求绝不携带搜索工具；官方多轮规则下搜索结果不会进入后续上下文，对话历史只保留回答正文、引用来源随本机对话历史保存；搜索由 DeepSeek 服务端完成，应用不直接抓取网页。
- **后端与协议**：`config.json` 新增 `web_search_enabled`；OpenAI 兼容流式解析新增 `choice.server_tool_event`（`step_reasoning_done` / `call_started` / `call_completed`）与最终 chunk 的 `server_tool_calls` / `annotations` 归一化；WebSocket 新增 `web_search` 事件（阶段、步骤与归一化调用/来源），`chat_done` 附带官方 `server_tool_calls` 与 `annotations`。支持普通搜索、深度思考搜索、打开网页、页内查找、来源 `published_at` 与失败状态，兼容 `server_tool_event` 只出现在增量或 choice 顶层等不同的流式写法。
- **兼容保留**：2.4.0 的全部能力（全局长期记忆、自定义人设、参考音频克隆、40 路多鼠标并发、24+ 服务商与自定义 API、自动获取模型列表、测试连接、Breeze TTS 2 固定音色、全屏沉浸式语音通话、随时打断、电脑模式）保持可用。

### 2.4.0 更新：全局长期记忆与自定义人设

- **类似 OpenClaw 的全局长期记忆**：记忆保存在 `<数据目录>/memory/memories.json`，并实时同步一份人类可读的 `memory/MEMORY.md`。每轮对话（文字、沉浸式语音通话与电脑模式）都会自动把相关记忆注入系统提示词，让 AI 跨会话记得你是谁、你的偏好和重要事项。
- **自动提炼 + 显式记住**：普通聊天结束后在后台用当前模型提炼长期信息（分类、去重、合并更新，不阻塞回复；电脑模式不做自动提炼）；在聊天中直接说「记住：我周末喜欢去拍照」会立即写入，不额外调用模型。记忆默认开启并有独立开关，可在「设置 → 人设与记忆」中关闭自动记住或整个记忆功能。
- **完整的记忆管理**：设置页支持手动添加（分类、置顶）、按关键词搜索、置顶/取消置顶、内联编辑、单条删除与一键清空全部；每条记忆带有分类（用户画像 / 偏好 / 重要事项 / 关系 / 习惯 / 其他）与来源（手动添加 / 自动提炼 / 显式记住）徽标。最多保存 200 条、单条 300 字，自动去重；每轮注入预算为 1800 字 / 24 条（置顶优先）。
- **自定义人设（SOUL.md）**：内置 5 套只读人设——默认语聊助手、晚晚（成熟御姐）、南栀（治愈陪伴）、小满（元气活泼）、书言（儒雅理性）；可一键复制内置人设或从零新建自定义人设（名称、一句话标签、简介、性格与设定、说话方式、角色边界、开场白），最多 50 个，支持编辑与删除。当前人设实时同步为 `personas/SOUL.md`，并注入每轮对话、语音通话与电脑模式的系统提示词。
- **界面联动**：选择非默认人设后，空状态首屏会显示人设标签、专属开场白与简介，顶栏显示当前人设徽标与「记忆 N」徽标，点击即可打开「人设与记忆」设置；记忆新增/更新/删除后顶栏记忆数与设置页即时刷新，并弹出「已记入长期记忆：…」提示。删除当前启用的自定义人设会自动回退到默认人设，记忆不受影响。
- **隐私与持久化**：记忆、人设与 SOUL.md / MEMORY.md 镜像全部只保存在本机数据目录；`GET/POST/DELETE /api/memory`、`PUT/DELETE /api/memory/{id}`、`GET/POST /api/personas`、`PUT/DELETE /api/personas/{id}` 均在本地鉴权下提供，WebSocket 新增 `memory_updated` 事件。重启应用后记忆与人设保持可用。
- **兼容保留**：2.3.0 的全部能力（本地参考音频克隆、40 路多鼠标并发、24+ 服务商与自定义 API、自动获取模型列表、测试连接、Breeze TTS 2 固定音色与 12 种预设音色、7 种声音风格、全屏沉浸式语音通话、随时打断、电脑模式）保持可用。

### 2.3.0 更新：本地参考音频克隆（自定义音色）

- **参考音频克隆**：在「设置 → 语音 → 我的自定义音色」上传一段 2–60 秒参考音频（支持 wav / mp3 / m4a / flac / ogg，文件不超过 30 MB），填写 1–24 字的音色名称，可选填写参考文本（留空时由本机 SenseVoice 自动识别）；点击「保存为自定义音色」后，全程在本机离线调用 Breeze TTS 2 的 `/v1/voices` 接口，把参考音频固定为可复用的 `.breeze` 声纹锚点并立即持久保存，不经过任何云端接口。
- **持久保存与自动回退**：自定义音色元数据保存在 `<数据目录>/voices/voices.json`，参考音频归一化为 24 kHz 单声道 16-bit WAV 保存在 `voices/audio/<id>.wav`（ID 形如 `custom_3f9a1c2b7d`），最多 50 个；所选自定义音色被删除时会自动回退到默认音色「知夏」并保存配置。重启应用后音色仍在，Breeze 锚点若丢失会用已保存的参考音频自动重建。
- **试听、选用与删除**：自定义音色卡片支持一键试听（叠加当前声音风格）、单选启用与内联二次确认删除；删除时同步清理元数据、本地参考音频与 Breeze 锚点文件。选中参考克隆音色时，设置页下方的「自定义音色描述」不会再覆盖参考音频，只保留 7 种声音风格作为表演/语气指导。
- **前后端一致**：`GET /api/voices/custom`、`POST /api/voices/custom`、`DELETE /api/voices/custom/{voice_id}`；`/api/config` 同时返回 `custom_voices` 与当前 `voice_id`。普通朗读、流式分句、重新生成与沉浸式语音通话全部使用同一参考克隆锚点，不会退回旧的音色设计模式。
- **输入校验**：自动检测过短（<2 秒）、过长（>60 秒）、几乎静音、损坏音频、名称重复（不区分大小写）、超出 50 个上限与参考文本超过 500 字等情况，并给出明确的中文错误提示。
- **兼容保留**：2.2.0 的全部能力（40 路多鼠标并发、24+ 服务商与自定义 API、自动获取模型列表、测试连接、Breeze TTS 2 固定音色、沉浸式语音通话、随时打断、电脑模式）保持可用；12 种预设音色与 7 种声音风格不变。

### 2.2.0 更新：多鼠标并发（最多 40 路：1 主 + 39 虚拟子鼠标）

- **40 路鼠标通道**：电脑模式新增多鼠标通道模型——`main` 是主鼠标（驱动系统真实光标），`sub-1` … `sub-39` 是最多 39 个虚拟子鼠标，各有独立坐标、颜色、标签、忙碌/按下状态与最近动作。任务开始时自动重建子鼠标通道，`mouse_channels` 工具可随时查看、配置（`sub_count` 0–39）或重置全部通道；超过 40 路的请求会被明确拒绝。
- **真正的并发移动**：新增 `multi_mouse` 工具，可一次提交最多 40 个动作（`move` / `click` / `drag` / `scroll`），同一批里每个通道只能出现一次；后端用线程池同时启动所有通道，主鼠标移动直接驱动系统光标，子鼠标移动沿各自轨迹并发推进（带 55 ms 节流的状态推送），返回 `results`、`elapsed_ms`、`max_concurrency`、`channels_used`、`limit` 与全部通道状态。
- **单鼠标工具也支持子鼠标**：`mouse_click`、`mouse_drag`、`mouse_scroll` 均新增可选 `mouse` 参数（可为 `sub-N` 或整数 0–39），不传时保持原有主鼠标行为与结果文案完全兼容；子鼠标点击/拖动/滚动时会在 Win32 底层手势锁内保存、注入并恢复物理光标位置，不会抢走主鼠标，也不会让多个点击互相穿插。
- **看得见每一只鼠标**：右下角实时预览浮层新增「主 1 + 子 N / 40 路」徽标，并在截图上叠加彩色主/子鼠标指针与「主」「子1…」标签（忙碌时高亮，按下时缩小）。同时在桌面上创建一个透明、无边框、点击穿透、鼠标穿透、不可聚焦、置顶且被系统捕获排除（`setContentProtection`）的多鼠标浮层窗口，按物理屏幕坐标显示最多 39 个虚拟子鼠标；多显示器与高 DPI 使用 `screen.screenToDipPoint` 换算，截图里不会出现浮层自身。
- **随时停止与干净取消**：取消任务时会中断所有正在移动的通道、等待底层鼠标手势锁（有超时，不会卡死），释放仍按下的鼠标按键与修饰键，清空全部通道的按下/忙碌状态并推送最终状态；被中断的移动与拖动会停在当前位置，不再跳到终点。
- **兼容保留**：2.1.0 的全部能力（24+ 服务商与自定义 API、自动获取模型、测试连接、Breeze TTS 2 固定音色、沉浸式语音通话、随时打断、电脑模式看屏与 10 个基础操作）保持可用；电脑工具总数由 10 增至 12（新增 `multi_mouse` 与 `mouse_channels`），工具说明已同步更新。

### 2.1.0 更新：多服务商 · 自定义 API · 自动获取模型 · 测试连接

- **内置 24+ 服务商预设**：DeepSeek、OpenAI、Anthropic Claude（原生 Messages 协议）、Google Gemini、xAI Grok、Groq、OpenRouter、Together AI、Fireworks AI、DeepInfra、Mistral AI、Perplexity、硅基流动 SiliconFlow、阿里云百炼（通义千问）、月之暗面 Kimi、智谱 BigModel、火山方舟（豆包）、百度智能云千帆、腾讯混元、MiniMax、讯飞星火、阶跃星辰、零一万物、百川智能、Ollama、LM Studio、vLLM 与自定义 API。
- **两种协议**：OpenAI 兼容（`/chat/completions`，覆盖绝大多数服务商、中转与自建接口）与 Anthropic 原生（`/v1/messages`，支持流式文本 / 思考 / 工具调用，电脑模式同样可用）；自定义 API 可自由填写 Base URL 并切换协议。
- **自动获取模型列表**：在「设置 → 模型与 API」点击「获取模型列表」，按当前填写的服务商、地址和 Key 实时读取服务商模型并填充下拉列表；Anthropic 自动分页，支持 `data` / `models` / `result` / `items` 等多种返回格式，去重并把当前模型排在前面；读取失败时回退显示该服务商常用模型（DeepSeek 等），也可以继续手动输入模型名。
- **测试连接**：用当前草稿配置（无需先保存）发送一条极短的对话请求验证地址、Key 与模型是否可用，返回具体成功或错误原因；兼容 OpenAI 推理模型（`max_completion_tokens` 自动重试）。
- **旧版配置自动迁移**：旧版只有 Base URL 的配置按地址推断服务商（DeepSeek 官方 → DeepSeek，Anthropic 地址 → Anthropic 原生，其余 → 自定义 API），原有 Key 与模型设置不丢失。
- **Key 安全隔离**：切换服务商 / 修改 Base URL / 切换协议后，草稿不会携带旧接口保存的 Key；保存时若未填写新 Key 会自动清除旧 Key。Ollama、LM Studio、vLLM 与自定义 API 可不填 Key 直接使用，不再被 Key 弹窗拦截。
- **模型菜单与文案**：非 DeepSeek 服务商时顶栏模型菜单显示「服务商 · 当前模型」，设置入口统一为「模型与 API 设置」；空状态、Key 弹窗、电脑模式弹窗与浮层、通话顶栏都会随服务商动态显示名称（DeepSeek 下保持原有展示）。
- **兼容保留**：DeepSeek 继续使用思考开关、思考强度与流式用量统计；其他 OpenAI 兼容服务商不会收到 DeepSeek 专属字段，Anthropic 原生协议自动关闭工具调用轮次的扩展思考保证电脑模式稳定。

### 2.0.1 更新：固定音色，声音不再忽变

- **问题原因**：Breeze TTS 2 是“音色设计”模型——每次请求只凭文字描述和随机噪声重新“设计”一个声音，并没有固定的说话人。此前每次朗读都把“音色描述 + 风格提示”作为描述直接送进模型：流式回复会被拆成多段 TTS 请求（第一句 + 后续合并段落），每段、每条回复、每次试听都会重新设计一次音色，所以听起来音色、年龄感、音质会飘；而且每次都要走较慢的设计推理。
- **修复方式**：现在每个基础音色只“定妆”一次，并保存为 Breeze 的固定音色锚点（`voices-dir` 下的 `<id>.breeze`）：
  - 12 个预设音色的锚点已经提前生成并随安装包内置，首次启动自动安装到 `%LOCALAPPDATA%\VoiceChat\engine\breeze-voices`；首次合成不需要现场设计，直接使用固定音色。
  - 自定义音色描述在首次试听/朗读时自动生成一次锚点并持久化；同一段描述之后的所有请求共用这个锚点。修改描述会生成新的音色锚点，清空自定义描述则回到所选预设音色的锚点。
  - 正式合成时只传 `voice_id`：选择「自然」风格时是纯音色克隆；选择其他声音风格时，风格提示只作为“表演/语气指导”，不再改变说话人音色。预设试听、普通文字朗读、流式分句、重新生成、沉浸式语音通话全部共用同一个锚点，音色保持一致。
  - 生成锚点失败时会自动回退到旧的设计模式，保证仍能出声，并在日志里记录警告。
- **额外收益**：预设音色不再每次走慢速的设计推理，合成速度从约 0.1× 实时提升到约 1.2–1.4× 实时（本机实测），首句出声更快；只有第一次使用全新自定义音色描述时需要额外几秒生成锚点。
- 如果升级后想彻底重建本地音色缓存，删除 `%LOCALAPPDATA%\VoiceChat\engine\breeze-voices` 后重启应用即可（预设锚点会重新从安装目录同步）。

### 2.0.0 更新：电脑模式

- **让 DeepSeek 看见屏幕**：开启电脑模式后，发送任务时应用会截取当前显示器画面（默认主显示器，多显示器可让模型切换）；每执行一步电脑操作后自动重新截图，把最新画面连同操作结果一起交给 DeepSeek 判断下一步。默认对话模型升级为支持图片与工具调用的 `DeepSeek V4.1 Flash`；如果当前选中了不支持看图的 `DeepSeek V4 Pro · 思考`，开启电脑模式时会自动切换到 `DeepSeek V4.1 Flash` 并提示。
- **让 DeepSeek 操作电脑（2.2.0 升级为 12 个工具、40 路多鼠标）**：内置 12 个电脑工具——`screenshot`（重新截图/切换显示器）、`mouse_click`（左/右/中键、双击、三击，可指定主/子鼠标）、`mouse_drag`（拖动）、`mouse_scroll`（滚轮滚动）、`multi_mouse`（最多 40 路鼠标并发执行 move/click/drag/scroll）、`mouse_channels`（查看/配置/重置主鼠标与虚拟子鼠标通道）、`type_text`（直接输入中英文/数字/符号/换行）、`press_key`（单键与组合键，如 `ctrl+c`、`alt+tab`、`win+r`）、`list_windows`（列出可见窗口）、`focus_window`（切换窗口到前台）、`launch_app`（打开应用、文件、网址与系统设置）、`wait`（等待界面响应）。多步任务会自动循环「观察截图 → 调用工具 → 再观察」，最多 30 步，最后用自然语言总结结果。
- **开启前确认与实时可见**：点击输入框下方「电脑模式」按钮会先弹出确认说明（会看屏幕、会操作鼠标键盘、可随时停止），确认后才开启；开启后输入框上方常驻醒目横幅与 `Ctrl+Alt+Esc 紧急停止` 提示。文字任务运行时右下角出现实时浮层：显示最新截图缩略图、当前步骤与状态、步骤计数以及红色「停止」按钮；回复中会保存可折叠的「电脑操作」步骤面板（每一步的名称、耗时与失败原因）。
- **语音通话中同样可用**：开启电脑模式后进入沉浸式语音通话，直接说出任务（例如“帮我打开计算器算一下 12 乘 34”），通话界面会进入“正在操作电脑…”状态，在光球旁显示最新屏幕截图画中画与当前步骤；说话/思考/操作电脑过程中都可以随时开口打断、点击「打断」或按 `Esc`。
- **随时紧急停止**：任务进行中点击浮层/通话里的停止按钮、按 `Esc`，或在任意窗口按全局快捷键 **`Ctrl+Alt+Esc`**，都会立即取消当前任务并释放鼠标按键与修饰键；断线、取消或异常时后端会主动释放 Shift/Ctrl/Alt/Win 等按键，避免卡键。
- **安全提醒**：截图会发送给你配置的 DeepSeek 接口用于识别界面；开启前请先关闭屏幕上的密码、验证码等敏感内容。应用在系统提示词中约束模型：删除/覆盖文件、发送消息或邮件、付款下单、修改账号密码或系统设置等不可逆或影响他人的操作必须先向你说明并等待确认，且绝不输入密码、验证码、银行卡等敏感信息。电脑模式仍处于辅助操作阶段，建议运行任务时留意屏幕，不要离开。
- 保留 1.3.0 的全部能力：免点击随时语音打断（barge-in）、流式分句朗读、12 音色 / 7 风格 / 语速预设、全屏沉浸式语音通话、黑白极简浅色/深色界面、麦克风三档采集回退与分因提示。

---

## 1. 安装与首次使用

1. 从 [Releases](https://github.com/YYPDKS1/yuliao-voicechat/releases/latest) 下载 `VoiceChat-Setup-2.8.0.exe.001`、`VoiceChat-Setup-2.8.0.exe.002` 与 `Join-VoiceChat-Installer.ps1`，放在同一目录后运行：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\Join-VoiceChat-Installer.ps1
   ```

   脚本会合并分卷并校验 SHA-256，生成 `VoiceChat-Setup-2.8.0.exe`。也可以直接使用本机构建好的 `release/VoiceChat-Setup-2.8.0.exe`。双击安装包，按向导选择安装目录（支持中文路径；可勾选创建桌面快捷方式）。安装完成后会生成桌面 / 开始菜单快捷方式「语聊」，可勾选立即运行。
   - 预留约 8 GB 磁盘空间（安装目录约 4.1 GB + 安装包临时文件）。
   - **轻量版（不带模型，约 137 MB）**：直接安装 `VoiceChat-Setup-2.8.0-Lite.exe`，安装后约 450 MB。首次启动会使用 Windows 系统语音或你已配置的 API 语音；需要本地 Breeze TTS 2 / SenseVoice 时，在「设置 → 语音 → 本地语音模型」点击「一键下载并部署」即可在应用内下载、校验并热加载模型（Breeze 约 3.6 GB + SenseVoice 约 230 MB，默认保存到 `%LOCALAPPDATA%\VoiceChat\models`，可用 `VOICECHAT_LOCAL_MODELS_DIR` 指定其它位置）。
2. 首次启动默认使用 DeepSeek；如果尚未配置 API Key，会自动弹出「连接 DeepSeek」对话框：粘贴你自己的 DeepSeek API Key（`sk-...`）并点「保存并开始」。
   - 还没有 Key：点对话框里的「获取 DeepSeek API Key」或访问 <https://platform.deepseek.com/api_keys> 创建。
   - 使用其他服务商或本地模型：点「稍后再说」，打开左下角「设置 → 模型与 API」，在「服务商」下拉中选择（也可选「自定义 API」填写任意 Base URL），点「获取模型列表」选择模型，再点「测试连接」确认后保存即可。
   - Ollama / LM Studio / vLLM 与无需鉴权的自定义 API 可直接留空 Key；保存前不会弹 Key 拦截。
3. 等待左下角变为「本地语音引擎就绪」后即可使用：
   - **首次启动**：Breeze TTS 2 需要编译 Vulkan 着色器并预热模型，约需 1 分钟（本机实测约 50 秒）；之后每次启动约 6–10 秒就绪。
   - **文字聊天**：在底部输入框输入内容，按 Enter 发送，Shift+Enter 换行。
   - **语音聊天**：点输入框左侧麦克风按钮开始说话；说完停顿约 1.5 秒会自动结束录音（可在设置里关闭），识别完成后自动发送并语音播报回复。
   - **沉浸式语音通话**：点输入框左下角的「语音通话」按钮（或首页的「打个语音电话」卡片）进入全屏通话。像打电话一样直接说，停顿约 0.7 秒自动发送；DeepSeek 回复会边生成边显示为字幕并分句朗读。**思考或说话时直接开口就能打断**（免点击，默认开启），也可以点光球或右侧「打断」按钮；识别中同样可以打断，聆听中点击光球会「立即说完」马上提交。朗读结束后自动重新聆听，连续对话；也可以「暂停 / 继续」，点红色挂断按钮或按 `Esc` 返回聊天；通话记录会完整保存在当前会话中。
   - **联网搜索**：默认开启，直接正常提问即可——模型会自己判断是否需要联网；需要时输入框上方会出现「联网搜索」状态面板，回答中带可点击的 `[1]` 引用角标并在下方列出参考来源。点击输入框下方「联网搜索」按钮可随时关闭/开启；仅 DeepSeek 官方 `deepseek-flash` 可用，开启「深度思考」后自动升级为深度思考搜索；电脑模式开启时不启用。
   - **电脑模式**：点输入框下方「电脑模式」按钮（显示器图标），阅读确认说明后点「开启电脑模式」。开启后直接发送或说出任务即可，例如“打开计算器，帮我算 128 乘以 36”“在画图里画一个红色圆圈”“打开设置里的蓝牙页面”。任务运行中右下角会显示实时截图与步骤，随时可点「停止」或按 `Ctrl+Alt+Esc` 中止；再点一次「电脑模式」按钮即可关闭。
   - 每条回复下方支持「复制 / 朗读（停止朗读）/ 重新生成」。

- 对话与电脑模式需要连接你配置的模型服务（联网服务商会产生对应 API 额度消耗）；默认的本地语音识别与语音朗读在本机离线完成，语音数据不会上传。若在「设置 → 语音」主动选择 API 语音合成 / 识别，对应音频会发送到你填写的语音服务地址（留空则复用当前对话服务商）并由其计费；选择 Windows 系统语音或外部 Agent 时按其各自方式处理。开启「自动记住对话要点」后，聊天结束时会额外用当前模型在后台提炼长期记忆（同样只发送对话文本到你配置的模型接口，不携带搜索工具）；长期记忆与人设文件只保存在本机。联网搜索走 DeepSeek 官方通道：开启联网搜索且使用 `deepseek-flash` 时，模型会自行判断是否在请求中声明官方 `deepseek_web_search` 工具，搜索关键词与结果由 DeepSeek 服务端处理，应用只把回答正文、引用与来源保存在本机对话历史中，不直接抓取网页。

## 2. 功能一览

- **联网搜索（2.5.0，DeepSeek 官方通道）**：
  - **按需搜索**：向 DeepSeek 官方 Chat Completions 声明服务端工具 `deepseek_web_search`（不设置 `tool_choice`），由模型自行判断是否搜索、搜什么；普通问题不搜索。开启深度思考后自动升级为深度思考搜索，可多步搜索、打开网页与页内查找。
  - **可用条件**：仅 DeepSeek 官方服务的 `deepseek-flash` 模型（OpenAI 兼容协议）启用；自定义 API / 其他服务商 / Pro / Anthropic 自动跳过且不报错，输入框开关呈灰色并说明原因。服务端返回联网工具不支持错误时映射为中文提示。
  - **开关与入口**：输入框工具栏「联网搜索」按钮（默认开启，可一键开关并持久化到 `config.json` 的 `web_search_enabled`）；「设置 → 模型与 API」中同样提供开关与说明；电脑模式开启时按钮置灰并提示不可用。
  - **搜索过程面板**：消息中实时显示「正在联网搜索 / 正在深度思考搜索」、搜索关键词、打开网页、页内查找、结果数量与失败原因；正文开始时自动收起，结束后摘要显示搜索次数、来源数与「已联网搜索」。沉浸式语音通话中显示「正在联网搜索：…」状态胶囊。
  - **引用与参考来源**：官方 `annotations` 按 Unicode 码点位置渲染为正文内联 `[1]` `[2]` 引用角标（点击新窗口打开），回答下方展示编号「参考来源」卡片（标题、站点、摘要与 URL）；没有引用时也列出搜索来源。复制与朗读使用不含角标标记的原始正文。
  - **边界**：DeepSeek 官方联网工具不能与电脑模式的 function tools 同时声明，电脑模式运行时自动不启用搜索；后台记忆提炼请求不携带任何搜索工具；官方多轮规则下搜索结果不进入后续上下文，后续仅发送回答正文。
- **全局长期记忆与自定义人设（2.4.0）**：
  - **跨会话记忆**：记忆保存在 `memory/memories.json` 并同步生成 `memory/MEMORY.md`；每轮文字对话、语音通话与电脑模式都会把当前记忆注入系统提示词。支持置顶、6 类分类、搜索、内联编辑、删除与清空全部，最多 200 条、单条 300 字。
  - **自动提炼与显式记住**：普通聊天结束后由当前模型在后台提炼「我叫什么、喜欢什么、有什么重要事项」等长期信息并去重合并（不阻塞回复，电脑模式不自动提炼）；说「记住：……」立即写入。记忆总开关与自动记住开关位于「设置 → 人设与记忆」。
  - **内置 5 套人设 + 自建角色**：内置默认语聊助手、晚晚（成熟御姐）、南栀（治愈陪伴）、小满（元气活泼）、书言（儒雅理性），可复制后修改；自定义人设可填写名称、标签、简介、性格与设定、说话方式、角色边界与开场白，最多 50 个，支持编辑与删除。当前人设同步为 `personas/SOUL.md`；删除当前启用的自定义人设自动回退默认人设。
  - **界面联动**：非默认人设会在空状态显示专属开场白与简介，顶栏显示人设徽标与「记忆 N」；新增/更新记忆时弹出提示并实时刷新计数。所有记忆与人设数据只保存在本机。
- **多服务商与自定义 API（2.1.0）**：
  - **内置服务商**：DeepSeek、OpenAI、Anthropic Claude（原生）、Gemini、xAI Grok、Groq、OpenRouter、Together AI、Fireworks AI、DeepInfra、Mistral AI、Perplexity、硅基流动、阿里云百炼、月之暗面 Kimi、智谱 BigModel、火山方舟、百度千帆、腾讯混元、MiniMax、讯飞星火、阶跃星辰、零一万物、百川、Ollama、LM Studio、vLLM、自定义 API。
  - **协议与地址**：每个服务商内置官方 Base URL 与协议；Anthropic 走原生 `/v1/messages`（`x-api-key` 鉴权、流式 thinking / text / tool_use），其余走 OpenAI 兼容 `/chat/completions`；自定义 API 可填写任意 Base URL（支持带 query 的 Azure 风格地址）并选择 OpenAI 兼容或 Anthropic 原生协议。
  - **自动获取模型列表**：设置页「获取模型列表」实时请求服务商 `/models`（Anthropic `/v1/models` 自动分页），下拉选择后自动填入模型名；失败时回退显示常用模型（如 DeepSeek 的 3 个预设），支持 datalist 和手动输入。
  - **测试连接**：不保存草稿也能测试当前服务商、地址、Key 与模型，自动适配 OpenAI 推理模型的 `max_completion_tokens`；测试结果与应用内报错都会显示对应服务商名称。
  - **Key 安全**：测试与获取模型列表的草稿只在服务商 + 协议 + Base URL 与已保存配置完全一致时复用已保存 Key；切换接口保存且未填写新 Key 时自动清除旧 Key；本地与自定义服务商可留空 Key。
- **DeepSeek 流式对话**：内置 3 个预设——`DeepSeek V4.1 Flash`（快速、非思考，支持看图与电脑操作）、`DeepSeek V4.1 Flash · 思考`（先思考再行动，支持看图与电脑操作）、`DeepSeek V4 Pro · 思考`（更强推理，不支持看图与电脑模式）；使用其他服务商时可在设置中填写模型名、开关深度思考、调节温度与系统提示词，并自动获取模型列表与测试连接。旧版配置里的 `deepseek-v4-flash` 会自动迁移为 `deepseek-flash`。
- **电脑模式（屏幕视觉 + 电脑操作）**：
  - **屏幕理解**：每次任务先附上初始屏幕截图；模型每调用一次电脑工具，后端执行后立即重新截图并把最新截图带回下一轮。支持多显示器（截图工具可指定显示器编号），坐标统一换算为当前截图分辨率，兼容高 DPI 缩放。
  - **12 个电脑工具**：`screenshot`、`mouse_click`、`mouse_drag`、`mouse_scroll`、`multi_mouse`、`mouse_channels`、`type_text`、`press_key`、`list_windows`、`focus_window`、`launch_app`、`wait`。输入文字通过 `SendInput` 的 Unicode 事件直接注入，中文无需切换输入法；打开新应用后会自动检测新窗口并切到前台，方便后续输入。
  - **多鼠标并发（2.2.0）**：最多 40 路鼠标通道 = 1 个主鼠标（系统真实光标）+ 39 个虚拟子鼠标（`sub-1`…`sub-39`）。`multi_mouse` 可一次并发执行最多 40 个 `move/click/drag/scroll` 动作并统计并发数、耗时与各通道结果；单鼠标工具也接受 `mouse` 参数以指定主/子鼠标。子鼠标拥有独立虚拟坐标与颜色标签，显示在右下角实时预览和桌面透明点击穿透浮层上（不进入截图）；点击/拖动/滚动等底层 Win32 注入会串行执行并在结束后恢复物理光标位置，主鼠标不会被抢走。`mouse_channels` 支持列出、配置 `sub_count`（0–39）与重置通道。
  - **执行过程透明**：右下角「{服务商} 正在操作电脑」浮层实时显示最新截图缩略图、步骤数、当前步骤与停止按钮；消息中的「电脑操作」面板按顺序列出每一步、耗时与错误；最终回复带有「电脑模式」标签。
  - **流式与思考兼容**：电脑模式支持 `DeepSeek V4.1 Flash · 思考` 的思考过程与多步工具调用；思考内容、`reasoning_content`、流式拼接的 `tool_calls` 都能正确回传。视觉/工具不支持、电脑模式不可用、模型切换等都有明确的状态与提示。
  - **安全控制**：开启前确认弹窗、常驻横幅、全局紧急停止 `Ctrl+Alt+Esc`、任务取消时清理按键状态；系统提示词要求模型对删除、发送、付款、改密码/系统设置等敏感或不可逆操作先征得你的确认。
- **沉浸式语音通话（ChatGPT 同款体验）**：
  - **全屏沉浸界面**：深色纯黑背景 + 单色液态光球，聆听时会跟随真实麦克风音量起伏，思考 / 说话 / 操作电脑时有呼吸与声波脉冲；顶部显示当前模型与音色，保留窗口控制按钮。
  - **连续对话循环**：聆听 → 本地识别 → DeepSeek 流式回复（字幕实时跟上）→ 本地 Breeze 朗读 → 自动重新聆听；通话模式强制自动朗读与自动续听，不受普通「自动朗读」开关影响（仍使用设置里的音色、语速与自定义音色描述）。
  - **随时打断（barge-in）**：思考或说话中**直接开口即可打断**（连续语音约 0.3 秒触发，带 0.6 秒预录缓冲，不会漏掉开头；提示“已打断，请继续说…”后停顿约 0.7 秒自动提交下一轮）。识别中可点光球/「打断」取消本次识别并重新聆听；聆听中点击光球可「立即说完」立即提交；思考/说话/电脑操作中也可点光球或「打断」；「暂停 / 继续」随时开关麦克风。免点击打断可在「设置 → 语音」关闭。
    - 免点击打断依赖系统回声消除：建议佩戴耳机或在「设置 → 语音」关闭该开关（关闭后仍可手动点击打断）。
  - **语音里用电脑模式**：开启电脑模式后进入通话，说出的任务会以电脑模式执行；通话界面切换为“正在操作电脑…”并显示最新屏幕截图画中画与当前步骤，完成后用语音总结结果并继续聆听。
  - **实时字幕**：区分「你」与「助手」，识别结果出现即时上屏，回复逐字流式显示；左下角可一键隐藏 / 显示字幕。
  - **错误恢复**：麦克风、识别、网络或语音合成出错时会停在错误卡片，可直接「重试」或一键「打开声音设置」；`Esc` 或红色挂断按钮结束通话并返回聊天。
- **响应更快**：流式分句朗读（第一句完整即开始合成，不等整段结束）、通话常开麦克风 + 复用音频上下文、0.28 秒预缓冲、通话专用口语化提示词（首句尽量不超过 25 字、不用 Markdown）。
- **思考过程面板**：思考模型输出的思考内容实时流式展示，正文开始输出后自动收起，可随时手动展开/折叠。
- **本地语音识别（SenseVoice）**：离线识别中文、英文、日语、韩语、粤语，自动添加标点与数字规整；可指定识别语言（默认自动识别）。
- **本地语音合成（Breeze TTS 2）**：
  - **12 个预设音色**（6 女声 + 6 男声，设置页可按「全部 / 女声 / 男声」筛选并显示风格标签）——
    - 女声：**晚晚**（成熟御姐·磁性陪伴）、**小满**（元气甜妹·活泼甜美）、**南栀**（治愈电台·安静陪伴）、**晴川**（知性主播·干练清晰）、**晓晴**（温柔自然·日常治愈）、**知夏**（清亮知性·从容，默认）；
    - 男声：**北辰**（深夜磁性·沉稳）、**阿野**（阳光少年·活力）、**书言**（儒雅学者·温和知性）、**老周**（豪爽大叔·爽朗厚实）、**沉舟**（沉稳低沉·可靠）、**临风**（清朗温和·阳光）。
    - 每个音色由一段中文自然语言音色描述驱动，设置页支持一键试听；试听会按当前选中的「声音风格」合成。
  - **7 种声音风格**：自然（不额外修饰）、温柔、活泼、沉稳、治愈、深夜电台、元气——可叠加在任意预设音色或自定义音色描述之上，立即试听、保存生效；通话顶栏显示「音色名 · 风格名」。
  - **自定义音色描述**：在「设置 → 语音 → 自定义音色描述」中用自己的话描述想要的声音（音色、年龄、语气、语速、情绪等，最多 600 字），例如“一位成熟知性的女性，声音低沉有磁性，语速从容，语气温柔而笃定。”；可点「试听自定义音色」立即试听（同样叠加当前风格）。保存后它会覆盖上方所选的预设音色或参考克隆音色，留空即恢复所选音色原有的声音。
  - **本地参考音频克隆（2.3.0）**：在「设置 → 语音 → 我的自定义音色」上传一段 2–60 秒参考音频（wav / mp3 / m4a / flac / ogg，≤30 MB），填写名称（1–24 字）与可选参考文本；浏览器端自动重采样为 24 kHz 单声道 WAV，后端调用 Breeze TTS 2 `/v1/voices` 在本机离线固定 `.breeze` 锚点并持久保存参考音频与元数据（最多 50 个）。卡片支持试听、选用与内联确认删除；选中参考克隆音色时，下方「自定义音色描述」留空只做纯克隆，已有描述不会覆盖参考音频，声音风格仍可作为表演指导叠加。参考文本留空时由本机 SenseVoice 自动识别。
  - **流式分句朗读**：DeepSeek 回复生成第一个完整句子（或满 26 字在逗号处切分）就立即发起首个合成请求，后续文本合并（单请求最多 320 字）在上一个请求完成后顺序发送；服务端按句切分并条件化保持音色一致，WebSocket 逐块返回音频；前端预缓冲约 0.28 秒后开始播放，边生成边朗读。
  - **朗读语速（播放倍速）**：0.6×–1.8×，作为播放倍速生效，不重新合成；设置页提供 0.85× 舒缓 / 1.0× 自然 / 1.15× 轻快 / 1.3× 快速 / 1.5× 极速 快捷预设。
  - **随时语音打断（免点击）**：设置页独立开关，默认开启；关闭后仍支持点击光球 /「打断」按钮手动打断。
- **免手操作**：自动朗读回复、识别后自动发送、说完自动结束录音（均可单独关闭）；录音时可用取消 / 完成按钮手动控制。
- **会话与界面**：黑白极简 + 浅色 / 深色主题、自绘无边框窗口、可折叠侧边栏、历史会话按「今天 / 昨天 / 更早」分组、删除支持撤销、流式停止与重新生成、错误提示卡片与重试、JSON/代码块 Markdown 渲染。
- **本地优先**：对话历史与主题保存在本机浏览器存储中；API Key 与语音设置保存在数据目录的 `config.json` 中，不会上传到任何第三方服务。

## 3. 数据与隐私

| 内容 | 位置 |
| --- | --- |
| 对话历史、界面主题 | 本机应用数据（Electron 用户数据目录下的本地存储） |
| API Key、模型与语音配置 | `%APPDATA%\VoiceChat\data\config.json`（仅存于本机） |
| 后端运行日志 | `%APPDATA%\VoiceChat\logs\backend.log`（可在设置 → 通用 → 查看运行日志） |
| 本地模型 | 安装目录 `resources\models\`（SenseVoice 约 229 MB + Breeze TTS 2 权重约 3.4 GB） |
| 参考克隆音色 | `%APPDATA%\VoiceChat\data\voices\voices.json` 与 `voices\audio\<id>.wav`（24 kHz 单声道参考音频；Breeze 锚点在 `%LOCALAPPDATA%\VoiceChat\engine\breeze-voices\<id>.breeze`） |
| 全局长期记忆 | `%APPDATA%\VoiceChat\data\memory\memories.json` 与可读镜像 `memory\MEMORY.md`（仅存本机） |
| 自定义人设 | `%APPDATA%\VoiceChat\data\personas\personas.json` 与当前人设镜像 `personas\SOUL.md`（仅存本机） |
| Breeze 推理运行时 | 安装目录 `resources\breeze\`（`breeze-server.exe`、`libbreeze.dll` 等，约 115 MB） |

- 因 sherpa-onnx 与 Breeze 运行时无法直接加载中文路径，安装目录含中文时，首次启动会在 `%LOCALAPPDATA%\VoiceChat\engine\` 下为模型与运行时建立目录联接（junction，不额外占用磁盘空间）；若目录联接创建失败会退回复制到本机目录。
- 录制与播放过程中产生的临时音色文件位于 `%LOCALAPPDATA%\VoiceChat\engine\breeze-voices`。
- 语音识别：只在本机把麦克风音频交给 SenseVoice 转文字。
- 语音合成：只在本机由 Breeze TTS 2 合成音频（后端通过 `127.0.0.1` 随机端口的本地子进程推理）并播放，不经过网络。
- 模型服务请求：只发送最近的对话文本（不含音频），发送到你当前配置的服务商 Base URL；电脑模式下会把当前显示器截图（JPEG 压缩，默认最长边 1600 像素）连同任务文本和工具结果发送到该服务商地址；截图只保留在当前任务内存中用于多轮观察与界面预览，不会写入对话历史、配置或本地文件。**开启电脑模式前请先关闭或遮挡屏幕上的密码、验证码、聊天记录、网银等敏感内容**；任务结束后建议关闭电脑模式。
- 联网搜索：仅在使用 DeepSeek 官方 `deepseek-flash` 且开启联网搜索时，应用在请求中声明官方服务端工具 `deepseek_web_search`，由模型决定是否调用；搜索关键词、网页抓取与结果处理全部由 DeepSeek 服务端完成，应用本身不直接访问外部网站。应用只保存模型回答正文、引用标记（URL/标题/位置）与来源列表在本机对话历史中，用于展示引用与参考来源，不额外写入缓存文件；后台记忆提炼、模型连接测试与电脑模式请求均不携带搜索工具。
- 切换服务商或 Base URL 后，旧接口的 API Key 不会随草稿发送到新地址；保存新配置时未填写新 Key 会自动清除旧 Key。

## 4. 常见问题

- **SmartScreen / 杀毒软件提示**：安装包和可执行文件未做代码签名，属于正常提示；确认来源后选择“仍要运行”即可。若企业策略禁止运行未签名程序，需要自行签名后再分发。
- **首次启动左下角“引擎加载中”持续约 1 分钟**：这是 Breeze TTS 2 首次在本机编译 Vulkan 着色器并预热模型，属正常现象；完成后会缓存，之后启动约 6–10 秒。若长时间未就绪，请打开「设置 → 通用 → 查看运行日志」或查看 `%APPDATA%\VoiceChat\logs\backend.log`。
- **没有独立显卡 / 显卡不支持 Vulkan**：运行时默认使用 Vulkan 推理（推荐支持 Vulkan 的显卡，Q8 量化模型约占用 4 GB 显存/内存）；Vulkan 不可用时会自动回退 CPU 推理，也可在启动前设置环境变量 `VOICECHAT_BREEZE_CPU=1` 强制使用 CPU。CPU 合成速度明显慢于显卡，建议优先使用 Vulkan。
- **提示“语音合成引擎正忙”**：同一时间只处理一条合成请求，等当前朗读结束或点「停止朗读」后再试。
- **自定义音色描述或参考克隆没有效果**：保存后请重新点「朗读」或发送新消息；在「我的自定义音色」中选用某个参考克隆音色后，再点底部「保存设置」才会生效。选中参考克隆音色时请保持「自定义音色描述」为空，留空即只使用参考音频克隆出的声音；清空已选参考克隆并改选预设音色即可恢复预设音色。若选择了「自然」以外的声音风格，风格会作为语气指导叠加。
- **首次使用新自定义音色要等几秒**：第一次试听或朗读一段全新的自定义描述时，应用会先生成并保存一个固定音色锚点（约 3–7 秒），之后再用同一描述会直接复用，出声很快且音色一致；预设音色已内置锚点，不存在这个等待。
- **设置音色后声音还是忽变？** 2.0.1 起每个基础音色固定使用保存的 Breeze 音色锚点，试听、文字朗读、流式分句与语音通话共用同一音色；不同声音风格只是叠加语气指导，不会再重新“设计”说话人。若你手动改过运行目录或想让本地缓存重新生成，可删除 `%LOCALAPPDATA%\VoiceChat\engine\breeze-voices` 后重启应用。
- **通话时助手自己打断了 / 一说话就被打断**：免点击打断通过麦克风采集到的语音能量判断你是否开口，外放扬声器音量过大时可能触发回声自打断。建议佩戴耳机，或在「设置 → 语音 → 随时语音打断（免点击）」关闭该开关（关闭后仍可点击光球或「打断」按钮手动打断）。
- **设置页试听的音色和通话里的不一样**：试听会使用当前选中的「声音风格」；请确认已点「保存」让设置生效，通话顶栏会显示当前的「音色名 · 风格名」。
- **电脑模式提示“已切换到 DeepSeek V4.1 Flash”**：`DeepSeek V4 Pro · 思考` 不支持图片输入与工具调用，开启电脑模式时会自动切到支持看图的 `DeepSeek V4.1 Flash`；切回 `Pro` 时电脑模式会自动关闭并提示。
- **电脑模式点击没生效 / 输错窗口**：确认没有最小化或被其他窗口遮挡；模型会根据每步操作后的最新截图重新判断，应用启动后也会自动把新窗口切到前台。如遇高 DPI 或缩放异常，可先让模型点击明显的大按钮或改用快捷键。任务卡住时按 `Esc`、点红色「停止」或按全局快捷键 `Ctrl+Alt+Esc` 立即中止。
- **电脑模式安全吗**：所有鼠标键盘操作只在本机执行，但模型会依据屏幕截图决策。开启前请清理敏感窗口；删除、发送、付款等敏感操作模型应先向你确认，仍建议全程留意屏幕，不要离开。可在任务完成后立即关闭电脑模式。
- **联网搜索为什么是灰色的 / 没有触发搜索？** 联网搜索只走 DeepSeek 官方通道，仅支持 DeepSeek 官方服务的 `deepseek-flash`（OpenAI 兼容协议）。如果你选了自定义 API、其他服务商、`deepseek-v4-pro` 或 Anthropic 协议，联网搜索会自动跳过且不报错，输入框按钮会变灰，点击可看到原因提示。即使开关开启且模型支持，也由模型自己判断是否需要搜索——普通闲聊、常识问答可能不会搜索；询问新闻、天气、价格等时效信息或明确要求“联网搜索一下”更容易触发。电脑模式运行时因官方工具互斥会临时禁用联网搜索。
- **联网搜索会额外收费吗？** DeepSeek 官方服务端联网工具本身不计费，只按模型 Token 计费（含搜索过程中模型多轮思考与引用回答产生的 Token）；具体以 DeepSeek 官方计费说明为准。
- **联网搜索为什么没有来源 / 引用？** 只有当模型实际调用官方搜索工具并返回 URL 引用时才会显示搜索面板与参考来源；模型判断不需要搜索时不会出现搜索过程与来源卡片。若搜索失败，面板里会显示失败步骤与错误码。
- **电脑模式能同时联网搜索吗？** 目前不能。DeepSeek 官方联网工具与电脑模式的 function tools 不能在同一次请求中同时声明（官方会返回 400），因此电脑模式开启时自动不启用联网搜索；退出电脑模式后会自动恢复。
- **提示 Key 无效 / 余额不足 / 限流**：请到对应服务商的控制台检查 API Key 与账户余额；在「设置 → 模型与 API」点「测试连接」可立即验证当前服务商、地址、Key 与模型。切换服务商后需要重新填写该服务商的 Key（旧 Key 不会跨接口发送）。
- **获取模型列表失败**：先确认 Base URL 以 `http://` 或 `https://` 开头且填写的是接口根地址（OpenAI 兼容通常以 `/v1` 结尾，Anthropic 原生填 `https://api.anthropic.com` 即可）；部分服务商不开放 `/models` 接口或需要特定 Key 权限，此时仍可手动填写模型名称。DeepSeek 获取失败会自动回退显示常用预设模型。
- **自定义 API / 本地模型怎么填**：服务商选「自定义 API」，填写接口根地址（如 `http://127.0.0.1:11434/v1`、`https://your-gateway.example.com/v1`），选择协议（绝大多数中转与自建服务选「OpenAI 兼容」，Claude 镜像选「Anthropic 原生」），需要鉴权时填 Key，不需要可留空；点「获取模型列表」选择模型后先「测试连接」，通过再点「保存设置」。电脑模式需要所选模型支持图片输入与工具调用。
- **Anthropic / Claude 提示温度或思考参数**：Anthropic 原生协议温度上限为 1.0（超出按 1.0 发送）；电脑模式或对话历史包含工具调用时会自动关闭扩展思考，保证工具轮稳定，普通对话仍可开启深度思考。
- **麦克风提示“被占用” / 无法启动麦克风**：旧版本会把所有 `NotReadableError` 都显示为“正被其他程序占用”，实际上它代表 Windows 拒绝了这次打开请求，常见原因有三类：
  1. **确实被其他程序占用**：微信 / QQ 语音、腾讯会议、钉钉、OBS、录屏或直播软件、其他语音助手等正持有麦克风。请先退出这些程序（尤其是最小化到托盘的）再点重试。
  2. **默认输入设备不是你要用的麦克风，或设备被独占**：打开「Windows 设置 → 系统 → 声音」，把“输入 → 选择用于说话或录制的设备”改为你的真实麦克风（例如头戴式麦克风 / USB 麦克风；若默认是 `CABLE Output (VB-Audio Virtual Cable)`、Steam Streaming Microphone 等虚拟设备，请切到实体麦克风），再点该设备进入属性，把音频增强设为关闭，并在“高级”中取消勾选“允许应用程序独占控制该设备”。设置页底部一般也能找到「更多声音设置 → 录制」。
  3. **系统音频服务或驱动临时异常**：重启应用；仍不行可在「服务」中重启 `Windows Audio`（或管理员 PowerShell 执行 `Restart-Service Audiosrv -Force`），或更新声卡 / 耳机驱动。
  - 应用会自动按「完整降噪回声消除 → 仅回声消除与降噪 → 最简默认采集」三档约束重试；仍失败时提示会给出具体原因说明并附带「打开声音设置」按钮，通话界面错误卡片也可直接重试。
  - 如果被其他程序抢占了麦克风，`VoiceChat` 无法强行接管；请先关闭占用程序，或在声音设备属性里取消独占控制。
- **普通语音输入前请等待引擎状态变为“就绪”**；通话入口需要语音识别（SenseVoice）与语音合成（Breeze TTS 2）都已就绪。
- **中文安装目录**：支持中文路径安装；模型与运行时会自动做 ASCII 兼容目录联接。若目录联接因权限受限失败，后端会退回复制到本机目录（会多占约 3.7 GB）。
- **卸载**：通过 Windows「设置 → 应用 → 已安装的应用 → 语聊 VoiceChat」卸载，或运行安装目录里的 `unins000.exe`。卸载默认保留 `%APPDATA%\VoiceChat` 下的对话与配置数据，如彻底清理可手动删除该目录（以及 `%LOCALAPPDATA%\VoiceChat` 缓存）。

## 5. 许可说明

- **Breeze TTS 2 模型权重**及其自托管生成音频采用 **BreezeBlue Research and Non-Commercial License（仅限研究与非商业用途）**，商业使用需另行向 BreezeBlue 取得授权。
- Breeze TTS 2 的本地推理运行时来自社区项目 `HoppouAI/Breeze-TTS-2.cpp` v0.1.7（Apache-2.0），许可文件与第三方声明随安装包内 `resources\breeze\` 附带。
- 对话服务及你选择的服务商 API 的使用遵循各自服务条款（DeepSeek、OpenAI、Anthropic 等服务商）；SenseVoice 模型遵循其原始许可。

## 6. 开发与重新打包

### 目录结构

```
.
├─ backend/                 Python 本地服务（FastAPI + WebSocket + sherpa-onnx + Breeze TTS 2）
│  ├─ server.py             入口：/health、/api/*、/ws 协议、电脑模式 agent loop
│  ├─ engine.py             SenseVoice 识别 + Breeze TTS 2 子进程管理与流式合成
│  ├─ llm.py                多协议（OpenAI 兼容 / Anthropic 原生）流式客户端、模型列表、测试连接、DeepSeek 官方联网搜索工具声明与 SSE 解析、错误映射
│  ├─ providers.py          24+ 服务商目录、默认地址、协议、Key 要求与常用模型
│  ├─ computer.py           Windows 截屏、鼠标键盘注入、窗口/应用控制与 10 个电脑工具定义
│  ├─ config.py / text_utils.py
│  ├─ breeze/               Breeze TTS 2 Windows 运行时（breeze-server.exe、libbreeze.dll、preset-voices/ 12 个预烘焙音色锚点）
│  ├─ models/               本地模型（SenseVoice + breeze-tts-2-q8_0.gguf，开发用，不直接入包）
│  └─ tests/                pytest 单元/接口测试（含电脑模式、音色锚点固定检查与 WS 端到端）
├─ src/                     React 19 + TypeScript 渲染层
│  ├─ App.tsx               全局状态、WS 流式对话、自动朗读、会话管理、语音通话状态机、电脑模式与打断控制
│  ├─ components/           Sidebar / Composer / MessageItem / SettingsModal / VoiceCallOverlay / VoiceOrb / ComputerModeDialog / ComputerDock 等
│  ├─ hooks/                useRecorder（16k 录音+VAD+约束回退）、useCallAudio（常开麦克风+VAD+语音打断）、useSpeech（流式分句 TTS+预缓冲+倍速+完成回调）
│  └─ lib/                  BackendClient、音频编码、本地存储、格式化、联网搜索引用与来源整理（search.ts）
├─ electron/                主进程 main.cjs（含 Ctrl+Alt+Esc 全局停止与多鼠标透明浮层窗口）、preload.cjs、mouse-overlay.html / mouse-overlay-preload.cjs
├─ scripts/                 make_icon.py / build-backend.mjs / prepare-models.mjs / fetch-breeze.mjs / build-installer.mjs + build-installer.iss / PyInstaller spec
├─ packaging/               PyInstaller 产出的后端、Breeze 运行时与裁剪后的模型（构建中间产物，约 3.8 GB，不入 Git）
├─ build/                   图标与构建日志（图标入库，安装器与日志忽略）
├─ release/                 VoiceChat-Setup-2.8.0.exe（完整版）与 VoiceChat-Setup-2.8.0-Lite.exe（轻量版）安装包（不纳入 Git，见 Releases）
├─ tests/                   e2e.mjs（开发版全量 E2E）、e2e_installed.mjs（安装版冒烟）
├─ tools/                   mock_deepseek.py、test_packaged_backend.py、build_preset_voices.py、integration_real.py
├─ docs/                    官网静态站点（GitHub Pages 从 main 分支 /docs 发布）
├─ screenshots/             E2E 截图与日志（日志已忽略）
├─ .gitignore               排除依赖、模型、打包产物、安装包与本地密钥
└─ LICENSE                  MIT（第三方模型 / 运行时许可见文件末尾说明）
```

### 官网

官网源码位于 `docs/`，是由 7 个零依赖纯静态内容页面组成的多页面站点：`index.html`（首页）、`ai.html`（AI 能力）、`voice.html`（声音）、`computer.html`（电脑模式）、`appearance.html`（外观）、`download.html`（下载与安装）、`changelog.html`（更新日志），另有自定义 `404.html`、`sitemap.xml` 与 `robots.txt`。共享样式与交互位于 `docs/assets/site.css` 和 `docs/assets/site.js`。

- 在线地址：<https://yypdks1.github.io/yuliao-voicechat/>
- 发布方式：GitHub Pages，源为 `main` 分支的 `/docs` 目录（已放置 `.nojekyll`，无需 Jekyll 构建）
- 本地预览：`python -m http.server 5180 -d docs`，然后打开 <http://127.0.0.1:5180/>
- 视觉：黑白极简基底 + 蓝紫强调色（GPT 风格），默认浅色主题、可一键切换纯黑深色；产品截图与配色预览保留原色
- 交互：滚动驱动的平移 / 缩放镜头、横向画廊、点击图片打开可拖动、滚轮与双指缩放的查看器；同时支持浅色 / 深色主题、移动端菜单和页面间 View Transition，全部尊重系统的「减少动态效果」设置
- 页面中的下载按钮指向本仓库的 GitHub Releases；截图来自 `screenshots/`，已复制到 `docs/assets/screenshots/`
- 首页 `#contact` 保留开发者微信二维码入口（Release 说明与新页面可继续引用）

### 安装包分卷

完整版安装包约 3.41 GiB，超过 GitHub Release 单个附件 2 GB 的限制，因此 Releases 中提供两个分卷：

- `VoiceChat-Setup-2.8.0.exe.001`
- `VoiceChat-Setup-2.8.0.exe.002`
- `Join-VoiceChat-Installer.ps1`（仓库内路径为 `scripts/Join-VoiceChat-Installer.ps1`）

把三者放在同一目录后运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\Join-VoiceChat-Installer.ps1
```

脚本按顺序合并分卷，校验文件大小与 SHA-256（完整值见 `release/SHA256SUMS-2.8.0.txt`），成功后会生成可直接安装的 `VoiceChat-Setup-2.8.0.exe`。已存在同名文件时加 `-Force` 覆盖。

轻量版 `VoiceChat-Setup-2.8.0-Lite.exe` 约 137 MB，可直接作为单个 GitHub Release 附件上传，无需分卷；它不包含本地模型与 Breeze 运行时，体积小、下载快，适合轻薄本或不需要本地模型权重的用户。

### 本地开发

环境要求：Windows x64、Node.js ≥ 20、Python 3.12（项目使用 `.venv`）。

```powershell
# 1) Python 依赖（如尚未创建虚拟环境）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt

# 2) 前端依赖
npm install

# 3) 准备本地模型与 Breeze TTS 2 运行时
#    SenseVoice: https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
#    解压到 backend\models\sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17\
#    Breeze TTS 2 运行时 + 权重（约 3.5 GB，自动下载并校验 SHA-256）：
npm run fetch:breeze

#    如需在修改预设音色描述后重新预烘焙 12 个固定音色锚点（生成到 backend\breeze\preset-voices\）：
.\.venv\Scripts\python.exe tools\build_preset_voices.py

# 4) 一键启动（Vite 开发服务器 + Electron；Electron 会拉起 .venv 里的 Python 后端）
npm run dev
```

- `npm run fetch:breeze` 从 GitHub Releases 下载 `breeze-tts-2-v0.1.7-windows-x64-vulkan.zip`（解压到 `build\breeze-runtime` 并复制 `breeze-server.exe`、`libbreeze.dll`、`LICENSE`、`THIRD_PARTY_NOTICES.txt` 到 `backend\breeze`），并从 ModelScope 下载 `breeze-tts-2-q8_0.gguf` 到 `backend\models\breeze-tts-2-q8_0.gguf`（SHA-256 `a02bcc4b69b0601032727f8040c4942149b1b73aa0f69022fe5aaa6a8f0ef879`）；加 `--force` 可强制重新下载。
- 开发时可设置 `$env:VOICECHAT_BREEZE_CPU = '1'` 强制 CPU 推理，或用 `$env:VOICECHAT_BREEZE_DIR` 指定其他运行时目录。

### 测试

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q   # 后端 142 项测试（含 DeepSeek 官方联网搜索、多服务商/多协议、音色锚点、参考音频克隆、全局记忆与人设、40 路多鼠标通道、轻量模型部署）
node tests\e2e.mjs                                      # 开发版完整 E2E（25 步，含联网搜索与引用来源、人设与全局记忆、多服务商、参考音频克隆、语音通话、电脑模式与多鼠标并发/桌面浮层、外部 Agent 与内嵌终端）
node tests\e2e_lite.mjs                                 # 轻量开发版 E2E（5 步：无模型快速就绪、系统语音/API 识别、本地模型卡片下载与热切换）
.\.venv\Scripts\python.exe tools\test_packaged_backend.py   # 冻结后端 + 裁剪模型 + 联网搜索 + 人设与记忆 + 模型列表/连接测试 + 自定义音色克隆 + 电脑模式 + 多鼠标并发 + 本地模型状态冒烟
$env:VOICECHAT_INSTALLED_EXE = 'C:\path\to\VoiceChat.exe'
node tests\e2e_installed.mjs                            # 安装版冒烟（13 步，含联网搜索与人设/全局记忆、外部 Agent 与终端；需先安装；需在启动前重启 Windows Audio 服务避免音频时钟冻结）
node tests\e2e_installed_lite.mjs                       # 轻量安装版冒烟（5 步：无模型快速就绪、预置音色、本地模型一键部署与热切换）
```

### 重新构建安装包

```powershell
# 生成图标（首次或修改图标后）
.\.venv\Scripts\python.exe scripts\make_icon.py

# 渲染层 → PyInstaller 后端 → 整理模型与 Breeze 运行时 → 解包目录 → Inno Setup 安装包
npm run dist
```

- `npm run build` 依次执行：`vite build` 产出 `dist-renderer/`；PyInstaller 通过 `scripts/voicechat-backend.spec` 产出 `packaging/backend/voicechat-backend.exe`（含 `_internal/`，并打包 Pillow 用于屏幕截图）；`scripts/prepare-models.mjs` 重建 `packaging/models/`（SenseVoice 运行必需文件约 229 MB + `breeze-tts-2-q8_0.gguf` 约 3.4 GB）与 `packaging/breeze/`（运行时约 115 MB + `preset-voices/` 12 个预烘焙音色锚点），共约 3.8 GB；若 `preset-voices/` 不足 12 个锚点会直接报错提醒重新运行 `tools/build_preset_voices.py`。
- `npx electron-builder --win dir --x64` 将渲染层、Electron 主进程、冻结后端、Breeze 运行时、音色锚点与模型放进解包目录 `release/win-unpacked/`（约 4.2 GB）。`package.json` 的 `build.electronDist` 指向本机 `node_modules/electron/dist`，打包时直接复用已安装的 Electron 45.8.2，无需重新联网下载。
- `npm run build:installer`（`scripts/build-installer.mjs`）调用 **Inno Setup 7 x64** 的 `ISCC.exe` 按 `scripts/build-installer.iss` 编译出**完整版**单文件安装包 `release/VoiceChat-Setup-2.8.0.exe`（中文向导，支持自选安装目录、桌面快捷方式、运行后启动、标准卸载项）。由于 Breeze TTS 2 权重使应用达到约 4.2 GB，超过 NSIS 的 2 GB 限制，1.1.0 起改用 Inno Setup 7（单文件安装包支持接近 4 GB），压缩过程约 10 分钟。
- **轻量版安装包**：在完整版解包目录 `release/win-unpacked/` 生成后，运行 `npm run build:installer:lite`（等价于 `node scripts/prepare-lite-unpacked.mjs` 复制出 `release/win-unpacked-lite/` 并剔除 `resources/models`、`resources/breeze/breeze-server.exe`、`libbreeze.dll`，写入 `resources/lite.flag`，再由 `scripts/build-installer-lite.iss` 编译）即可生成 `release/VoiceChat-Setup-2.8.0-Lite.exe`（约 137 MB，与完整版共用同一 AppId 和安装目录）。`npm run dist:lite` 可从打包后端到轻量安装包一步完成；轻量版首次部署模型时会把 12 个预置音色锚点从安装目录复制到 `%LOCALAPPDATA%\VoiceChat\models`，用户在设置页一键下载 Breeze TTS 2 与 SenseVoice 后热切换到本地引擎。
- 首次构建前需准备 Inno Setup 7 编译器（脚本会依次查找环境变量 `INNO_SETUP_ISCC`、`build\innosetup\ISCC.exe` 与系统安装目录）：

```powershell
Invoke-WebRequest -Uri 'https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe' -OutFile build\innosetup-7.1.1-x64.exe
Start-Process -FilePath (Resolve-Path build\innosetup-7.1.1-x64.exe) -Wait -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/DIR=C:\Users\Administrator\Desktop\语音聊天\build\innosetup'
```

- 若需签名，可在 Inno Setup 脚本中配置 `SignTool`；当前产物为未签名版本。

## 7. 技术栈与模型来源

- 桌面壳：Electron 45（无边框窗口、上下文隔离、sandbox、单实例锁、随机端口 + 随机 token 的本地后端通信、全局快捷键 `Ctrl+Alt+Esc`）
- 界面：React 19、TypeScript、Vite 8、react-markdown + remark-gfm、lucide-react
- 后端：FastAPI、uvicorn、httpx、websockets、sherpa-onnx 1.12、Pillow 13（截屏）
- 安装包：Inno Setup 7 x64（单文件安装程序，LZMA2 压缩，中文向导）
- 电脑操作：Win32 API（`SendInput`、`SetCursorPos`、`mouse_event`、`keybd_event`、`SetForegroundWindow`、`EnumDisplayMonitors`、`DwmGetWindowAttribute`）+ `PIL.ImageGrab`
- 语音识别：`sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17`（[SenseVoice 文档](https://k2-fsa.github.io/sherpa/onnx/sense-voice/)）
- 语音合成：**Breeze TTS 2**（[BreezeBlue/breeze-tts](https://github.com/breezeblue-ai/breeze-tts) 官方模型，3B 双语自然语言音色设计）；本地推理采用 [HoppouAI/Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) v0.1.7 Windows x64 Vulkan 构建（支持 CPU 回退），权重为 `breeze-tts-2-q8_0.gguf`（来源：[tardigrade4ai/Breeze-TTS-2.cpp](https://modelscope.cn/models/tardigrade4ai/Breeze-TTS-2.cpp/files)）；固定音色使用该运行时的 `/v1/voices` 保存音色（`voice_id` 复用参考语音，`instruction` 仅作为表演风格指导）
- 对话接口：OpenAI Chat Completions 兼容接口与 Anthropic 原生 Messages 接口；DeepSeek 默认模型 `deepseek-flash`（支持图片理解与工具调用）、`deepseek-v4-pro`（思考，不支持图片），其他服务商内置常用默认模型并支持自动获取模型列表或在设置中手动填写；真实接口协议与参数以各服务商官方文档为准。

## 8. 已验证范围

- 后端 pytest **106 项全部通过**：配置与旧模型迁移、模型预设的视觉标记、**DeepSeek 官方联网搜索**（仅在显式请求且 DeepSeek 官方 `deepseek-flash` 时声明 `deepseek_web_search` 且不带 `tool_choice`；其他服务商/自定义/Pro/Anthropic/存在 function tools 时自动跳过；流式 `server_tool_event` 的 `step_reasoning_done` / `call_started` / `call_completed` 顺序与 started/completed 合并、普通搜索、深度思考搜索的 open_page / find_in_page、`server_tool_calls` 与 `annotations` 来源归一化及缺最终步骤时由实时调用合成；400 不支持错误的中文映射；WS `web_search` 事件转发、`chat_done` 附带 `server_tool_calls`/`annotations`、记忆提炼请求不携带工具、配置开关/模型/服务商门控）、DeepSeek 多模态/工具/流式 `tool_calls` 聚合与错误映射、`vision`/`tools` 不支持自动切换、电脑模式 WS 端到端 agent loop（启动应用 → 输入文字 → 总结，截图数 3、步骤 running/done、历史裁剪与工具消息、思考内容）、模型不支持图片时自动切 `deepseek-flash`、达到最大步数强制总结、通话模式系统提示词附加、电脑模式不可用提示、任务取消释放按键、工具参数解析与结果格式化、**全局记忆与自定义人设**（`MemoryStore` 增删改查/去重/置顶/分类/容量上限/`MEMORY.md` 镜像/`prompt_block` 注入预算与置顶优先/自动提炼解析与显式「记住」分流/`PersonaStore` 5 套内置人设与自定义人设 CRUD/50 个上限/`SOUL.md` 镜像/删除当前人设自动回退默认、`compose_system_prompt` 顺序与记忆开关、REST 路由与 token 校验、WS 聊天注入当前人设与全局记忆及内存事件 `memory_updated`、旧配置兼容）、**多鼠标并发**（通道 ID 映射与 40 路上限校验、`mouse_channels` 配置/重置/列表、单鼠标工具指定子鼠标时保存并恢复主光标、40 路纯移动线程池并发且 `max_concurrency==40`、点击手势串行顺序、取消后全部失败且不残留 busy/pressed、WS `mouse_state` 实时推送与监听器清理）、语音/配置/服务器接口、**音色固定逻辑**（基础描述与风格提示拆分、`voice_id` 锚点命名稳定、锚点只生成一次且跨分句/跨回复复用、自然风格纯克隆不带指导、已有/内置锚点跳过设计、锚点保存失败回退、12 个预设锚点齐全）、**本地参考音频克隆**（自定义音色仓库持久化、24 kHz 重采样与自动 SenseVoice 参考文本、显式参考文本、静音/过短/过长/重名/上限校验、删除时清理音频与 Breeze 锚点、REST 生命周期与 token 校验、WS `synthesize` 走已保存锚点而非音色设计、音频缺失明确报错）、**多服务商与多协议**（24+ 服务商目录、切换服务商与旧 Key 清理、旧配置迁移、自定义接口校验、URL 构建、Anthropic payload/工具/图片/思考、Anthropic 流式 tool_use、Anthropic 模型分页与测试连接、OpenAI 推理模型 `max_tokens` 重试、免 Key 本地接口、鉴权失败与缺 Key 提示、`/api/models` 与草稿 Key 隔离、模型列表回退、多协议连接测试）、**2.6.0 新特性**（token 估算与 DeepSeek/OpenAI/Anthropic usage 缓存字段解析、多轮工具调用流式统计与最终实际用量覆盖、极短流回退墙钟计时、DeepSeek/OpenRouter/Moonshot/SiliconFlow 余额与不支持/鉴权失败降级、Windows SAPI 音色发现与 WAV 合成、OpenAI 兼容 TTS/STT 代理及 400 去参降级重试、TTS/STT 专属与对话 API 的 Key 复用/隔离/清空规则、WS `chat_stats` 实时推送与 `chat_done.stats`、语音引擎热切换及本地重引擎惰性加载与停止）。
- 真实输入冒烟：在受控窗口中验证中文 `type_text`、回车、连续输入；真实启动计算器并切换窗口成功。
- 真实 Breeze 锚点验证：预烘焙 12 个预设锚点后，普通朗读走 `gen direction` 并复用同一 `voice_id`（首句 3.06 秒、下一句 2.05 秒，约 1.2–1.4× 实时）；全新自定义描述首次自动 `gen design` 生成锚点（含生成共 6.63 秒）后转 `gen clone`，第二次同一描述直接复用（1.45 秒）；全程仅自定义首次出现 `design`。
- 开发版 **24 步 E2E 全部通过**：启动与引擎就绪（含全局快捷键注册校验）、流式文本对话与自动朗读、关闭自动朗读、思考模型与思考面板、手动朗读与中途停止、语音输入（VAD 自动停录 → 本地识别 → 自动发送 → 回复）、停止生成与重新生成、错误卡片与重试、**全局记忆与自定义人设**（5 张内置人设卡、创建自定义人设「E2E 机械师」并选用、空状态人设 chip 与开场白、顶栏人设徽标、发送含姓名与偏好的句子触发后台自动提炼并弹出长期记忆 toast 与「记忆 2」徽标、设置页检视 2 条自动记忆、手动添加置顶记忆、切换置顶、搜索过滤、内联编辑为「大二学生」、内联确认删除、关闭设置后发送「记住：我周末喜欢去拍照」校验显式写入、读取 `/api/config` 与 `memory/MEMORY.md` / `personas/SOUL.md` 文件并确认 3 条记忆与 `persona_<10hex>`、检查模拟服务收到的系统提示词含「当前人设：E2E 机械师」、`## 全局记忆` 与全部 3 条记忆且自动提炼请求关闭思考，删除当前启用人设后回退 `builtin_default`、`SOUL.md` 清除、3 条记忆保留、顶栏人设徽标消失）、**联网搜索**（默认开关开启；普通消息请求声明 `deepseek_web_search` 且 `has_tools=false`，模型决定不搜时无搜索面板；发送「帮我联网搜索一下宁波今天的天气」→ 面板显示「已联网搜索 · 1 次搜索 · 2 个结果」并可展开看到搜索关键词与来源数、正文内联 `[1]`/`[2]` 引用角标链接至两个来源、下方两张「参考来源」卡片标题与 URL 正确；校验后端最终请求声明官方工具且无 function tools、思考关闭、记忆提炼请求不带搜索工具；点击工具栏开关关闭后再搜索请求不再声明任何工具且无面板；重新开启后设置 → 模型与 API 的联网搜索开关与 DeepSeek 官方说明可见）、**沉浸式语音通话**（全屏光球、麦克风三档回退、聆听 → 识别 → 流式字幕 → 强制自动朗读、字幕开关、朗读结束后自动续听、暂停 / 继续、第二轮手动打断、`Esc` 挂断）、**免点击语音打断**（不点击任何按钮，检测到开口后出现“已打断，请继续说…”、阶段回到聆听并自动提交下一轮）、**电脑模式**（确认弹窗、`Esc` 取消、确认开启、横幅与提示、发送任务 → 右下角实时浮层与 JPEG 截图 → 3 轮请求图片数 `[1,2,2]`/工具数 `[0,1,2]` → 2 步全部完成、最终回复与「电脑模式」标签、真实启动计算器、关闭电脑模式横幅消失）、**多鼠标并发**（确认弹窗含 40 路说明、4 路虚拟子鼠标并发移动、实时预览徽标「主 1 + 子 4 / 40 路」与主/子指针叠加、Electron 桌面透明浮层真实创建且渲染 4 个子指针并保持可见/置顶/不可聚焦、2 步面板「多鼠标并发 4 路」+「查看鼠标通道 5/40 路」、模型收到的工具 schema 共 12 个且含 `multi_mouse`/`mouse_channels`）、**本地参考音频克隆**（上传 5.6 秒 WAV → 自动识别参考文本「开放时间早上9点至下午5点。」→ 保存自定义音色「E2E 专属音色」→ 校验元数据与 24 kHz 单声道 WAV 文件、`voices/voices.json`、Breeze `.breeze` 锚点 → 卡片显示「参考克隆」与自动识别文本并自动选中 → 试听 → 直接 `/api/tts` 返回有效 WAV → 文本对话后通过 WS 朗读 → 内联确认删除后验证 toast、配置回退默认音色 `zf_008`、列表与音频文件已清理 → 再上传 MP3 参考音频验证同样解码为 5.6 秒 / 24 kHz 单声道 WAV）、设置弹窗（测试连接、12 张音色卡与女声 / 男声筛选、7 种声音风格、选中「晚晚」+「温柔」试听并保存）、**多服务商与自定义 API**（服务商目录 ≥20 项、自定义服务商与 OpenAI/Anthropic 协议切换、无 Key 状态提示、自动获取模型列表 3 个模型并下拉选择、草稿测试连接、保存为自定义接口后顶栏「自定义 API · 当前模型」菜单、免 Key 直接对话、切回 DeepSeek 补 Key 后再次获取模型列表、测试连接并恢复）、深色主题、会话删除与撤销、侧栏折叠、首次启动 Key 引导、清除 Key 后再引导。
- 冻结后端 + 裁剪模型：重新打包后在中文路径下通过 `/health`（版本 `2.6.0`）、`/api/config`（含 24+ 服务商目录、≥5 套人设与记忆列表、`web_search_enabled=true`）、**DeepSeek 官方联网搜索**（WS 请求「帮我联网搜索一下宁波今天的天气」→ 收到 `call_started`/`call_completed` 两个 `web_search` 事件且 completed 带 2 个来源 → `chat_done` 正文「宁波今天晴，气温约 12℃到 18℃。」并附带 `server_tool_calls`（`srvtoolu_mock_search_1`）与 2 条 `annotations`；模拟服务记录该请求声明官方 `deepseek_web_search` 且无 function tools；关闭 `web_search_enabled` 后再请求不再声明任何工具且无搜索事件；重新开启）、**全局记忆与自定义人设**（REST 创建置顶记忆「用户喜欢黑色极简风格」与自定义人设「冻结人设」、PUT 配置选中并启用记忆、校验 `personas/SOUL.md` 与 `memory/MEMORY.md` 写入、WS 聊天时模型系统提示词同时含「当前人设：冻结人设」「全局记忆」与对应内容、删除人设回退 `builtin_default`、清空记忆返回 `deleted==1` 且两份镜像同步更新）、`/api/models`（自定义草稿读取 3 个模型）、`/api/test/connection`（自定义草稿连接成功）、`/api/asr`、`/api/tts`（含自定义音色描述）、**本地参考音频克隆**（`POST /api/voices/custom` 自动识别参考文本「开放时间早上9点至下午5点。」→ 校验元数据、`voices/audio/<id>.wav` 与 Breeze `.breeze` 锚点 → 选中后 `/api/tts` 走 `gen clone` 而非 `gen design` → WS `synthesize` 同样走已保存克隆锚点 → `DELETE /api/voices/custom/{id}` 后配置自动回退 `zf_008`、音频与锚点文件均已清理）、WebSocket 文本 `chat`、流式 `synthesize`、**电脑模式**端到端（初始截图 + 2 轮工具调用 + 3 张 1600×900 JPEG 截图 + 步骤完成 + 最终总结，真实打开计算器并清理测试进程）与 **多鼠标并发**端到端（4 路虚拟子鼠标 `multi_mouse` 并发移动、多条 `mouse_state` 实时推送且 `max=40`、`mouse_channels` 列出 5/40 路、最终截图包含 `main + sub-1…sub-4`、模型工具 schema 为 12 个）验证；断言日志显示加载 ≥12 个内置音色锚点、自定义描述生成 `Voice anchor ready`，且所有正式合成都走 `gen clone`/`gen direction` 而非 `gen design`。2.6.0 冻结测试另验证：`/api/balance` 返回模拟 DeepSeek 余额 ¥88.60 与赠送/充值明细、`/api/voices/system` 列出本机系统语音（Microsoft Huihui Desktop）、`/api/test/tts` 与 `/api/test/stt` 连接测试成功、WS 流式 `chat_stats` 事件与 `chat_done.stats`（输出速度、completion_tokens=60、缓存命中 32/42≈76%）、热切换为 Windows 系统语音 + API 识别后 `/health` 就绪且 `/api/tts` 输出 RIFF WAV、`/api/asr` 走 API 并返回 `engine=api`、draft 预览在系统语音与 API TTS 下均可用。
- 安装版（**12 步**）：从 2.6.0 安装包静默安装到中文路径目录，启动打包后端与内置模型、Breeze 运行时、12 个音色锚点，完成「文本对话 + 自动本地朗读（Breeze TTS 2）」「语音输入 → 识别 → 回复」「沉浸式语音通话接听 → 朗读 → 挂断」「**电脑模式**：确认弹窗 → 实时截图浮层 → 3 轮请求 → 2 步完成 → 真实启动计算器 → 步骤面板」「**多鼠标并发**：确认弹窗 40 路说明 → 4 路子鼠标并发移动 → 实时预览「主 1 + 子 4 / 40 路」→ 桌面浮层真实渲染 4 个子指针且可见/置顶/不可聚焦 → 2 步完成」「**本地参考音频克隆**：上传 5.6 秒 WAV → 自动识别文本「开放时间早上9点至下午5点。」→ 试听、保存并校验卡片「本地参考克隆 · 5.6 秒」、`/api/config` 的 `custom_voices` 与 `voice_id`、`voices/voices.json`、24 kHz WAV 与 `.breeze` 锚点 → 文本对话后手动朗读走克隆锚点」「删除当前自定义音色 → 回退 `zf_008`、列表清空并清理音频」「**安装版全局记忆与自定义人设**：创建并选用「安装版人设」（自定义开场白在空状态生效）→ 发送含姓名与偏好的句子触发自动提炼并校验「记忆 2」→ 读取 `personas/SOUL.md` 与 `memory/MEMORY.md` → 再发「你还记得我叫什么吗？」确认两轮分别注入当前人设与全局记忆 → 删除当前人设回退默认并清空全部记忆，SOUL.md / MEMORY.md 不再含对应内容、顶栏徽标消失」「**安装版联网搜索**：默认开关开启，普通消息不出现搜索面板；发送联网搜索请求后展示搜索面板、正文 `[1]`/`[2]` 内联引用与两张参考来源卡片；模拟服务记录声明官方 `deepseek_web_search` 且无 function tools、记忆提炼请求不带搜索工具；关闭开关后再搜索不再声明工具且无面板；重新开启后 `/api/config` 保持 `web_search_enabled=true`」「**安装版 2.6.0**：设置 → 模型与 API 自动查询余额并显示 ¥88.60 与赠送 ¥8.60 / 充值 ¥80.00 明细 → 语音页一键「轻薄本轻量配置」列出本机系统语音（Microsoft Huihui）并试听 → API TTS 与 API STT 草稿连接测试均成功 → 保存后 `/health` 返回 `tts_mode=system` / `asr_mode=local` 且语音引擎就绪 → 对话消息下方实时统计条显示输出速度、60 tokens 与缓存命中 76%（32/42）→ 手动朗读走 Windows 系统语音」验证，确认版本号为 `2.6.0`、全局停止快捷键 `Ctrl+Alt+Esc` 已注册、运行日志显示加载了内置保存音色且所有实际朗读都走 `gen clone`（没有重新设计音色）、启动与资源完整；卸载测试副本并恢复本机原有安装登记。
- 2.8.0 双版本验证：后端 `pytest backend\tests -q` **142 项通过**（含 `test_lite_models.py` 的轻量模式、本地模型状态/下载/断点续传/SHA 校验/取消/热切换 7 项）；开发版 `node tests\e2e.mjs` **25 步通过**、轻量开发版 `node tests\e2e_lite.mjs` **5 步通过**；轻量安装版静默安装后 `node tests\e2e_installed_lite.mjs` **5 步通过**（无模型快速就绪、配置自动切换为系统语音/API 识别、预置音色复制到用户模型目录、本地模型卡片进度/取消/一键部署完成与热切换）；完整版安装版静默安装后 `node tests\e2e_installed.mjs` **13 步通过**（在 2.6.0 全部 12 步能力基础上，新增「安装版 2.8.0」步骤：Agent 与终端设置页、自定义 Agent 命令测试与对话、内嵌 PowerShell/CMD 中文回显与退出码）；`tools\test_packaged_backend.py` 冻结后端验证通过并新增 `/api/models/local/status` 断言（完整版 `bundled=true`、三组件已安装）。
- 说明：上线验证使用本地 Mock 服务模拟 OpenAI 兼容接口、模型列表与工具调用；真实服务商对话与电脑操作需要你安装后选择服务商并填入自己的 API Key（本地模型与免鉴权的自定义接口可直接使用）。