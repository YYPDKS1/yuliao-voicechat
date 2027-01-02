; Inno Setup installer script for 语聊 VoiceChat — Lite edition (no bundled local speech models).
; Built by scripts/build-installer.mjs --lite (ISCC.exe from Inno Setup 7 x64).

#define MyAppName "语聊"
#define MyAppVersion "2.10.0"
#define MyAppPublisher "VoiceChat"
#define MyAppExeName "VoiceChat.exe"
#define MyAppGUID "d823377a-0859-5c9f-82e9-1a4c59be9c57"

[Setup]
AppId={{d823377a-0859-5c9f-82e9-1a4c59be9c57}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} 轻量版
AppPublisher={#MyAppPublisher}
AppCopyright=Copyright (C) 2026 VoiceChat
VersionInfoVersion=2.10.0.0
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=2.10.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=语聊 VoiceChat 2.10.0 轻量版 - 不含本地语音模型（可一键下载部署 Breeze TTS 2 / SenseVoice）+ 全双工语音通话（随时开口插话打断）+ 内置终端防卡死（非交互、实时流式输出与自动恢复）+ 接入 DeepSeek Harness/Codex 等外部 Agent + 电脑模式（UIA 结构优先、15 工具、computer_batch、40 路多鼠标）+ 背景图/毛玻璃/液态玻璃/强调色/5 种 UI 风格 + 丝滑平移动效 + API 余额查询、实时 token 速度与缓存命中 + Windows 系统语音 + API 语音合成/识别 + 联网搜索 + 全局记忆与人设 + 自定义音色 + 多服务商 API
DefaultDirName={autopf}\VoiceChat
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline dialog
OutputDir=..\release
OutputBaseFilename=VoiceChat-Setup-{#MyAppVersion}-Lite
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\VoiceChat.exe
UninstallDisplayName={#MyAppName} VoiceChat
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Remove heavy local models if the user previously installed the full edition into the same folder.
Type: filesandordirs; Name: "{app}\resources\models"
Type: files; Name: "{app}\resources\breeze\breeze-server.exe"
Type: files; Name: "{app}\resources\breeze\libbreeze.dll"

[Files]
Source: "..\release\win-unpacked-lite\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\debug.log"
Type: files; Name: "{app}\*.log"
Type: dirifempty; Name: "{app}"
