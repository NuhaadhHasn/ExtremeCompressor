; Inno Setup script for ExtremeCompressor (E3). UNBUILT: see packaging\README.md.
; Build:  iscc /DAppVersion=0.1.5 packaging\installer.iss   (after PyInstaller made dist\ExtremeCompressor)

#ifndef AppVersion
  #define AppVersion "0.1.5"
#endif

[Setup]
; Keep this GUID: it is how a later installer recognises (and upgrades) this one.
AppId={{7D57A03D-876B-4BF2-9569-D11D4F586D01}
AppName=ExtremeCompressor
AppVersion={#AppVersion}
AppPublisher=NuhaadhHasn
DefaultDirName={autopf}\ExtremeCompressor
DefaultGroupName=ExtremeCompressor
; Per user, no administrator: the Explorer menu is per user too (HKCU), and nothing here needs more.
PrivilegesRequired=lowest
; No "install for all users" override: an elevating account would run `shell install` into ITS OWN HKCU, and
; Program Files is not writable by the tool downloader (toolfetch keeps its tools beside the app).
; Close a running window (Restart Manager) before replacing or removing its files.
; While a window is open (it holds the mutex checked in [Code] below, gui/singleinstance.py) neither Setup
; nor the uninstaller touches the files: an uninstall used to remove the uninstall entry and leave every
; file behind. It is checked there and not with the `AppMutex` directive because that checks once, at
; once: the in-app update starts a silent Setup and closes its window a moment later, and Setup exited 1.
CloseApplications=yes
RestartApplications=no
OutputDir=..\dist
OutputBaseFilename=ExtremeCompressor-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\ExtremeCompressor.exe
; The wizard and the installer file itself (assets\app.ico is made from assets\app-icon.svg by packaging\make_icon.py).
SetupIconFile=..\assets\app.ico
; What Windows shows for the installer file itself (Properties, SmartScreen, a signing service's metadata check). Inno wants four
; numbers in VersionInfoVersion; the strings match the programs it installs (packaging/exe_version_info.py).
VersionInfoCompany=NuhaadhHasn
VersionInfoProductName=ExtremeCompressor
VersionInfoDescription=ExtremeCompressor setup
VersionInfoCopyright=Copyright (c) 2026 Nuhaadh Hasan. MIT License
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}

[Tasks]
; Offered on a FIRST install only. Setup remembers a ticked box, so asking again on every update put the menu back
; for a person who had removed it in Settings. After the first install the menu is switched in Settings.
Name: contextmenu; Description: "Add ""ExtremeCompressor"" (compress, extract, test) to the Explorer right-click menu"; GroupDescription: "Explorer:"; Check: FirstInstall
Name: desktopicon; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\ExtremeCompressor\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; The licence texts a binary release owes (PySide6 is LGPL-3.0): ours, the notices, and the LGPL/GPL texts.
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD-PARTY-NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\ExtremeCompressor"; Filename: "{app}\ExtremeCompressor.exe"
Name: "{autodesktop}\ExtremeCompressor"; Filename: "{app}\ExtremeCompressor.exe"; Tasks: desktopicon

[Run]
; A first install ADDS the menu when its box is ticked.
Filename: "{app}\excmp.exe"; Parameters: "shell install"; Flags: runhidden; Tasks: contextmenu; Check: FirstInstall
; An update never adds it. `shell repair` brings a menu that is ALREADY there up to date (it replaces the one flat
; "Compress with ExtremeCompressor" verb of 0.1.5 and earlier with the submenu, so nothing shows twice) and does
; nothing for a person who has no menu, whether they never added it or removed it in Settings.
Filename: "{app}\excmp.exe"; Parameters: "shell repair"; Flags: runhidden; Check: IsUpgrade
Filename: "{app}\ExtremeCompressor.exe"; Description: "Launch ExtremeCompressor"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\excmp.exe"; Parameters: "shell uninstall"; Flags: runhidden; RunOnceId: "RemoveShellMenu"

[Code]
const
  RunningMutex = 'ExtremeCompressor-running';   // gui/singleinstance.py RUNNING_MUTEX

// A silent run (the in-app update) gives the window up to 20 s to finish closing; an interactive run
// refuses at once, as AppMutex did, and says why. The caller says whether the run is silent: Setup may only ask
// WizardSilent() and the uninstaller only UninstallSilent(); each is a run-time error in the other.
function WindowGone(const Silent: Boolean; const Action: String): Boolean;
var
  Waited: Integer;
begin
  Waited := 0;
  if Silent then
    while CheckForMutexes(RunningMutex) and (Waited < 20000) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  Result := not CheckForMutexes(RunningMutex);
  if (not Result) and (not Silent) then
    MsgBox('ExtremeCompressor is running. Close it, then ' + Action + ' again.', mbError, MB_OK);
end;

var
  WasInstalled: Boolean;   // an earlier version was installed for this user when Setup started

function IsUpgrade(): Boolean;
begin
  Result := WasInstalled;
end;

function FirstInstall(): Boolean;
begin
  Result := not WasInstalled;
end;

function InitializeSetup(): Boolean;
begin
  // Looked up here, before anything is installed: by the time [Run] runs, this key exists either way.
  // The GUID is AppId above.
  WasInstalled := RegKeyExists(HKEY_CURRENT_USER,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{7D57A03D-876B-4BF2-9569-D11D4F586D01}_is1');
  Result := WindowGone(WizardSilent(), 'run Setup');
end;

function InitializeUninstall(): Boolean;
begin
  Result := WindowGone(UninstallSilent(), 'uninstall');
end;
