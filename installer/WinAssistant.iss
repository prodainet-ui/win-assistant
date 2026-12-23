; Установщик «Помощника Windows» (Inno Setup 6)
; Ставится для текущего пользователя, без прав администратора.
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{8C1F6A52-3B7D-4E1A-9F4C-6E2B7A1D9C30}
AppName=Помощник Windows
AppVersion={#AppVersion}
AppVerName=Помощник Windows {#AppVersion}
AppPublisher=prodainet-ui
AppPublisherURL=https://prodainet-ui.github.io/win-assistant/
AppSupportURL=https://github.com/prodainet-ui/win-assistant
DefaultDirName={localappdata}\Programs\WinAssistant
DefaultGroupName=Помощник Windows
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=WinAssistant-Setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\assistant\assets\app.ico
UninstallDisplayName=Помощник Windows
UninstallDisplayIcon={app}\WinAssistant.exe
CloseApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "..\dist\WinAssistant\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Помощник Windows"; Filename: "{app}\WinAssistant.exe"
Name: "{group}\Удалить Помощник Windows"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Помощник Windows"; Filename: "{app}\WinAssistant.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\WinAssistant.exe"; Description: "Запустить Помощник Windows"; Flags: nowait postinstall skipifsilent
; После тихого автообновления программа запускается снова сама
Filename: "{app}\WinAssistant.exe"; Flags: nowait; Check: WizardSilent

; Настройки и журнал в %APPDATA%\WinAssistant при удалении сохраняются (ключ, история).
