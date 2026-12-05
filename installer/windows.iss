#ifndef AppVersion
  #error AppVersion is required
#endif
#ifndef AppSource
  #define AppSource "..\dist\WeReadWindows"
#endif
#ifndef PackageOutput
  #define PackageOutput "..\dist\windows-release"
#endif

[Setup]
AppId={{486C9C6A-9E56-4BBD-B40B-12C6D5499752}
AppName=微信读书导出助手
AppVersion={#AppVersion}
AppPublisher=alexkwok213
AppPublisherURL=https://github.com/alexkwok213/weread-exporter
AppSupportURL=https://github.com/alexkwok213/weread-exporter/issues
AppUpdatesURL=https://github.com/alexkwok213/weread-exporter/releases
DefaultDirName={localappdata}\Programs\WeReadExporter
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableWelcomePage=no
WizardStyle=modern
SetupIconFile=..\icons\windows.ico
UninstallDisplayIcon={app}\WeReadWindows.exe
OutputDir={#PackageOutput}
OutputBaseFilename=WeReadExporter-Windows-x64-Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\微信读书导出助手"; Filename: "{app}\WeReadWindows.exe"; WorkingDir: "{app}"; Check: not WizardNoIcons
Name: "{autodesktop}\微信读书导出助手"; Filename: "{app}\WeReadWindows.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not WizardNoIcons

[Run]
Filename: "{app}\WeReadWindows.exe"; Description: "启动微信读书导出助手"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
