; Inno Setup script. Build after PyInstaller:  iscc /DAppVersion=0.2.2 installer.iss
#ifndef AppVersion
  #define AppVersion "0.2.2"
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
; stop only the installed copy (a running portable Easydict elsewhere is left alone)
Filename: "powershell.exe"; WorkingDir: "{app}"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$p = (Get-Location).ProviderPath.TrimEnd('\') + '\'; Get-Process Easydict -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -and $_.Path.StartsWith($p, [StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force"""; Flags: runhidden; RunOnceId: "StopEasydict"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Easydict"; Flags: uninsdeletevalue dontcreatekey
