; Inno Setup script for the MicrobitHub installer.
; Built by packaging/build.ps1 -Installer (needs Inno Setup 6: ISCC.exe), e.g.
;   ISCC.exe /DAppVersion=0.2.0 /DSourceExe=..\dist\MicrobitHub.exe packaging\installer.iss
;
; Installs for the current user only (no administrator rights needed, which
; school PCs often don't give), adds a Start menu shortcut, an optional desktop
; shortcut and an uninstaller. Settings (theme, last layout) stay in the
; registry under HKCU\Software\MicrobitHub and are kept on uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceExe
  #define SourceExe "..\dist\MicrobitHub.exe"
#endif

[Setup]
; Never change AppId: Windows uses it to find the installed copy to upgrade.
AppId={{45BDC0CD-359C-4B0F-9021-8540187D282B}
AppName=MicrobitHub
AppVersion={#AppVersion}
AppVerName=MicrobitHub {#AppVersion}
AppPublisher=MicrobitHub
AppPublisherURL=https://github.com/Iffwat/ElviraMicrobitHub
AppSupportURL=https://github.com/Iffwat/ElviraMicrobitHub/blob/main/docs/user-guide.md
DefaultDirName={autopf}\MicrobitHub
DefaultGroupName=MicrobitHub
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=MicrobitHub-Setup-{#AppVersion}
SetupIconFile=..\src\microbithub\assets\icon.ico
UninstallDisplayIcon={app}\MicrobitHub.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceExe}"; DestDir: "{app}"; DestName: "MicrobitHub.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\MicrobitHub"; Filename: "{app}\MicrobitHub.exe"; AppUserModelID: "MicrobitHub.Dashboard"
Name: "{autodesktop}\MicrobitHub"; Filename: "{app}\MicrobitHub.exe"; Tasks: desktopicon; AppUserModelID: "MicrobitHub.Dashboard"

[Run]
Filename: "{app}\MicrobitHub.exe"; Description: "{cm:LaunchProgram,MicrobitHub}"; Flags: nowait postinstall skipifsilent
