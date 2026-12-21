[Setup]
AppName=Верстак
AppPublisher=Верстак
AppId={{7C1E5B0A-3D52-4E0F-9B7A-6F7D3A2C9E11}
AppVersion=0.53.11
DefaultDirName={autopf}\Verstak
DefaultGroupName=Верстак
SetupIconFile=assets\Verstak.ico
UninstallDisplayIcon={app}\Verstak.exe
OutputBaseFilename=Verstak-Setup
Compression=lzma
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "dist\Verstak\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Верстак"; Filename: "{app}\Verstak.exe"; IconFilename: "{app}\Verstak.exe"
Name: "{autodesktop}\Верстак"; Filename: "{app}\Verstak.exe"; IconFilename: "{app}\Verstak.exe"

[Run]
Filename: "{app}\Verstak.exe"; Description: "Запустить Верстак"; Flags: nowait postinstall skipifsilent
