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
  UninstallDeleteAll: Boolean;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpFinished) and InstallFailed;
end;

function CmdLineParamExists(const Param: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
  begin
    if CompareText(ParamStr(I), Param) = 0 then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

procedure UpdateUninstallRegistryEntry();
var
  Key: String;
  RootKey: Integer;
  Exe: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' +
    '{B7F1C0F4-8E3A-4C9A-9F5D-2B6E1A7C3D90}_is1';
  if RegKeyExists(HKLM, Key) then
    RootKey := HKLM
  else
    RootKey := HKCU;
  if not RegKeyExists(RootKey, Key) then
    Exit;
  Exe := ExpandConstant('"{app}\unins000.exe"');
  RegWriteStringValue(
    RootKey, Key, 'UninstallString',
    Exe + ' /SILENT /UNINSTALLPROMPT');
  RegWriteStringValue(
    RootKey, Key, 'QuietUninstallString', Exe + ' /VERYSILENT');
end;

function InitializeUninstall(): Boolean;
var
  Form: TSetupForm;
  Info: TNewStaticText;
  KeepBox: TNewCheckBox;
  OkButton, CancelButton: TNewButton;
  ButtonWidth: Integer;
begin
  UninstallDeleteAll := CmdLineParamExists('/DELETEALL');
  Result := True;
  if not CmdLineParamExists('/UNINSTALLPROMPT') then
    Exit;

  Form := CreateCustomForm(ScaleX(460), ScaleY(230), False, True);
  try
    Form.Caption := '卸载 BiliLiveAutoTL';

    Info := TNewStaticText.Create(Form);
    Info.Parent := Form;
    Info.Left := ScaleX(18);
    Info.Top := ScaleY(16);
    Info.Width := Form.ClientWidth - ScaleX(36);
    Info.Height := ScaleY(72);
    Info.WordWrap := True;
    Info.Caption :=
      '请选择卸载时是否保留相关组件和配置：' + #13#10 +
      '勾选：保留 ASR 运行时/模型、ffmpeg、Ollama、配置、术语表、日志等。' + #13#10 +
      '取消勾选：删除所有文件、组件和配置。';

    KeepBox := TNewCheckBox.Create(Form);
    KeepBox.Parent := Form;
    KeepBox.Left := ScaleX(18);
    KeepBox.Top := ScaleY(104);
    KeepBox.Width := Form.ClientWidth - ScaleX(36);
    KeepBox.Height := ScaleY(20);
    KeepBox.Caption := '保留相关组件和配置';
    KeepBox.Checked := True;

    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := '卸载';
    OkButton.ModalResult := mrOk;
    OkButton.Top := Form.ClientHeight - ScaleY(23 + 12);
    OkButton.Height := ScaleY(23);

    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Caption := '取消';
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;
    CancelButton.Top := OkButton.Top;
    CancelButton.Height := ScaleY(23);

    ButtonWidth := Form.CalculateButtonWidth([OkButton.Caption, CancelButton.Caption]);
    OkButton.Width := ButtonWidth;
    CancelButton.Width := ButtonWidth;
    CancelButton.Left := Form.ClientWidth - ScaleX(12) - ButtonWidth;
    OkButton.Left := CancelButton.Left - ScaleX(8) - ButtonWidth;

    Form.ActiveControl := KeepBox;
    if Form.ShowModal() <> mrOk then
    begin
      Result := False;
      Exit;
    end;
    UninstallDeleteAll := not KeepBox.Checked;
  finally
    Form.Free();
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and UninstallDeleteAll then
    DelTree(ExpandConstant('{app}'), True, True, True);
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
    UpdateUninstallRegistryEntry();
  end;
end;
