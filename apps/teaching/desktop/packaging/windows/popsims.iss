; Inno Setup script of the popsims desktop program for Windows: a per-user installation (no
; administrator rights), a Start-menu entry, an optional desktop shortcut and an uninstaller.
; Compiled by tools/build_installer.py, which passes AppVersion, SourceDir (the PyInstaller
; folder), OutputDir, IconFile and Arch. The program is not code-signed (README.md).

#ifndef AppVersion
  #error AppVersion is not defined: compile through tools/build_installer.py
#endif

[Setup]
; a fixed identifier, so that a later version replaces this one
AppId={{3B7C2E91-5A4D-4F6E-9B8A-1C2D3E4F5A6B}
AppName=popsims
AppVersion={#AppVersion}
AppVerName=popsims {#AppVersion}
AppPublisher=Samuel J. Clark
AppPublisherURL=https://github.com/sinafala/popsims
DefaultDirName={localappdata}\Programs\popsims
DefaultGroupName=popsims
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=popsims-{#AppVersion}-windows-{#Arch}-setup
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\popsims.exe
LicenseFile={#SourceDir}\_internal\popsims_resources\LICENSE.md
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\popsims"; Filename: "{app}\popsims.exe"
Name: "{userdesktop}\popsims"; Filename: "{app}\popsims.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\popsims.exe"; Description: "Start popsims"; Flags: nowait postinstall skipifsilent

; the program's own log and caches (platformdirs: %LOCALAPPDATA%\popsims), so that an uninstall
; leaves nothing of them behind
[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\popsims"
