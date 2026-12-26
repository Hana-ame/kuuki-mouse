; kuuki-pad installer (Inno Setup 6)
; ASCII-only on purpose: Inno Setup reads UTF-8 only with BOM; keep this file
; language-neutral so it stays readable on every CI runner.
#define MyAppName "kuuki-pad"
#define MyAppPublisher "kuuki-mouse"
#define MyAppURL "https://github.com/Hana-ame/kuuki-mouse"
#define MyAppExeName "kuuki-pad.exe"
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0-dev"
#endif

[Setup]
AppId={{7A8F4C2D-2B1E-4C3A-9D6E-6A1B2C3D4E5F}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..
OutputBaseFilename=kuuki-pad-setup
SetupIconFile=
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardResizable=no
UninstallDisplayName={#MyAppName} {#MyAppVersion}
UninstallDisplayIcon={app}\{#MyAppExeName}
Uninstallable=yes
CloseApplications=yes
CloseApplicationsFilter=*.exe
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\dist\kuuki-pad\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\kuuki-pad\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "pad-README.txt"; DestDir: "{app}"; DestName: "README.txt"; Flags: ignoreversion

[Icons]
Name: "{group}\kuuki-pad"; Filename: "{app}\{#MyAppExeName}"; Comment: "Start kuuki-pad (phone remote console)"
Name: "{group}\README"; Filename: "{app}\README.txt"
Name: "{group}\Uninstall kuuki-pad"; Filename: "{uninstallexe}"
Name: "{autodesktop}\kuuki-pad"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Start kuuki-pad now"; \
    Flags: nowait postinstall skipifsilent unchecked

[Messages]
FinishedHeadingLabel=Installation complete
FinishedLabelNoIcons=kuuki-pad is installed; start it from the Start Menu.%n%nIt opens no local HTTP/WS port. It only connects outbound to the public PeerJS broker and prints a pairing URL/QR code with an access token.
ClickFinish=Finish