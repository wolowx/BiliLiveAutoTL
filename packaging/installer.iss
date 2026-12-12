#define AppName "BiliLiveAutoTL"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef PayloadDir
  #define PayloadDir "..\build\payload"
#endif

[Setup]
AppId={{B7F1C0F4-8E3A-4C9A-9F5D-2B6E1A7C3D90}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=BiliLiveAutoTL
DefaultDirName={localappdata}\BiliLiveAutoTL
DefaultGroupName=BiliLiveAutoTL
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=BiliLiveAutoTL-Setup-{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\assets\app.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UsePreviousAppDir=yes
CloseApplications=no
RestartApplications=no
Uninstallable=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："

[Files]
Source: "{#PayloadDir}\*"; DestDir: "{app}\_install\{#AppVersion}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\BiliLiveAutoTL\BiliLiveAutoTL 设置"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\tools\settings_gui.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\app.ico"
Name: "{userdesktop}\BiliLiveAutoTL 设置"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: """{app}\tools\settings_gui.py"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\app.ico"; Tasks: desktopicon

[UninstallDelete]
Type: filesandordirs; Name: "{app}\src"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\assets"
Type: filesandordirs; Name: "{app}\docs"
Type: filesandordirs; Name: "{app}\manual"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\wheelhouse"
Type: filesandordirs; Name: "{app}\installer"
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\_install"
Type: files; Name: "{app}\*.bat"
Type: files; Name: "{app}\requirements*.txt"
Type: files; Name: "{app}\README.md"
Type: files; Name: "{app}\VERSION"
Type: files; Name: "{app}\models.json"
Type: files; Name: "{app}\pytest.ini"
Type: files; Name: "{app}\config.example.json"
Type: files; Name: "{app}\用户设置.example.ini"
Type: files; Name: "{app}\提示词.example.txt"
Type: files; Name: "{app}\components.example.json"
Type: files; Name: "{app}\update_in_progress.json"

[Code]
var
  InstallFailed: Boolean;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpFinished) and InstallFailed;
end;

function HasEntries(const Dir: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := False;
  if not DirExists(Dir) then
    Exit;
  if FindFirst(AddBackslash(Dir) + '*', FindRec) then
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') and
         (Pos('unins', Lowercase(FindRec.Name)) <> 1) and
         (FindRec.Name <> '_install') then
      begin
        Result := True;
        Exit;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Dir := WizardDirValue;
    if HasEntries(Dir) and
       not FileExists(AddBackslash(Dir) + 'install.json') then
    begin
      MsgBox('请选择空目录，或已有的 BiliLiveAutoTL 安装目录。',
             mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Exe, Params, Marker: String;
  Content: AnsiString;
begin
  if CurStep = ssPostInstall then
  begin
    if WizardSilent then
      Exe := ExpandConstant(
        '{app}\_install\{#AppVersion}\python\python.exe')
    else
      Exe := ExpandConstant(
        '{app}\_install\{#AppVersion}\python\pythonw.exe');
    Params :=
      '"' + ExpandConstant(
        '{app}\_install\{#AppVersion}\installer\installer_gui.py') +
      '" --payload "' + ExpandConstant(
        '{app}\_install\{#AppVersion}') +
      '" --target "' + ExpandConstant('{app}') + '"';
    if WizardSilent then
      Params := Params + ' --quiet';
    if (not Exec(Exe, Params, ExpandConstant('{app}'),
                 SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode)) or
       (ResultCode <> 0) then
    begin
      InstallFailed := True;
      MsgBox('安装没有完成，请重新运行安装包。', mbError, MB_OK);
      Abort;
    end;
    DelTree(ExpandConstant('{app}\_install'), True, True, True);
  end;
  if CurStep = ssDone then
  begin
    Marker := ExpandConstant('{app}\install.json');
    if (not FileExists(Marker)) or
       (not LoadStringFromFile(Marker, Content)) or
       (Pos('"version": "{#AppVersion}"', Content) = 0) then
    begin
      InstallFailed := True;
      MsgBox('安装没有完成，请重新运行安装包。', mbError, MB_OK);
      Abort;
    end;
  end;
end;
