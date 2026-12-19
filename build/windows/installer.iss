; Inno Setup script for BandusCollector (Windows x64)
; Build (after installing Inno Setup 6):
;   ISCC.exe build\windows\installer.iss

#define AppName "BandusCollector"
#define AppExeName "BandusCollector.exe"
#define AppPublisher "BandusCollector"
#define AppURL "https://github.com/lycian44-cloud/banduscollecter"
; Must match [Setup] AppId (without outer braces escaping).
#define AppGuid "7D0BC4A1-1B50-4A7E-9EEB-2D916F9A5D1A"

; Allow overriding version via ISCC /DAppVersion=1.2.3
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{7D0BC4A1-1B50-4A7E-9EEB-2D916F9A5D1A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
SetupIconFile=..\..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=..\..\artifacts
OutputBaseFilename={#AppName}-Setup-win-x64-{#AppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern
; Upgrade: close running app, then remove previous install before copying new files.
AppMutex=BandusCollector_SingleInstance
CloseApplications=force
CloseApplicationsFilter={#AppExeName}
RestartApplications=no
UsePreviousAppDir=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕화면 아이콘 생성"; GroupDescription: "추가 작업:"; Flags: unchecked

[Files]
; App binaries (PyInstaller onedir output)
Source: "..\..\dist\BandusCollector\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

; Optional VC++ Runtime installer (user-supplied)
; Place vcredist_x64.exe next to this script if you want it bundled.
Source: "vcredist_x64.exe"; DestDir: "{tmp}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
; Use the exe icon. A missing app_icon.ico made shortcuts show a blank page icon.
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\{#AppExeName}"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon; IconFilename: "{app}\{#AppExeName}"

[Run]
; Install VC++ runtime first if bundled (silent). If it is already installed, it should no-op.
Filename: "{tmp}\vcredist_x64.exe"; Parameters: "/install /quiet /norestart"; \
  StatusMsg: "필수 런타임 설치 중..."; Flags: runhidden waituntilterminated skipifdoesntexist

; Launch app after install.
; An in-app update starts this installer from the frozen exe, so the new
; process inherits PyInstaller _PYI_* variables that still point at the
; previous %TEMP%\_MEI* folder. Reset them before launching the app.
Filename: "{cmd}"; Parameters: "/C set PYINSTALLER_RESET_ENVIRONMENT=1&& start """" /D ""{app}"" ""{app}\{#AppExeName}"""; Description: "프로그램 실행"; Flags: nowait postinstall skipifsilent runhidden

[Code]
function GetUninstallString(): String;
var
  UninstKey: String;
  UninstallString: String;
begin
  Result := '';
  UninstKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppGuid}_is1';
  if not RegQueryStringValue(HKLM, UninstKey, 'UninstallString', UninstallString) then
    RegQueryStringValue(HKCU, UninstKey, 'UninstallString', UninstallString);
  Result := UninstallString;
end;

procedure CloseRunningApp();
var
  ResultCode: Integer;
begin
  // The updater quits the app, but a manual setup run can still find it open.
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExeName} /T', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(800);
end;

function WaitForPreviousUninstall(): Boolean;
var
  Tries: Integer;
begin
  Result := False;
  for Tries := 1 to 60 do
  begin
    if GetUninstallString() = '' then
    begin
      Result := True;
      Exit;
    end;
    Sleep(500);
  end;
end;

function UninstallPreviousVersion(): Boolean;
var
  UninstallString: String;
  InstallDir: String;
  ResultCode: Integer;
begin
  Result := True;
  UninstallString := RemoveQuotes(GetUninstallString());
  if UninstallString = '' then
    Exit;
  if not FileExists(UninstallString) then
  begin
    Result := False;
    Exit;
  end;
  InstallDir := ExtractFileDir(UninstallString);
  // _?= keeps the uninstaller in this process, so the wait covers the whole removal.
  // The path after _?= must stay unquoted.
  if not Exec(
    UninstallString,
    '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES _?=' + InstallDir,
    InstallDir,
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  ) then
  begin
    Result := False;
    Exit;
  end;
  if ResultCode <> 0 then
  begin
    Result := False;
    Exit;
  end;
  if not WaitForPreviousUninstall() then
    Result := False;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  NeedsRestart := False;
  Result := '';
  CloseRunningApp();
  if not UninstallPreviousVersion() then
    Result := '이전 버전을 제거하지 못했습니다. 프로그램을 모두 종료한 뒤 다시 시도하세요.';
end;
