; PixivFavSearch 安装包定义 (Inno Setup 6.7+)
;
; 设计取舍:
;   * PrivilegesRequired=lowest + OverridesAllowed=dialog
;       → 默认"只给当前用户装", 不弹 UAC; 想装到 Program Files 的用户可在向导里切。
;       一个个人向的收藏浏览器不该一上来就要管理员权限。
;   * AppMutex 与 desktop_app.py 里的 _MUTEX_NAME 一致
;       → 安装/卸载时若程序在跑, 向导会提示关闭, 不会出现"文件被占用装不上"。
;   * 卸载时**默认保留**数据目录(%LOCALAPPDATA%\PixivFavSearch)
;       → 收藏是用户花时间攒的, 卸载程序不该顺手删掉; 想清掉要在卸载时明确点"是"。
;   * 安装包不含 portable.flag
;       → 带 flag 就变便携模式(数据写程序目录)。安装版走系统标准位置。

#define AppName "PixivFavSearch"
; 默认版本号, 由 make_release.py 用 /DAppVer= 覆盖
#ifndef AppVer
  #define AppVer "0.0.0"
#endif
#define AppPub "Hzm66647"
#define AppURL "https://github.com/Hzm66647/PixivFavSearch"
#define AppExe "PixivFavSearch.exe"

[Setup]
AppId={{8D686C27-34D8-4BFC-B715-9A2FBEAAD92B}
AppName={#AppName}
AppVersion={#AppVer}
AppVerName={#AppName} {#AppVer}
AppPublisher={#AppPub}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
VersionInfoVersion={#AppVer}
VersionInfoCompany={#AppPub}
VersionInfoDescription=PixivFavSearch - 本地收藏搜索（Pixiv / nhentai / iwara / 18comic / 本地媒体库）
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=LICENSE
OutputDir=dist\installer
OutputBaseFilename=PixivFavSearch-Setup-{#AppVer}
SetupIconFile=icon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVer}
CloseApplications=yes
AppMutex=PixivFavSearch_SingleInstance
MinVersion=10.0

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "jp"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_LICENSES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
{ 卸载时问一次要不要删数据。默认"否" —— 收藏是用户攒的东西, 不能默默删掉。 }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\PixivFavSearch');
    if DirExists(DataDir) then
      { SuppressibleMsgBox 而不是 MsgBox: 后者在 /VERYSILENT 下照样弹窗,
        静默卸载会永远卡在这里等一个人点按钮 —— 自动化场景直接死锁。
        静默时返回 IDNO(保留数据), 正是我们想要的默认行为。 }
      if SuppressibleMsgBox('同时删除收藏数据和设置吗？' + #13#10 + #13#10 +
                DataDir + #13#10 + #13#10 +
                '点「否」会保留，以后重装能接着用。',
                mbConfirmation, MB_YESNO, IDNO) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
