; Bộ cài (Inno Setup 6). Cài cho tài khoản Windows hiện tại, không cần quyền admin.
; Cấu hình nằm ở %APPDATA%\DebtLetter nên cập nhật / gỡ cài đặt không làm mất.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#define MyAppName "Thư xác nhận công nợ"

[Setup]
AppId={{B3D0C5A2-6E4F-4C59-8E0B-7A41D9C2F613}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=IMV
VersionInfoVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\DebtLetter
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=ThuCongNo-Setup-{#MyAppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\DebtLetter.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\DebtLetter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\DebtLetter.exe"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\DebtLetter.exe"

[Run]
Filename: "{app}\DebtLetter.exe"; Description: "Mở {#MyAppName}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\DebtLetter.exe"; Flags: nowait; Check: RelaunchRequested

[Code]
function RelaunchRequested: Boolean;
var
  i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/RELAUNCH') = 0 then
      Result := True;
end;

function InitializeSetup: Boolean;
begin
  { Cập nhật trong app: chờ app cũ đóng hẳn }
  if RelaunchRequested then
    Sleep(3000);
  Result := True;
end;
