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
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\app_icon.ico"
Name: "{commondesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon; IconFilename: "{app}\app_icon.ico"

[Run]
; Install VC++ runtime first if bundled (silent). If it is already installed, it should no-op.
Filename: "{tmp}\vcredist_x64.exe"; Parameters: "/install /quiet /norestart"; \
  StatusMsg: "필수 런타임 설치 중..."; Flags: runhidden waituntilterminated skipifdoesntexist

; Launch app after install
Filename: "{app}\{#AppExeName}"; Description: "프로그램 실행"; Flags: nowait postinstall skipifsilent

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

function UninstallPreviousVersion(): Boolean;
var
  UninstallString: String;
  ResultCode: Integer;
begin
  Result := True;
  UninstallString := GetUninstallString();
  if UninstallString <> '' then
  begin
    UninstallString := RemoveQuotes(UninstallString);
    // Silent remove of the previous install, then this setup installs fresh files.
    if not Exec(UninstallString, '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  NeedsRestart := False;
  Result := '';
  if not UninstallPreviousVersion() then
    Result := '이전 버전을 제거하지 못했습니다. 프로그램을 모두 종료한 뒤 다시 시도하세요.';
end;
