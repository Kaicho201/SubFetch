; Light Web/Bootstrapper Inno Setup script for SubFetch with multi-source redundancy & recovery guidance
#define MyAppName "SubFetch"
#ifndef MyAppVersion
  #define MyAppVersion "0.2.0"
#endif
#define MyAppPublisher "SubFetch"
#define MyAppExeName "SubFetch.exe"

[Setup]
AppId={{8D6E4A2F-59C3-4E91-9A1D-3B7F60C8E412}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion} (Light)
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=D:\Subfetch
OutputBaseFilename=SubFetch-Setup-{#MyAppVersion}-light
SetupIconFile=..\assets\subfetch.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "addtopath"; Description: "Add subfetch CLI to PATH (run 'subfetch' in any terminal)"; GroupDescription: "System Integration:"
Name: "contextmenu"; Description: "Add 'Download Subtitles with SubFetch' to Windows Explorer right-click menu"; GroupDescription: "System Integration:"

[Files]
Source: "..\build_light\SubFetch.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\subfetch.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\pyproject.toml"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}\app"; Flags: ignoreversion
Source: "..\src\*"; DestDir: "{app}\app\src"; Excludes: "__pycache__,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "bootstrap_deps.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "Repair-Dependencies.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "DEPENDENCIES_GUIDE.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autoprograms}\{#MyAppName}\Repair or Install Dependencies"; Filename: "{app}\Repair-Dependencies.bat"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autoprograms}\{#MyAppName}\Dependency Installation Guide"; Filename: "{app}\DEPENDENCIES_GUIDE.txt"
Name: "{autoprograms}\{#MyAppName}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Explorer right-click menu for folders
Root: HKA; Subkey: "Software\Classes\Directory\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\Directory\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

; Explorer right-click menu for video files
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mkv\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mkv\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mkv\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mp4\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mp4\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mp4\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.avi\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.avi\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.avi\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mov\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mov\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.mov\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.m4v\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.m4v\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.m4v\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webm\shell\SubFetch"; ValueType: string; ValueName: ""; ValueData: "Download Subtitles with SubFetch"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webm\shell\SubFetch"; ValueType: string; ValueName: "Icon"; ValueData: """{app}\{#MyAppExeName}"",0"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.webm\shell\SubFetch\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey; Tasks: contextmenu

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\bin"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"
Type: files; Name: "{app}\install.log"
Type: files; Name: "{app}\FFMPEG_MISSING.txt"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent; Check: BootstrapSucceeded

[Code]
var
  BootstrapOk: Boolean;

function BootstrapSucceeded: Boolean;
begin
  Result := BootstrapOk;
end;

function GetEnvRootKey: Integer;
begin
  if IsAdminInstallMode then
    Result := HKEY_LOCAL_MACHINE
  else
    Result := HKEY_CURRENT_USER;
end;

function GetEnvSubkey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

procedure EnvAddPath(Path: String);
var
  Paths: String;
  RootKey: Integer;
  Subkey: String;
begin
  RootKey := GetEnvRootKey;
  Subkey := GetEnvSubkey;
  if not RegQueryStringValue(RootKey, Subkey, 'Path', Paths) then
    Paths := '';
  if Pos(';' + UpperCase(Path) + ';', ';' + UpperCase(Paths) + ';') > 0 then
    Exit;
  if (Length(Paths) > 0) and (Paths[Length(Paths)] <> ';') then
    Paths := Paths + ';';
  Paths := Paths + Path;
  RegWriteExpandStringValue(RootKey, Subkey, 'Path', Paths);
end;

procedure EnvRemovePath(Path: String);
var
  Paths: String;
  P: Integer;
  RootKey: Integer;
  Subkey: String;
begin
  RootKey := GetEnvRootKey;
  Subkey := GetEnvSubkey;
  if not RegQueryStringValue(RootKey, Subkey, 'Path', Paths) then
    Exit;
  P := Pos(';' + UpperCase(Path) + ';', ';' + UpperCase(Paths) + ';');
  if P = 0 then
    Exit;
  if P = 1 then
    Delete(Paths, 1, Length(Path) + 1)
  else
    Delete(Paths, P - 1, Length(Path) + 1);
  RegWriteExpandStringValue(RootKey, Subkey, 'Path', Paths);
end;

procedure RunDependencyBootstrap;
var
  AppDir: String;
  Params: String;
  ResultCode: Integer;
  DummyCode: Integer;
  ShowMode: Integer;
  Reason: String;
  Msg: String;
begin
  BootstrapOk := False;
  AppDir := ExpandConstant('{app}');
  Params := '-NoProfile -ExecutionPolicy Bypass -File "' + AppDir + '\bootstrap_deps.ps1" -AppDir "' + AppDir + '"';
  if WizardSilent then
  begin
    Params := Params + ' -Silent';
    ShowMode := SW_HIDE;
  end
  else
  begin
    ShowMode := SW_SHOWNORMAL;
  end;

  WizardForm.StatusLabel.Caption := 'Checking local Python & FFmpeg and installing dependencies...';
  if not Exec('powershell.exe', Params, AppDir, ShowMode, ewWaitUntilTerminated, ResultCode) then
  begin
    ResultCode := 1;
  end;

  if ResultCode = 0 then
  begin
    BootstrapOk := True;
    if (not WizardSilent) and FileExists(AppDir + '\FFMPEG_MISSING.txt') then
    begin
      Msg :=
        'SubFetch installed successfully and online subtitle downloads are ready!' + #13#10 + #13#10 +
        'Note: FFmpeg could not be downloaded automatically, so embedded track extraction from MKV/MP4 files is disabled until FFmpeg is installed.' + #13#10 + #13#10 +
        'To add FFmpeg later, run in PowerShell:' + #13#10 +
        '  winget install --id Gyan.FFmpeg.Essentials -e' + #13#10 +
        'and then run "Repair-Dependencies.bat" inside the SubFetch folder.';
      MsgBox(Msg, mbInformation, MB_OK);
    end;
    Exit;
  end;

  if WizardSilent then
    Exit;

  if ResultCode = 2 then
    Reason := 'Python 3.11+ was not found locally and automatic installation failed.'
  else if ResultCode = 3 then
    Reason := 'SubFetch Python packages could not be downloaded from PyPI.'
  else
    Reason := 'Dependency bootstrap exited with code ' + IntToStr(ResultCode) + '.';

  Msg :=
    Reason + #13#10 + #13#10 +
    'How to complete setup:' + #13#10 +
    '  1. Check internet/VPN/proxy and run "Repair-Dependencies.bat" (in the SubFetch folder or Start Menu).' + #13#10 +
    '  2. Or install Python 3.11+ manually via:' + #13#10 +
    '       winget install --id Python.Python.3.13 -e' + #13#10 +
    '       (or https://www.python.org/downloads/windows/)' + #13#10 +
    '  3. Or use the offline installer: SubFetch-Setup-0.1.0.exe' + #13#10 + #13#10 +
    'Would you like to open DEPENDENCIES_GUIDE.txt now for step-by-step instructions?';

  if MsgBox(Msg, mbError, MB_YESNO) = IDYES then
  begin
    Exec('notepad.exe', '"' + AppDir + '\DEPENDENCIES_GUIDE.txt"', AppDir, SW_SHOWNORMAL, ewNoWait, DummyCode);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    if WizardIsTaskSelected('addtopath') then
      EnvAddPath(ExpandConstant('{app}\bin'));
    RunDependencyBootstrap;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    EnvRemovePath(ExpandConstant('{app}\bin'));
end;
