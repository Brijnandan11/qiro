; Inno Setup script for Qiro (Windows 10/11 x64).
; Build after PyInstaller has produced dist\Qiro\Qiro.exe:
;   iscc packaging\windows\Qiro.iss
; Output: installer\QiroSetup.exe

#define AppName "Qiro"
#define AppVersion "1.0.0"
#define AppPublisher "Qiro"
#define AppExeName "Qiro.exe"

[Setup]
AppId={{8E3B1F1C-5F8A-4F0D-9B1E-3A6F2C7D4E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\installer
OutputBaseFilename=QiroSetup
SetupIconFile=qiro.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Configuration lives in %APPDATA%\Qiro and is intentionally left on uninstall.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\..\dist\Qiro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; Add the install folder to the user PATH so `qiro` works in any new cmd/PowerShell
; window, like it does on Linux (Windows resolves `qiro` to `Qiro.exe`).
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Check: NeedsAddPath('{app}'); ChangesEnvironment: yes

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAddPath(Param: string): Boolean;
var
  OrigPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Param) + ';', ';' + Uppercase(OrigPath) + ';') = 0;
end;

procedure RemoveFromUserPath(Param: string);
var
  OrigPath, NewPath: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', OrigPath) then
    exit;
  NewPath := StringReplace(OrigPath, ';' + Param, '', [rfReplaceAll, rfIgnoreCase]);
  NewPath := StringReplace(NewPath, Param + ';', '', [rfReplaceAll, rfIgnoreCase]);
  NewPath := StringReplace(NewPath, ';;', ';', [rfReplaceAll, rfIgnoreCase]);
  if NewPath <> OrigPath then
    RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', NewPath);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveFromUserPath(ExpandConstant('{app}'));
end;
