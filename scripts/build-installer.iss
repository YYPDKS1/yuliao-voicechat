; Inno Setup installer script for 语聊 VoiceChat.
; Built by scripts/build-installer.mjs (ISCC.exe from Inno Setup 7 x64).

#define MyAppName "语聊"
#define MyAppVersion "2.5.0"
#define MyAppPublisher "VoiceChat"
#define MyAppExeName "VoiceChat.exe"
#define MyAppGUID "d823377a-0859-5c9f-82e9-1a4c59be9c57"

[Setup]
AppId={{d823377a-0859-5c9f-82e9-1a4c59be9c57}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=Copyright (C) 2026 VoiceChat
VersionInfoVersion=2.5.0.0
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=2.5.0.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=语聊 VoiceChat 2.5.0 - DeepSeek 官方通道联网搜索（模型按需判断，附引用来源）+ 类似 OpenClaw 的全局长期记忆（MEMORY.md）+ 自定义人设（SOUL.md）+ 本地参考音频克隆自定义音色 + 40 路多鼠标并发 + 多服务商与自定义 API + 本地 SenseVoice 语音识别 + Breeze TTS 2 固定音色 + 沉浸式语音通话 + 看屏幕与电脑操作模式
DefaultDirName={autopf}\VoiceChat
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline dialog
OutputDir=..\release
OutputBaseFilename=VoiceChat-Setup-{#MyAppVersion}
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

[Files]
Source: "..\release\win-unpacked\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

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