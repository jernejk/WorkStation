; WorkStation setup: one file to share with colleagues. Built by desktop\build.ps1 -Installer, which passes
; the version and the built app folder. Installs for the current user only (no admin), in the same folder as
; Install.cmd did, so it upgrades either. The data in %LOCALAPPDATA%\WorkStation\app is never touched.
; Upgrading from Station @ Work (0.5.x, same AppId): it quits the old app, removes %LOCALAPPDATA%\Programs\StationAtWork
; and the old shortcuts, and the app moves its data folder to the new name when it first starts (launcher.move_data).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Source
  #define Source "dist\WorkStation"
#endif
#ifndef Privacy
  #define Privacy "build\privacy.rtf"
#endif

[Setup]
AppId={{6E4C2A1B-5D7F-4B0E-9C3A-2F8D1E6B7A40}
AppName=WorkStation
AppVersion={#AppVersion}
AppPublisher=Loryan Strant
AppPublisherURL=https://github.com/loryanstrant/WorkStation
AppSupportURL=https://github.com/loryanstrant/WorkStation/issues
AppUpdatesURL=https://github.com/loryanstrant/WorkStation/releases
AppCopyright=Copyright (c) 2026 Loryan Strant. MIT License.
VersionInfoVersion={#AppVersion}
VersionInfoProductName=WorkStation
VersionInfoProductTextVersion={#AppVersion}
VersionInfoDescription=WorkStation setup
DefaultDirName={localappdata}\Programs\WorkStation
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=WorkStation-Setup-{#AppVersion}
SetupIconFile={#GetEnv("SAW_ICON")}
UninstallDisplayIcon={app}\WorkStation.exe
UninstallDisplayName=WorkStation
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Excludes: "install.ps1,Install.cmd"; Flags: recursesubdirs createallsubdirs ignoreversion
; Shown on the privacy page, not installed.
Source: "{#Privacy}"; DestName: "privacy.rtf"; Flags: dontcopy

[InstallDelete]
; Left by Install.cmd installs.
Type: files; Name: "{app}\install.ps1"
Type: files; Name: "{app}\Install.cmd"
; Station @ Work (0.5.x), before the rename: its program folder and shortcuts.
Type: filesandordirs; Name: "{localappdata}\Programs\StationAtWork"
Type: files; Name: "{userprograms}\Station @ Work.lnk"
Type: files; Name: "{userdesktop}\Station @ Work.lnk"

[Icons]
Name: "{userprograms}\WorkStation"; Filename: "{app}\WorkStation.exe"
Name: "{userdesktop}\WorkStation"; Filename: "{app}\WorkStation.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "A desktop shortcut"
; Ticked unless an upgrade finds it turned off (StartupTask in [Code]), with why it matters under the list.
Name: "startup"; Description: "Start WorkStation when I sign in (recommended)"

[Registry]
; Install.cmd's own Settings > Apps entry: this setup's replaces it.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Uninstall\StationAtWork"; Flags: deletekey dontcreatekey
; The same value the tray's "Start when I sign in" sets.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WorkStation"; ValueData: """{app}\WorkStation.exe"" --background"; Tasks: startup; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "WorkStation"; Flags: uninsdeletevalue dontcreatekey
; Station @ Work's: the app renames it to WorkStation when it first starts (start at sign-in stays on); removed on uninstall.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Station @ Work"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\WorkStation.exe"; Description: "Open WorkStation"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\WorkStation.exe"; Parameters: "--quit"; RunOnceId: "QuitStation"; Flags: skipifdoesntexist

[UninstallDelete]
; Update now puts in files this setup didn't (a new version's), and Python leaves __pycache__: remove the whole app
; folder. WorkStation's data is elsewhere (%LOCALAPPDATA%\WorkStation\app) and stays.
Type: filesandordirs; Name: "{app}"

[Code]
// The data folder: WorkStation's, or Station @ Work's if it hasn't been moved yet (the app moves it when it starts).
function DataFolder(): String;
begin
  Result := ExpandConstant('{localappdata}\WorkStation\app');
  if not DirExists(Result) and DirExists(ExpandConstant('{localappdata}\StationAtWork\app')) then
    Result := ExpandConstant('{localappdata}\StationAtWork\app');
end;

// For "What's new": the version this replaces, from its Settings > Apps entry (this setup's, or Install.cmd's), left in
// the data folder for WorkStation to read. If a note is already there (an update WorkStation hasn't been opened since), it's
// kept, so nothing in between is skipped.
procedure NoteUpgradedFrom();
var
  Prev, Note: String;
begin
  if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E4C2A1B-5D7F-4B0E-9C3A-2F8D1E6B7A40}_is1', 'DisplayVersion', Prev) then
    if not RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\StationAtWork', 'DisplayVersion', Prev) then
      Exit;
  if (Prev = '') or (Prev = '{#AppVersion}') then
    Exit;
  Note := DataFolder() + '\upgraded-from.txt';
  if FileExists(Note) then
    Exit;
  ForceDirectories(ExtractFileDir(Note));
  SaveStringToFile(Note, Prev, False);
end;

// A running copy keeps its files open: ask it to quit (as Install.cmd does), and wait until its exe can be renamed.
procedure QuitAndWait(Exe: String);
var
  Code, I: Integer;
begin
  if not FileExists(Exe) then
    Exit;
  Exec(Exe, '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  for I := 1 to 30 do
  begin
    if RenameFile(Exe, Exe + '.check') then
    begin
      RenameFile(Exe + '.check', Exe);
      Break;
    end;
    Sleep(1000);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  NoteUpgradedFrom();
  QuitAndWait(ExpandConstant('{localappdata}\Programs\StationAtWork\StationAtWork.exe'));  // Station @ Work, before the rename
  QuitAndWait(ExpandConstant('{app}\WorkStation.exe'));
end;

const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

var
  StartupTaskSet: Boolean;

// Start at sign-in is ticked, since WorkStation only collects while it's running. An upgrade shows what's set now (the
// tray's "Start when I sign in" changes it), not what Inno remembers ticking last time, so turning it off is kept.
procedure StartupTask();
var
  Upgrade, On: Boolean;
begin
  Upgrade := RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E4C2A1B-5D7F-4B0E-9C3A-2F8D1E6B7A40}_is1') or
    RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\StationAtWork');
  On := RegValueExists(HKCU, RunKey, 'WorkStation') or RegValueExists(HKCU, RunKey, 'Station @ Work');
  if Upgrade and not On then
    WizardSelectTasks('!startup')
  else
    WizardSelectTasks('startup');
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpSelectTasks) and not StartupTaskSet then
  begin
    StartupTaskSet := True;
    StartupTask();
  end;
end;

// Why start at sign-in matters, under the options.
procedure StartupNote();
var
  Title, Note: TNewStaticText;
begin
  // Two options: the list only needs room for them, so the note sits just below.
  WizardForm.TasksList.Height := ScaleY(56);
  Title := TNewStaticText.Create(WizardForm);
  Title.Parent := WizardForm.SelectTasksPage;
  Title.Font.Style := [fsBold];
  Title.Caption := 'Why start it when you sign in?';
  Title.Left := WizardForm.TasksList.Left;
  Title.Top := WizardForm.TasksList.Top + WizardForm.TasksList.Height + ScaleY(12);
  Note := TNewStaticText.Create(WizardForm);
  Note.Parent := WizardForm.SelectTasksPage;
  Note.AutoSize := False;
  Note.WordWrap := True;
  Note.SetBounds(Title.Left, Title.Top + Title.Height + ScaleY(6), WizardForm.TasksList.Width, ScaleY(100));
  Note.Caption := 'WorkStation only collects while it''s running. If it doesn''t start when you sign in, nothing is ' +
    'collected until you remember to open it. It starts quietly in the tray by the clock, without opening a window.' + #13#10#13#10 +
    'To change this later, right-click the WorkStation icon in the tray and untick Start when I sign in.';
end;

// The privacy page: PRIVACY.md (as RTF, made by build.ps1 with desktop\privacy_rtf.py), and how to turn off the
// daily usage summary, which is on unless it's turned off in Settings. /TELEMETRY=off turns it off from the start, for
// IT installing for others: it leaves "off" in the data folder's telemetry.txt, which WorkStation starts from
// (saw/appconfig.py); turning it on or off in Settings → Privacy wins over it.
procedure InitializeWizard();
var
  Page: TWizardPage;
  Viewer: TRichEditViewer;
  Note: TNewStaticText;
  Rtf: AnsiString;
begin
  StartupNote();
  Page := CreateCustomPage(wpSelectTasks, 'Privacy',
    'What WorkStation keeps on your PC, and the one thing it sends.');
  Note := TNewStaticText.Create(Page);
  Note.Parent := Page.Surface;
  Note.AutoSize := False;
  Note.WordWrap := True;
  Note.SetBounds(0, Page.SurfaceHeight - ScaleY(66), Page.SurfaceWidth, ScaleY(66));
  Note.Caption := 'WorkStation sends counts and a random installation ID, never names or content. The ID links days and survives updates. ' +
    'Turn reporting off in Settings, then Privacy; the ID stays on this PC for reuse if reporting is turned back on.';
  Viewer := TRichEditViewer.Create(Page);
  Viewer.Parent := Page.Surface;
  Viewer.SetBounds(0, 0, Page.SurfaceWidth, Note.Top - ScaleY(10));
  Viewer.ReadOnly := True;
  Viewer.ScrollBars := ssVertical;
  Viewer.UseRichEdit := True;
  ExtractTemporaryFile('privacy.rtf');
  if LoadStringFromFile(ExpandConstant('{tmp}\privacy.rtf'), Rtf) then
    Viewer.RTFText := Rtf;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Telemetry: String;
begin
  if (CurStep = ssPostInstall) and (CompareText(ExpandConstant('{param:TELEMETRY|}'), 'off') = 0) then
  begin
    Telemetry := DataFolder() + '\telemetry.txt';
    ForceDirectories(ExtractFileDir(Telemetry));
    SaveStringToFile(Telemetry, 'off', False);
  end;
  // Unticked on the options page: turn it off, as the tray would. Silent installs leave it as it is.
  if (CurStep = ssPostInstall) and not WizardSilent() and not WizardIsTaskSelected('startup') then
  begin
    RegDeleteValue(HKCU, RunKey, 'WorkStation');
    RegDeleteValue(HKCU, RunKey, 'Station @ Work');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    SuppressibleMsgBox('WorkStation is removed. Your data is still in ' + ExpandConstant('{localappdata}') +
      '\WorkStation\app; delete that folder to remove it too.', mbInformation, MB_OK, IDOK);
end;
