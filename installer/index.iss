; ===============================================================
; Index 面板 —— Windows 安装包脚本（Inno Setup 6）
;
; 装出来的布局（务必与 desktop/shellenv.py 的约定一致）：
;
;   {app}\                      <- 文库根，用户的社团目录扔这里
;       _app\                   <- 程序目录
;           Index Desktop.exe   <- 桌面外壳（PyInstaller onefile）
;           app.py  VERSION
;           runtime\            <- 随包 CPython 3.13 + 全部依赖 + UnRAR.exe
;           panel\ routes\ services\ static\ ...
;
; 为什么程序非要待在一个叫 _app 的子目录里：common.py 把
; DEFAULT_LIB_ROOT 定义成 dirname(APP_DIR)，APP_DIR 又是 __file__ 所在
; 目录。多套一层子目录，文库根就自动等于 {app}，用户不必去改 config.json。
;
; 编译：
;   ISCC.exe /DMyAppVersion=3.9.50 /DStageDir=... /DLangFile=... /DSourceRoot=... index.iss
; 一般不用手敲 —— 走 installer/build.py 一条龙。
; ===============================================================

; vars.iss 由 installer/build.py 生成（版本号、载荷目录、语言包绝对路径）。
; 手敲 ISCC 前先跑一遍 build.py，或者自己照 vars.iss.sample 写一份。
#if FileExists(SourcePath + "vars.iss")
  #include "vars.iss"
#endif
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "stage"
#endif
#ifndef SourceRoot
  #define SourceRoot ".."
#endif
#ifndef LangFile
  #define LangFile "languages\ChineseSimplified.isl"
#endif

#define AppName "Index 面板"
#define AppVerName "Index 面板 " + MyAppVersion
#define AppPublisher "Index"
#define AppExeName "Index Desktop.exe"

[Setup]
; AppId 一旦发布就不能改，否则升级会装成两份
AppId={{8F3C1A64-2B7E-4D19-9C55-6A0E7B2D41F8}
AppName={#AppName}
AppVerName={#AppVerName}
AppVersion={#MyAppVersion}
AppPublisher={#AppPublisher}
; Inno 要求 4 段纯数字（3.9.50 会被判非法），面板版本第三段是构建号，
; 第四段恒补 0。
VersionInfoVersion={#MyAppVersion}.0
VersionInfoProductVersion={#MyAppVersion}.0
VersionInfoDescription={#AppVerName} 安装程序
DefaultDirName={autopf}\Index
; **必须显式写 no**：Inno 默认 DisableDirPage=auto，含义是「同一 AppId 已经装过一次
; 就记住上次的目录、跳过目录页」。用户第二次跑向导会直接看不到「选择安装目录」那一页
; （实测踩到：以为安装包不支持自选目录）。改成 no 后每次安装都显示目录页。
DisableDirPage=no
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; 默认按用户装（{localappdata}\Programs\Index）：面板首次运行要往 _app\
; 写 config.json / meta.db / _logs，装到 Program Files 反而写不进去。
; 想装成全机器可用，命令行加 /ALLUSERS。
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=Index-Setup-{#MyAppVersion}
OutputDir=out
SetupIconFile={#SourceRoot}\index.ico
UninstallDisplayIcon={app}\_app\{#AppExeName}
UninstallDisplayName={#AppName} {#MyAppVersion}
; 载荷 ~230 MB（大头是 OpenCV/onnxruntime 的 dll），lzma2 压完约 90 MB
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
ShowLanguageDialog=auto
CloseApplications=no
RestartApplications=no
AllowNoIcons=yes
UsePreviousLanguage=no

[Languages]
Name: "zhcn"; MessagesFile: "{#LangFile}"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; ---- 程序本体 + 运行时 ----
Source: "{#StageDir}\_app\*"; DestDir: "{app}\_app"; Flags: ignoreversion recursesubdirs createallsubdirs
; ---- 安装包自带的说明 ----
Source: "{#SourceRoot}\installer\README.txt"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\_app\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\_app\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\_app\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载只清运行期垃圾；config.json / meta.db 与用户的社团目录一律保留
Type: filesandordirs; Name: "{app}\_app\_logs"
Type: filesandordirs; Name: "{app}\_app\_cache"
Type: filesandordirs; Name: "{app}\_app\_state"
Type: filesandordirs; Name: "{app}\_app\__pycache__"

[Code]
const
  WV2_GUID = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Version(): String;
var
  v: String;
begin
  Result := '';
  // 64 位安装：WOW6432Node 下的 EdgeUpdate 才是权威位置
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WV2_GUID, 'pv', v) then
    Result := v
  else if RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WV2_GUID, 'pv', v) then
    Result := v
  else if RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WV2_GUID, 'pv', v) then
    Result := v;
  if Result = '0.0.0.0' then
    Result := '';
end;

function InitializeSetup(): Boolean;
var
  msg: String;
begin
  Result := True;
  if WebView2Version() = '' then
  begin
    msg := '这台机器上没检测到 Microsoft Edge WebView2 Runtime。' + #13#10#13#10 +
      '面板窗口用 Edge 内核渲染（pywebview 的 edgechromium 后端），' +
      '缺了它外壳会启动失败 —— 服务本身能跑，但你看不到界面。' + #13#10#13#10 +
      'Windows 11 与打过更新的 Windows 10 通常已经自带。' + #13#10 +
      '若确实没有，先装 WebView2 Runtime（微软官网 "Evergreen Standalone Installer"），' +
      '再回来安装本程序。' + #13#10#13#10 +
      '仍然继续安装吗？';
    if MsgBox(msg, mbConfirmation, MB_YESNO) = IDNO then
      Result := False;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    // 文库根提示：装完把社团目录放进 {app} 即可，无需改配置
    Log('文库根 = ' + ExpandConstant('{app}'));
end;

{ 卸载时扫掉运行期生成的 __pycache__。

  为什么不能只靠 [UninstallDelete]：那里的条目是**字面路径**，而字节码缓存在
  runtime\Lib\site-packages\ 下几十个层级里各有一份（首次运行 Python 自己写的，
  安装器并不知道这些文件）。实测卸载后残留 147 个 .pyc，目录树也就删不干净。
  这里做一次递归清扫：遇到 __pycache__ 整个删，其它目录继续往下走。 }
procedure DelPycache(const Dir: String);
var
  FindRec: TFindRec;
  Path: String;
begin
  if not FindFirst(Dir + '\*', FindRec) then
    Exit;
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') and
         ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) then
      begin
        Path := Dir + '\' + FindRec.Name;
        if CompareText(FindRec.Name, '__pycache__') = 0 then
          DelTree(Path, True, True, True)
        else
          DelPycache(Path);
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

procedure CurUninstallStepChanged(CurStep: TUninstallStep);
begin
  if CurStep = usPostUninstall then
  begin
    DelTree(ExpandConstant('{app}\_app\runtime'), True, True, True);
    DelPycache(ExpandConstant('{app}\_app'));
  end;
end;
