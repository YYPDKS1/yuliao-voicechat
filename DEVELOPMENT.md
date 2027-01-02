# 开发与构建

环境要求：Windows 10 / 11 x64、Node.js ≥ 20、Python 3.12（项目使用 `.venv`）；重新构建安装包需要 Inno Setup 7。

## 目录结构

```
.
├─ backend/                 Python 本地服务（FastAPI + WebSocket + sherpa-onnx + Breeze TTS 2）
│  ├─ server.py             /health、/api/*、/ws 协议、电脑模式 agent loop 与 15 个工具
│  ├─ engine.py             SenseVoice 识别 + Breeze TTS 2 子进程管理、Q8_0 / F16 与流式合成
│  ├─ llm.py                多协议流式客户端、模型列表、测试连接、DeepSeek 官方联网搜索与错误映射
│  ├─ computer.py           Win32 截屏、鼠标键盘注入、窗口 / 应用控制、observe / computer_batch
│  ├─ uia.py                Windows UI Automation 观察、唯一元素引用与语义动作
│  ├─ local_models.py       应用内模型下载（Q8_0 / F16 / SenseVoice）与热部署
│  ├─ providers.py          24+ 服务商目录、默认地址、协议与常用模型
│  ├─ config.py / memory.py / personas / voices / ...
│  ├─ breeze/               Breeze 运行时与 12 个预烘焙音色锚点（开发用）
│  ├─ models/               SenseVoice + Breeze Q8_0（开发用，不直接入包）
│  └─ tests/                pytest 单元 / 接口测试
├─ src/                     React 19 + TypeScript 渲染层
│  ├─ components/           Sidebar / Composer / MessageItem / SettingsModal / VoiceCallOverlay / LocalModelsCard 等
│  ├─ hooks/                useRecorder / useCallAudio / useSpeech
│  └─ lib/                  BackendClient、音频、本地存储、联网搜索引用整理、appearance
├─ electron/                主进程、preload、多鼠标透明浮层
├─ scripts/                 图标、后端打包、模型整理、安装包构建、分卷合并脚本
├─ tests/                   e2e.mjs / e2e_lite.mjs / e2e_installed.mjs / e2e_installed_lite.mjs
├─ tools/                   mock_deepseek.py、test_packaged_backend.py、预设音色生成等
├─ docs/                    零依赖官网（GitHub Pages 从 main 分支 /docs 发布）
├─ screenshots/             E2E 截图与日志
├─ release/                 安装包与分卷（不入 Git）
└─ README.md / CHANGELOG.md / VERIFICATION.md
```

## 本地开发

```powershell
# 1) Python 依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt

# 2) 前端依赖
npm install

# 3) 准备模型与 Breeze 运行时
#    SenseVoice：下载并解压到 backend\models\sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17\
#    Breeze 运行时 + Q8_0 权重（约 3.5 GB，自动校验 SHA-256）：
npm run fetch:breeze

#    修改预设音色描述后重新预烘焙 12 个音色锚点：
.\.venv\Scripts\python.exe tools\build_preset_voices.py

# 4) 一键启动（Vite 开发服务器 + Electron；Electron 会拉起 .venv 里的 Python 后端）
npm run dev
```

- `npm run fetch:breeze` 获取 `breeze-tts-2-v0.1.7-windows-x64-vulkan.zip` 与 `breeze-tts-2-q8_0.gguf`；F16 参考级权重（`breeze-tts-2-f16.gguf`，6.28 GB）为可选升级，默认由应用内下载，无需参与日常开发。
- 开发时可设置 `$env:VOICECHAT_BREEZE_CPU = '1'` 强制 CPU 推理，`VOICECHAT_BREEZE_DIR` 指定运行时目录，`VOICECHAT_BREEZE_TE_CPU = '1'/'0'` 控制 F16 的文本编码器是否放 CPU。
- 轻量模式相关环境变量：`VOICECHAT_LITE`、`VOICECHAT_LOCAL_MODELS_DIR`。

## 测试

```powershell
npm run typecheck
.\.venv\Scripts\python.exe -m pytest backend\tests -q
node tests\e2e.mjs                                  # 开发版完整 E2E（25 步）
node tests\e2e_lite.mjs                             # 轻量开发版 E2E（5 步）
.\.venv\Scripts\python.exe tools\test_packaged_backend.py   # 冻结后端冒烟（含 UIA 夹具）
$env:VOICECHAT_INSTALLED_EXE = 'C:\path\to\VoiceChat.exe'
node tests\e2e_installed.mjs                        # 完整安装版冒烟（需先安装）
node tests\e2e_installed_lite.mjs                   # 轻量安装版冒烟（需先安装）
```

- 安装版测试前建议重启 Windows Audio 服务，避免音频时钟冻结。
- 当前测试数量、通过情况与夹具说明见 [VERIFICATION.md](VERIFICATION.md)。

## 重新构建安装包

