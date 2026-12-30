; Installer for one user, without administrator rights.
[Setup]
AppId={{6E1C2C0B-1B2B-4B0E-9C38-5A7D0E1F4A21}
AppName=EiyaOpt
AppVersion={#Version}
AppPublisher=Yuma Ichikawa
AppPublisherURL=https://github.com/Yuma-Ichikawa/EiyaOpt
DefaultDirName={autopf}\EiyaOpt
DefaultGroupName=EiyaOpt
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\EiyaOpt.exe
ChangesAssociations=yes

[Languages]
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\EiyaOpt"; Filename: "{app}\EiyaOpt.exe"
Name: "{autodesktop}\EiyaOpt"; Filename: "{app}\EiyaOpt.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.eiya"; ValueType: string; ValueData: "EiyaOpt.Model"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\EiyaOpt.Model"; ValueType: string; ValueData: "EiyaOpt"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\EiyaOpt.Model\shell\open\command"; ValueType: string; ValueData: """{app}\EiyaOpt.exe"" ""%1"""

[Run]
Filename: "{app}\EiyaOpt.exe"; Description: "{cm:LaunchProgram,EiyaOpt}"; Flags: nowait postinstall skipifsilent
