; Inno Setup script. Build after PyInstaller:  iscc /DAppVersion=0.3.0 installer.iss
#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif

[Setup]
AppId={{6F0B3C51-7C1A-4C55-9F3D-EA5D1C7B2E10}
AppName=Easydict
AppVersion={#AppVersion}
AppPublisher=Easydict for Windows contributors
DefaultDirName={localappdata}\Programs\Easydict
DefaultGroupName=Easydict
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=Easydict-{#AppVersion}-setup
SetupIconFile=easydict_win\resources\easydict.ico
UninstallDisplayIcon={app}\Easydict.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

; The wizard is English: Inno Setup ships no official Simplified Chinese translation, so the
; custom texts use the built-in {cm:...} messages instead of mixing two languages.
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "dist\Easydict\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Easydict"; Filename: "{app}\Easydict.exe"
Name: "{group}\{cm:UninstallProgram,Easydict}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Easydict"; Filename: "{app}\Easydict.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Easydict.exe"; Description: "{cm:LaunchProgram,Easydict}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; ask the running instance to quit cleanly first, then wait briefly before force-stopping only the installed copy
; (a running portable Easydict elsewhere is left alone)
Filename: "{app}\Easydict.exe"; Parameters: "--quit"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated; RunOnceId: "QuitEasydict"
Filename: "powershell.exe"; WorkingDir: "{app}"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$p = (Get-Location).ProviderPath.TrimEnd('\') + '\'; $procs = @(Get-Process Easydict -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -and $_.Path.StartsWith($p, [StringComparison]::OrdinalIgnoreCase) }); if ($procs.Count -gt 0) {{ $procs | Wait-Process -Timeout 2 -ErrorAction SilentlyContinue; $procs = @($procs | Where-Object {{ -not $_.HasExited }); if ($procs.Count -gt 0) {{ $procs | Stop-Process -Force -ErrorAction SilentlyContinue; $procs | Wait-Process -Timeout 5 -ErrorAction SilentlyContinue } }"""; Flags: runhidden; RunOnceId: "StopEasydict"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Easydict"; Flags: uninsdeletevalue dontcreatekey

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppDir, ExePath, Script: String;
  ResultCode: Integer;
begin
  Result := '';
  AppDir := ExpandConstant('{app}');
  ExePath := AddBackslash(AppDir) + 'Easydict.exe';
  if not FileExists(ExePath) then
    Exit;
  // Ask the running instance (v0.2.5+) to quit cleanly first; older versions reject --quit
  // and exit immediately, then PowerShell stops any copy running from {app}.
  if Exec(ExePath, '--quit', AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
    Sleep(500);
  Script := '-NoProfile -ExecutionPolicy Bypass -Command "' +
    '$p = (Get-Location).ProviderPath.TrimEnd(''\'') + ''\''; ' +
    '$procs = @(Get-Process Easydict -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($p, [StringComparison]::OrdinalIgnoreCase) }); ' +
    'if ($procs.Count -gt 0) { $procs | Stop-Process -Force -ErrorAction SilentlyContinue; $procs | Wait-Process -Timeout 5 -ErrorAction SilentlyContinue }"';
  Exec('powershell.exe', Script, AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;