```powershell
.\.venv\Scripts\python.exe scripts\make_icon.py   # 修改图标后运行
npm run dist                                     # 渲染层 → PyInstaller → 模型整理 → 解包目录 → 完整版安装包
npm run build:installer:lite                     # 完整版解包目录生成后，生成轻量版安装包
```

- `npm run build`：`vite build` → PyInstaller（`scripts/voicechat-backend.spec`）→ `scripts/prepare-models.mjs`（SenseVoice 约 229 MB + Breeze Q8_0 权重 + 运行时 + 12 个预设音色锚点，约 3.8 GB）。
- `npx electron-builder --win dir --x64` 产出 `release/win-unpacked/`（约 4.2 GB）；完整版安装包由 Inno Setup 7 编译为 `release/VoiceChat-Setup-<version>.exe`，轻量版为 `VoiceChat-Setup-<version>-Lite.exe`（约 138 MB，不含模型与 Breeze 运行时）。
- 首次构建前需准备 Inno Setup 7（脚本会查找 `INNO_SETUP_ISCC`、`build\innosetup\ISCC.exe` 或系统安装目录）：
  ```powershell
  Invoke-WebRequest -Uri 'https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe' -OutFile build\innosetup-7.1.1-x64.exe
  Start-Process -FilePath (Resolve-Path build\innosetup-7.1.1-x64.exe) -Wait -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS','/DIR=C:\Users\Administrator\Desktop\语音聊天\build\innosetup'
  ```
- 当前产物未做代码签名；如需签名，可在 Inno Setup 脚本中配置 `SignTool`。

## Releases 与分卷

GitHub Release 单附件上限 2 GB，完整版约 3.41 GiB，因此发布为 `VoiceChat-Setup-<version>.exe.001` 与 `.002`，并附带 `Join-VoiceChat-Installer.ps1`。合并脚本的 `$baseName`、`$expectedHash`、`$expectedSize` 需与当前完整安装包一致：

```powershell
# 生成 SHA-256；再用任意二进制切分工具按字节对半切分为 .exe.001 / .exe.002
Get-FileHash release\VoiceChat-Setup-2.10.0.exe -Algorithm SHA256

# 验证合并脚本
powershell -ExecutionPolicy Bypass -File scripts\Join-VoiceChat-Installer.ps1 -Directory release\parts-2.10.0
```

- 轻量版约 138 MB，作为单个 Release 附件上传，无需分卷。
- 每次发布前需更新：合并脚本里的 `$baseName`、`$expectedHash`、`$expectedSize`，以及站点下载页、README 与 Release 说明中的版本号、大小与 SHA-256。

## 官网

官网源码位于 `docs/`，是由 8 个静态页面（7 个内容页 + 自定义 404）组成的零依赖站点：`index.html`、`ai.html`、`voice.html`、`computer.html`、`appearance.html`、`download.html`、`changelog.html`、`404.html`；另有 `sitemap.xml` 与 `robots.txt`。共享样式与交互位于 `docs/assets/site.css` 和 `docs/assets/site.js`。

```powershell
python -m http.server 5180 -d docs
# 打开 http://127.0.0.1:5180/
```

- 发布方式：GitHub Pages，源为 `main` 分支的 `/docs` 目录（已放置 `.nojekyll`）。
- 视觉：黑白极简基底 + 蓝紫强调色；默认浅色主题、可切换纯黑深色；产品截图与配色预览保留原色。
- 交互：滚动驱动的平移 / 缩放镜头、横向画廊、支持拖动 / 滚轮 / 双指缩放的图片查看器、移动端菜单与 View Transition；全部尊重「减少动态效果」。
- 页面中的下载按钮指向本仓库 Releases；首页 `#contact` 保留开发者微信二维码入口。

## 模型与第三方来源

- 语音识别：`sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17`（[SenseVoice](https://k2-fsa.github.io/sherpa/onnx/sense-voice/)）。
- 语音合成：**Breeze TTS 2**（[BreezeBlue/breeze-tts](https://github.com/breezeblue-ai/breeze-tts) 3B 双语模型）；本地推理使用 [HoppouAI/Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp) v0.1.7（Apache-2.0）；Q8_0 / F16 权重来自 [tardigrade4ai/Breeze-TTS-2.cpp](https://modelscope.cn/models/tardigrade4ai/Breeze-TTS-2.cpp/files)。
- 电脑操作：Win32 API（`SendInput`、`SetCursorPos`、`SetForegroundWindow` 等）、`PIL.ImageGrab` 与 Windows UI Automation。
- 界面：Electron 45、React 19、TypeScript、Vite 8、react-markdown、lucide-react。
- 后端：FastAPI、uvicorn、httpx、websockets、sherpa-onnx、Pillow、uiautomation。
- 对话协议：OpenAI Chat Completions 兼容接口与 Anthropic 原生 Messages 接口；具体参数以各服务商官方文档为准。
