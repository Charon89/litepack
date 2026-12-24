# Releasing LitePack

This page grows with the release tasks (E7, E8-8). E5-2 starts it with the GUI's supported Windows versions
and how the GUI is built.

## Supported Windows versions (D-89 (7))

| | Minimum | Build |
|---|---|---|
| Windows 10 | 22H2 | 10.0.19045 |
| Windows 11 | 21H2 and later | 10.0.22000 |

Both on x64 and ARM64. The minimum is stated here, in the CI matrix (the `gui` job of
`.github/workflows/ci.yml` carries `windows-minimum: "10.0.19045"` and fails when this page names another
build), and enforced by E7-4's MSIX (`MinVersion`) and E7-5's installer (which stops with a message below
it). There is no Windows 10 runner on GitHub: CI builds and runs the GUI on `windows-2025`; Windows 10 22H2 is
checked by hand in E5-10.

The GUI needs the WebView2 runtime: Windows 11 ships it; most Windows 10 devices have it already, though Edge itself
does not count as the runtime (Microsoft's distribution guide,
https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution); the NSIS installer checks for the
runtime and runs Microsoft's bootstrapper when it is missing (`tauri.conf.json`, `downloadBootstrapper`;
`docs/notes/e7-design.md` §3).

## Building the GUI

The GUI is a Tauri 2 app with no Node toolchain: static files in `apps/gui/`, the host in `crates/lpk-gui`.

- Install the CLI through cargo, at the pinned version: `cargo install tauri-cli --version 2.12.4 --locked`.
- Build: from `crates/lpk-gui`, `cargo tauri build --ci` writes `target/release/lpk-gui.exe` (bundling is off
  until E7-4 and E7-5).
- Check the built exe: `bash crates/lpk-gui/smoke.sh <lpk.exe> <lpk-gui.exe> <scratch dir>` opens a generated
  archive from the command line and fails unless its listing reached the window.

The icons in `crates/lpk-gui/icons` are a generated placeholder (`icons/make-placeholder.py`, then
`cargo tauri icon`); the final set is the owner's (PLAN E5 decision (e)).

## The updater (E7-7)

`tauri-plugin-updater` =2.14.1, called from Rust alone (`crates/lpk-gui/src/updates.rs`; the plain-Rust parts in
`crates/lpk-gui/src/update.rs`). Design: `docs/notes/e7-design.md` section 6.

- **Endpoint and key.** `tauri.conf.json`'s `plugins.updater`: one HTTPS endpoint,
  `https://github.com/Charon89/litepack/releases/latest/download/latest.json`, `requireSignedVersion: true`,
  `windows.installMode: passive`, no `allowDowngrades` and no `dangerous*` option (a config test asserts all of
  this). The `pubkey` is the owner's minisign public key (E7-1), since 0.0.2; it is pinned in `ci.yml` as well, so a
  change of the key every installed copy trusts takes two edits. Before it was the placeholder `PLACEHOLDER_KEY`, with
  which the gate makes no request at all; `v0.0.2-rc.1` was built with that.
- **Flow.** With **Check for updates** on, the check runs once the window is up, at most once a day: the day is
  recorded in `update.json` in the local state folder before the request, so a failed check waits for tomorrow;
  when the day cannot be recorded (no state folder, a failed write) no check is made. The day is the UTC day of the
  system clock, so a clock set back (or forward) to another day can check again that day.
  A newer version shows its notes with **Install and restart**, **Later** (dismiss) and **Skip this version** (the
  version the check found, never one the page names, is stored in `update.json`; it is not offered again, a newer one
  is). Nothing installs without the first, which runs in this order (`updates::install_flow`, R323): the download
  and its verification first, so a failed or timed-out download leaves the GUI as it was; then the quit path (asks
  while an operation runs, then cancels; if the user keeps the operation, nothing installs and nothing is
  cancelled); then the plugin's `on_before_exit` closes the sessions and `install` starts the NSIS installer with
  `/P /UPDATE`, plus `/R` (restart) only when LitePack was started without arguments, since `/R` passes the launch's
  arguments on (`/ARGS`) and would replay a verb such as `--extract-here`; after a launch with arguments the user
  starts LitePack again. Then the process exits. If the installer does not start once the quit path has run, the GUI
  says so and exits rather than stay half-closed. Per user, no UAC.
  With the setting off, nothing is requested and `update.json` is not written.
- **The release prefix.** Before any download, a `url` outside `https://github.com/Charon89/litepack/releases/download/`
  is refused (`lpk_gui::update::RELEASE_DOWNLOAD_PREFIX`, built from the one `REPOSITORY` constant). The comparison is
  byte for byte on the parsed URL: no case folding of the path, and nothing but a path may follow the prefix.
- **Verification.** The plugin checks the downloaded installer's minisign signature against the compiled-in key, and
  with `requireSignedVersion` that the signature's trusted comment names the announced version (CVE-2026-95625).
- **Timeouts.** The check: 30 s (`CHECK_TIMEOUT`). The download: 10 minutes for the whole installer
  (`DOWNLOAD_TIMEOUT`).
- **Portable copies** (the `portable` marker) only notify: the notice links to
  `https://github.com/Charon89/litepack/releases/latest`; they never download or install, since the installer would
  turn the portable copy into an installed one.
- **The Store build** (E7-4) turns the `updater` cargo feature off (`--no-default-features`): its tree has no
  `tauri-plugin-updater` (`crates/lpk-gui/tests/updater_feature.rs` runs `cargo tree`), and the GUI shows no update
  setting. The Store updates it.
- **Test keys.** The tests (`updates.rs`) generate a minisign key pair at test time with the `minisign` dev-dependency
  (MIT), sign their manifests and payloads in memory, and serve them from a local server on `127.0.0.1` with plain
  HTTP allowed by the test configuration alone. No key, public or secret, of the tests is committed, so E7-1's
  `git log --all -S` for the secret-key header finds nothing. The tests cover: a correctly signed newer release
  verifies; a bad signature in the manifest, a tampered payload, and a validly signed older release announced as a
  newer version are each refused; a `url` off the release prefix is refused before any download (the server sees
  only `latest.json`); with the check off, the server sees no request; and the check runs once a day and does not
  offer a skipped version.
- **End to end (test 6, CI job `updater-e2e`).** Two test installers, N (the workspace version) and N+1 (N's patch bumped, as in the `installer` job), built with the
  `update-e2e` feature and `tauri.update-e2e.conf.json` chained after `tauri.nsis.conf.json` (tauri-cli 2.12.4 takes
  `--config` more than once), hold a key pair the job generates with `tauri signer generate` and deletes at its end.
  N+1 is signed with `tauri signer sign --app-version <N+1>` and served with `latest.json` from a Python server on
  `127.0.0.1:8737`. A payload with one byte flipped is refused first (nothing installs); then the hook
  (`LPK_GUI_UPDATE_E2E`) presses Install, and the job requires the steps check, download, verified, quit, install in
  that order, N+1's binaries, the registration and `Path`, the settings kept, and no residue after the uninstall.
  No shipped build holds the hook or the overlay: the `gui` job greps the release exe.
- **Startup after the update (R342).** tauri-bundler patches the bundle type into the packed `lpk-gui.exe`, so the job
  compares its hash with the token turned back (`scripts/e7-bundled-hash.py`), and it tracks the installer by process
  audit (started by `lpk-gui.exe` with `/P /UPDATE`, exit 0). Before the hand-off the GUI destroys its window (bounded,
  1.5 s), so its WebView2 releases the data folder; the new GUI retries its webview every 500 ms for 10 s, and a
  setup failure shows "LitePack could not start" and exits 1 instead of Tauri's panic (exit 101). When the data folder
  stays in use for 2 s (the browser process of a LitePack that ended abruptly still holds it), the GUI uses a second
  folder beside it, `WebView2-2` in the same local state folder, alternating between the two while both are in use
  (R362); a later start whose webview opens on the first folder removes the second in the background (R364). A panic,
  a failed start or a failed hand-off to the installer (R348: the process is held until the installer
  starts) appends a bounded local note to `crash.log` in the local state folder (portable: `data\`): the error, which can name a file
  path, and where in the code it happened; the last 8 at most, under 64 KiB; nothing is sent, and the uninstaller
  removes the folder. Test 6 fails on such a note, and on any non-zero exit of the installed `lpk-gui.exe` (4689).
- **The release's update files.** `scripts/updater-sign.py sign <version> --key <path>` is the owner's step, run on the
  owner's machine once the draft of a final version exists: it downloads the draft's two installers, checks them against
  `SHA256SUMS` and their attestations (made by `release.yml` from that tag), asks for the key's password once, signs both
  with `cargo tauri signer sign --app-version`, checks both signatures with its own Ed25519 verifier against the
  committed public key, writes `latest.json` and uploads the three files to the draft. `scripts/updater-sign.py verify
  <version>` repeats every check without a key; run it before publishing. Neither publishes. The secret key and its
  password stay with the owner: on removable media, with a copy in a password manager, never in git, on GitHub or in an
  agent's session. Losing either ends automatic updates for every installed copy (design section 6).

## Licence checks of the GUI

`cargo deny check` excludes `lpk-gui`, whose tree `crates/lpk-gui/deny.toml` checks for the Windows triples
it ships on: `cargo deny --manifest-path crates/lpk-gui/Cargo.toml check`. `THIRD-PARTY-NOTICES` covers the GUI
(`about-gui.toml`, `about-gui.hbs`, with the WebView2 loader's notice). The release exe must hold no symbol of
the MPL-2.0 crate `option-ext` (only `dirs-sys`'s Unix module uses it): CI greps the PDB.

## Artefacts

### The portable zip and the CLI zip (E7-6)

`python -I scripts/make-zips.py --bin target/release --arch x64|arm64 --version <version> --timestamp <seconds>
--out <folder>` writes two zips from the release binaries (`cargo build --release --locked -p lpk-cli -p lpk-check
-p lpk-worker-libarchive`, the `workers/` workspace's `cargo build --release --locked`, and `cargo tauri build --ci`
in `crates/lpk-gui`). They are unsigned until E7-1 to E7-3 land.

- `litepack-<version>-windows-<arch>-portable.zip` holds one top folder, `LitePack/`, with `lpk-gui.exe`, `lpk.exe`,
  `lpk-check.exe`, `lpk-worker.exe`, `lpk-worker-libarchive.exe`, the empty `portable` marker, `README.txt`,
  `THIRD-PARTY-NOTICES`, `LICENSE-APACHE` and `LICENSE-MIT`. It leaves out `lpk_shell.dll`: a portable copy registers
  no shell (R292), and its settings never show the "Open with" controls. With the marker, the GUI keeps its settings,
  recents, journal, opened entries and WebView2's data folder in `data\` beside the executable; when `data\` cannot be
  created or written it says so and exits non-zero (under `LPK_GUI_SMOKE_REPORT`, the error goes to the report instead
  of a message box), never falling back to `%APPDATA%` or `%LOCALAPPDATA%`.
- `litepack-<version>-windows-<arch>-cli.zip` holds the same files without `lpk-gui.exe` and the marker, with its own
  `README.txt` (no settings, no network).
- Both READMEs name the one footprint outside the folder: the `LitePack.Worker` AppContainer profile, created when a
  foreign archive is first opened and removed by `lpk-worker.exe --remove-profile`; the portable README also names
  the GUI's About box button "Remove the sandbox profile" (Settings, then About LitePack), which calls the same
  delete in process and is refused while an operation runs.
- Both are deterministic (R293): entries sorted, one timestamp for all of them (CI passes the commit's,
  `git log -1 --format=%ct`), fixed MS-DOS attributes, Deflate at level 9 through Python's `zipfile`. The bytes are
  identical for one Python build only, since its zlib and its `zipfile` shape them: CI pins Python 3.13.7 through
  `actions/setup-python`. A missing input fails before anything is written; both zips are written to temporary names
  and then renamed together, the old pair put back if a rename fails, so the folder never holds one old and one new
  zip. `python -I scripts/make-zips.py --self-test` builds each zip twice from dummy files and compares the bytes.

### The residue check

`scripts/e7-residue.py` (R291; E7-5 extends it with the installer's checks). `snapshot <out>` records every file,
folder and reparse point (junction or link, recorded and never followed) under `%APPDATA%` and `%LOCALAPPDATA%` (path,
size, modification time; walked through `\\?\` paths, so length never matters) and the keys and values of
`HKCU\Software`, `HKCU\Software\Classes` (the user's classes hive, exported on its own as well; the snapshot refuses
unless `Classes\Local Settings` is in it) and `HKCU\Environment` through `reg.exe export`. Every path it cannot read is
printed. **A snapshot records the user profile's registry**: it refuses to run unless `GITHUB_ACTIONS=true` or
`--on-ci` is given, and `--on-ci` is only for a disposable machine. LitePack's CI runs it on `windows-2025` only (R294);
the `--self-test` uses synthetic snapshots.

`diff <before> <after>` prints every added, removed or changed entry, and every path unreadable in either snapshot,
and exits 1 when any is not allowed. Allowed are the entries of its allow-list, which names Windows' own bookkeeping
one folder, key or value at a time with the reason beside each. That includes the AppContainer parent keys
(`AppContainer`, its `Mappings` and `Storage`) only when they are left empty (R301). With `--allow-worker-profile`, the
`LitePack.Worker` profile is allowed too, matched by its moniker and the SID its `Mappings` key names. With
`--require-worker-profile`, the profile is allowed, and the diff fails unless both its folder under
`%LOCALAPPDATA%\Packages` and its `Mappings` key were added. Key and value names are compared without case.

Windows and the WebView2 runtime keep a few records of their own, as they do for any app; LitePack's own data stays
in `data\`. The allow-list names them one at a time (R313, from the first full diff, CI run 42483731626):
- Records written while the GUI starts, by Windows' account broker (WAM), most likely for the WebView2 runtime (R315;
  their times fall inside the GUI step, and the CLI runs add none): its token cache
  (`%LOCALAPPDATA%\Microsoft\TokenBroker\Cache`, files of the shape `<40 hex>.tbres` directly in it), its credential
  file (`%LOCALAPPDATA%\Microsoft\Credentials`, names of 32 hex digits directly in it), the broker app's `PCT` and
  `PTT` values and the `AuthCookies\Live\Default\DIDC` `Data` value. So that the credential pattern cannot hide one
  of LitePack's own, the job fails if `cmdkey /list` shows a target containing `LitePack` or `lpk` after any run;
  any credential LitePack ever stores must use a target named after LitePack.
- Explorer's own icon and thumbnail caches, `%LOCALAPPDATA%\Microsoft\Windows\Explorer\iconcache_*.db` and
  `thumbcache_*.db`, changed only (never added), which it rewrites when it refreshes icons.
- Windows' cache of the display strings it loads from its own DLLs (MuiCache), filled when a program starts: the
  values of `Local Settings\MuiCache\<hex>\52C64B7E` (any hex subkey) named `@%SystemRoot%\System32\<name>.dll,-<n>`
  or `C:\Windows\system32,@<name>.dll,-<n>`, never a name pointing anywhere else (`urlmon.dll`, `elscore.dll`).
- The shell's display-string cache (MuiCache): the `Shell\MuiCache` key with
  `lpk-gui.exe`'s `ApplicationCompany` and `FriendlyAppName`, only under the run folder's path (`diff --run-folder`,
  which the job passes; by default `RUNNER_TEMP\portable-run\LitePack`), and `LangID`.
- Explorer's UserAssist session counter and its Windows Terminal entry, which change on the runner on their own, and
  its usage record of the GUI keyed by the GUI's AppUserModelID, `org.litepack.gui` (R415; added or changed only).
- The WebView2 runtime's per-user records: the subtrees `HKCU\Software\Microsoft\EdgeWebView` and
  `HKCU\Software\Microsoft\EdgeUpdate\ClientState\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` (the runtime's GUID), and
  nothing wider.

CI's `portable` job builds the binaries and both zips and takes a snapshot. It unzips both zips into fresh folders
under the runner's temp folder and makes a small `.lpk` and a `.zip` with the portable `lpk.exe`. It opens each in the
portable GUI (the smoke report, with `LOCALAPPDATA` and `APPDATA` left as they are), then requires the profile and
nothing else. It runs `lpk-worker.exe --remove-profile` and requires nothing left. It lists and extracts the `.zip`
with the CLI zip's `lpk.exe`, requires the profile again, removes it, and requires nothing left. Finally, with `data`
replaced by a file, it expects a non-zero exit, the error in the report and nothing new. The diffs in the job's log are
the evidence. The two zips are uploaded as the artifact
`zips-windows-x64`, kept three days.

E7-5 adds the desktop (`%USERPROFILE%\Desktop`, recorded as `%DESKTOP%`, for shortcuts; the Start menu is under
`%APPDATA%`) and `--allow-settings`: `%APPDATA%\LitePack\settings.json` and its folder, added and holding nothing
else, which an uninstall without the "delete the application data" box keeps (`docs/notes/e7-design.md` section 3).
Nothing else is allowed by it.

### The NSIS installer (E7-5)

The per-user installer is built through Tauri, on CI only: `crates/lpk-gui/tauri.nsis.conf.json` is a `--config`
overlay (a JSON merge patch over `tauri.conf.json`; tauri-cli 2.12.4 also hands it to the build in `TAURI_CONFIG`), so
the default `cargo tauri build` stays unbundled and never downloads NSIS:
`cargo tauri build --ci --config tauri.nsis.conf.json -- --locked` in `crates/lpk-gui`, after the release binaries of
`lpk-cli`, `lpk-check`, `lpk-worker-libarchive`, `lpk-shell` and the `workers/` workspace. It is unsigned until E7-1
to E7-3 (D-160). Part 2 (E6-3, E7-3) adds the sparse package; part 1 registers the shell through route C.

**Per user, no UAC.** `installMode` `currentUser`: `%LOCALAPPDATA%\LitePack`. The GUI's local state is in
`%LOCALAPPDATA%\org.litepack.gui`, the settings in `%APPDATA%\LitePack`.

**Layout.** `lpk-gui.exe` and `uninstall.exe` at the root; `bin\` with `lpk.exe`, `lpk-check.exe`, `lpk-worker.exe`
and `lpk-worker-libarchive.exe` (the GUI starts its workers from `bin\` when `bin\lpk-worker.exe` exists, R307; only
`bin\` goes on `Path`); `shell\<version>\lpk_shell.dll` (a DLL Explorer has loaded cannot be replaced, so each version
has its own folder, R308; the overlay's folder name is tested against `tauri.conf.json`'s version);
`THIRD-PARTY-NOTICES`, `LICENSE-APACHE`, `LICENSE-MIT`.

**Hooks** (`crates/lpk-gui/installer.nsh`):
- The refusals: below build 19045, a message naming Windows 10 22H2; the x64 installer on an ARM64 PC, a message
  naming the ARM64 build; and (R336) an install folder whose path holds `%` or `!`, which the next-logon cleanup's
  cmd line would expand. Each exits with error level 1 before any file is written and before an old version is
  touched: in the GUI-init function (`MUI_CUSTOMFUNCTION_GUIINIT`, before the first page, so before the reinstall
  page can run the old uninstaller) and in a hidden section the hooks file defines ahead of the template's, which
  runs in silent and interactive installs alike after the folder is chosen, before the WebView2 section (which could
  download Microsoft's bootstrapper) and before `SetOutPath` creates the install folder. PREINSTALL repeats them and
  then removes the install folder only when it is empty. The template sets no `ManifestSupportedOS`, so NSIS's
  default (every version up to Windows 10/11) is in the manifest and `${AtLeastBuild}` sees the real build. CI has no
  Windows 10 runner: the version refusal is checked by hand on a Windows 10 VM in E7-10; the ARM64 refusal runs on
  `windows-11-arm`. (`--register-shell` also refuses `%` and `;`, later.)
- PREINSTALL then runs the "close LitePack" check (as the uninstaller does, below), and sets `bin\`'s executables
  aside (R334, R336): Windows refuses to overwrite a running executable (an `lpk.exe` compressing during an upgrade;
  NSIS's `File` would then skip it in a silent install, leaving a half-updated `bin\`) but lets it be renamed. Each
  existing `bin\<name>.exe` is renamed to `<name>.exe.old-<n>` (the first free `n`) before any file is written. If a
  rename fails, the others are renamed back (each checked; a failed one is named in the message) and the installer
  exits with error level 2. The set-aside copies are deleted only in POSTINSTALL, once all four new executables
  exist; if one is missing (its `File` failed), its copy is renamed back and the installer exits with error level 2
  naming it: the GUI and the Uninstall key are then the new version while that file is the old one (mixed versions;
  reinstall to repair), and that exit level 2 is kept even if `--register-shell` then fails (it would set 3). An
  executable the uninstaller cannot rename aside is named in its log. A held copy stays until the next install or the uninstall deletes it (`bin\lpk*.exe.old-*`, a pattern
  no user file of a `/D=` folder's `bin\` is expected to match).
- PREINSTALL also cancels every `LitePack *` `RunOnce` value still pending from an earlier uninstall or upgrade, so
  none can touch a reinstall made before the next logon.
- POSTINSTALL: the set-aside copies (above), then `lpk-gui.exe --register-shell` (route C, the `.lpk` association,
  `GuiPath`, `bin\` on `Path`; docs/API.md), a `WM_SETTINGCHANGE` broadcast for `Environment` (NSIS's `SendMessage`
  with a 5-second timeout), and the removal of other versions' `shell\` folders.
- PREUNINSTALL, skipped under `/UPDATE`: the "close LitePack" check first (a cancelled prompt leaves LitePack installed
  and registered), then `--unregister-shell`, the broadcast, `bin\lpk-worker.exe --remove-profile`, and (R336) each
  `bin\` executable that cannot be deleted because it still runs is renamed aside as at an upgrade.
- POSTUNINSTALL, skipped under `/UPDATE`: `%LOCALAPPDATA%\org.litepack.gui` always; `%APPDATA%\LitePack` only with the
  box; Tauri's bookkeeping (`HKCU\Software\litepack\LitePack`, its `Installer Language`) always. The registry compares
  names without case, so that key is `Software\LitePack\LitePack`, under LitePack's own `Software\LitePack`: it is
  deleted, then `Software\LitePack` only when empty.
- The next-logon cleanup (R329, R335, R336). What a running process still holds is removed at the next logon by a
  per-user `RunOnce` value. Windows runs a Run/RunOnce command of at most 260 characters and documents neither the
  order of the values nor that one finishes before the next starts, so each cleanup is one value whose single cmd
  line (`cmd /d /v:off /c`) changes to the install folder once and runs its steps in sequence with relative paths;
  the design does not depend on the order of values. `LitePack uninstall` (after an uninstall: this version's shell
  DLL Explorer holds, set-aside executables still running): `cd /d "<install>" && (del /f /q
  shell\<version>\lpk_shell.dll & del /f /q "bin\lpk.exe.old-1" & ... & rmdir shell\<version> & rmdir shell & rmdir
  bin & cd .. & rmdir "<folder name>")`, one `del` per file that is there, by its exact name (R343: given several
  names, `del` stopped at a missing one and deleted none, CI run 42944220039); only when the names would pass 260
  characters is the set-aside group one `del /f /q bin\lpk*.exe.old-*`. `LitePack shell <version>` (after an upgrade: an old version's DLL Explorer holds): the DLL, then
  `rmdir shell\<version>`. Never recursively, so nothing else in a `/D=` folder can go; nothing runs if the folder is
  gone. The whole stored string is measured (R338, R343). Its fixed part counts `cmd.exe`'s path, the install
  folder's last name `LitePack`, the version (written twice) and, in the exact-name form, each set-aside file's
  name, so a longer version or more executables still running leave less room for the install path; the wildcard
  form's fixed part does not grow with the number of files. Over 260,
  the value is retried with the install folder's short (8.3) path (`GetFullPathName /SHORT`); an install path long
  enough to push even that past 260, or a volume without short names, gets no value at all, and what is left stays until the next install, whose cleanup deletes `bin\lpk*.exe.old-*` and other
  versions' `shell\` folders (after an uninstall with no later install, it stays). CI holds the DLL open during an
  uninstall and runs an uninstall while `bin\lpk.exe` compresses; it lists the values with `scripts/e7-runonce.py`,
  requires each to be at most 260 characters, runs them as the next logon would (in a seeded random order), requires
  the install folder gone, and checks that a reinstall cancels them.

**Switches.** Tauri's: `/S` silent (installer and uninstaller), `/P` passive (a progress bar), `/NS` no shortcuts,
`/D=<dir>` (last and unquoted), `/R` relaunch after a silent or passive install; `/UPDATE` and `/ARGS` are the
updater's (under `/UPDATE` the old uninstaller does not run, the new files overwrite the old). LitePack's own:
`/DELETEAPPDATA` on the uninstaller sets what the confirm page's "delete the application data" box sets
(`$DeleteAppDataCheckboxState`, R309), so a silent uninstall can remove the settings.

**The CI job `installer`** (`windows-2025`) builds the installer at the workspace's version N and at N+1 (an overlay
with `version` 0.0.2 and `shell/0.0.2`), snapshots, installs N with `/S` and checks the layout, the notices, the
Uninstall key, `Path` and route C (`scripts/e7-installer-check.py`, read-only), opens a `.lpk` and a `.zip` in the
installed GUI (the profile required), runs `bin\lpk.exe` on the `.zip`, installs N+1 with `/S` while `bin\lpk.exe`
compresses about 256 MiB of generated text with `--balanced --threads 1` (the step fails if it has exited before the
upgrade begins; it then requires exit code 0, every installed binary N+1's by hash, the running one set aside as
`lpk.exe.old-1` while it still runs when the upgrade ends, and the running `lpk.exe`'s own exit code 0 and an
archive that `lpk t` accepts; the `.sha256` files are read by `scripts/e7-sha256.py`, which accepts Git Bash's `*`
marker and fails loudly on a missing name), checks N+1's registration and a single `Path` entry, uninstalls with
`/S`, and diffs
against the first snapshot with `--allow-settings` and the profile not allowed. A second install and uninstall with
`/DELETEAPPDATA` requires `%APPDATA%\LitePack` gone and nothing left but Windows' entries and the copy below.
`--run-folder` names the install folder, so the entries keyed by `lpk-gui.exe`'s path (MuiCache, and Explorer's
UserAssist record, ROT13 as Explorer stores it) match only there.

The uninstaller also removes the jump list Windows keeps for LitePack's AppUserModelID (`org.litepack.gui`):
`%APPDATA%\Microsoft\Windows\Recent\AutomaticDestinations\a233dcd0c3d36a7d.automaticDestinations-ms` (the name is the
CRC-64 of the upper-cased ID; a test checks it against `tauri.conf.json`), its `CustomDestinations` twin, and the
`org.litepack.gui` value of `HKCU\...\CurrentVersion\Search\JumplistData`.

**The plugin's crates (R272, R325).** CI's `notices pins` job checks that the crates compiled into Tauri's NSIS
plugin `nsis_tauri_utils.dll` are in `THIRD-PARTY-NOTICES` under their licences. The plugin's release tag publishes no
`Cargo.lock`, so the job takes the tag's source archive (SHA-256 pinned in `notices/nsis/pin.toml`) and resolves its
workspace with `cargo metadata --filter-platform i686-pc-windows-msvc` (nothing is built or run), following the
normal dependencies of `nsis_tauri_utils` and never a proc-macro crate. This resolves **today's** versions from
crates.io, not necessarily the ones the DLL was built with: crate names and licences rarely change, versions may.

**Known limitation (R312).** A silent uninstall leaves `%LOCALAPPDATA%\Temp\~nsu<n>.tmp\Un.exe`: NSIS runs the
uninstaller from that copy so that it can remove the install folder, and only a reboot can delete the copy, which a
per-user uninstaller cannot schedule (it would need `MoveFileEx` with `MOVEFILE_DELAY_UNTIL_REBOOT`, an administrator's
right). The residue check allows exactly that (`--allow-uninstaller-copy`: a `~nsu*.tmp` folder holding one `Un.exe`
or `Un_<letter>.exe` and nothing else); Windows' own temporary-folder cleanup removes it later.

## The release workflow (E7-2, part 1)

`.github/workflows/release.yml` builds what a release would ship, without the signing identity (E7-1, E7-3) and
without publishing anything. Its permissions are `contents: read`, and it uses no deployment target, no stored
credential, no OIDC token and no cache. Every action is pinned by its 40-hex commit SHA, with the tag in a comment.

**Triggers.** A pull request or a push to `main` that touches the workflow, `scripts/repro-build.sh`,
`scripts/make-zips.py`, `scripts/release-tools.env`, `scripts/cargo-auditable.cmd`, `scripts/e7-*`, `crates/lpk-gui/installer*.nsh`,
`crates/lpk-gui/tauri*.conf.json` or `rust-toolchain.toml`; and `workflow_dispatch`.

**Jobs.**
- `preflight` (ubuntu-24.04): `scripts/e7-preflight.py version` (Cargo.toml, `workers/Cargo.toml`,
  `tauri.conf.json` and the overlay's `shell/<v>/` agree; it prints `releasable: no (unsigned; the updater key is a
  placeholder)`), then `e7-preflight.py workflow` on this workflow (SHA pins, permissions, no deployment target, no
  credential, no OIDC). Outputs the version and the commit time.
- `tools` (windows-2025): `cargo install --locked --root` of tauri-cli, cargo-auditable and cargo-cyclonedx at the
  versions in `scripts/release-tools.env`, uploaded with `tools.sha256`; the list's own hash is the job's output.
- `build-x64`, `build-arm64` (windows-2025): `scripts/e7-release-build.sh <arch> <out> <version>` runs `repro-build.sh
  --auditable --gui` for the target (x64 also runs `check-worker-symbols.sh`) and writes `unsigned.sha256` for the six
  PEs. Each job checks the tools against their list and the list against `tools`' output first. Then (part 1d) it runs
  `cargo cyclonedx --describe binaries --format json --spec-version 1.5 --target <triple>` three times, with
  `SOURCE_DATE_EPOCH` the commit time (so no random serial number and a fixed timestamp): in the root workspace with its
  default features, for `lpk-gui` with the features tauri-cli builds it with (`--no-default-features --features
  "updater tauri/custom-protocol"`; the script stops if the GUI's default features change), and in `workers/` with its
  default features (never `faults`). cargo-cyclonedx has no `--locked`, so the script then requires `Cargo.lock` and
  `workers/Cargo.lock` unchanged; an EXIT trap removes any SBOM its runs left in the source tree if it stops early.
  `scripts/e7-sboms.py collect --version <v> --root <checkout>` keeps one SBOM per shipped binary as
  `sboms/<binary>.cdx.json` (`lpk`, `lpk-check`, `lpk-worker`, `lpk-worker-libarchive`, `lpk_shell`, `lpk-gui`), the
  checkout rewritten to `/lpk` (see "The SBOM asset"), leaves the unshipped binaries' out by name, and fails on a
  missing SBOM, an extra one (of any other binary, or a shipped one twice), or one that is not valid: CycloneDX JSON
  of spec 1.5 whose `metadata.component` names its binary at version `<v>`, with a dependencies entry for it, a
  non-empty component list (`tauri-plugin-updater` among the GUI's), the job's target-triple property, and no
  absolute path left. `sboms.sha256` lists the six; its hash is the job's second output (`unsigned.sha256` stays the
  list of the six PEs that the later jobs read line by line).
- `package` (windows-2025): checks every download against its list and every list against its job's output. For each
  architecture it copies the built GUI to `target\<triple>\release\`, writes the overlay with
  `scripts/e7-nsis-overlay.py`, and runs `cargo tauri bundle --ci -v --bundles nsis --target <triple>
  --no-binary-patching --no-sign --config <overlay>`. It fails without makensis's "Processing script file" or with a
  warning 6000. Then 7-Zip lists and unpacks each installer, and every shipped PE inside must equal the build job's
  (`lpk-gui.exe` exactly once): this is the `--no-binary-patching` check. `e7-artefacts.py nsis-parts` then lists
  every PE of the NSIS installation the bundler used (`%LOCALAPPDATA%\tauri\NSIS`, found by content, paths relative
  to it) in `nsis-parts.sha256`. It uploads `installers`: the two setups and `nsis-parts.sha256` with
  `installers.sha256` over all three.
- `refuse-arm64-on-x64` (windows-2025): the ARM64 installer run with `/S` exits non-zero within 300 s and writes
  nothing under `%LOCALAPPDATA%\LitePack`.
- `install-arm64` (windows-11-arm): the ARM64 installer run with `/S` installs. Each installed PE is machine 0xAA64
  (the COFF Machine field read with `od`, as `arm64-smoke` does: the job has no Python) and byte-equal to the build's. `bin\lpk.exe --version` runs, and `bin\lpk.exe`
  round-trips a small folder. A silent uninstall (waited on with `e7-wait-uninstaller.sh`) leaves no install folder.
- `assemble` (windows-2025, part 1c): checks `unsigned-x64`, `unsigned-arm64` (their `unsigned.sha256` and
  `sboms.sha256`) and `installers` against their lists and the lists against the build and `package` jobs' outputs.
  It runs the self-tests of `make-zips.py`, `scripts/e7-sboms.py`, `scripts/e7-assets.py` and
  `scripts/e7-artefacts.py`, then `make-zips.py` per architecture (`--bin` the build job's artifact, the version and
  the commit time from `preflight`) and copies the two installers beside the zips. `e7-sboms.py pack` writes the SBOM
  zip from both build jobs' `sboms/` (part 1d) and `e7-sboms.py check` reads it back. `e7-assets.py sums` writes
  `SHA256SUMS` over exactly the seven expected assets and `check` reads it back. Both `e7-artefacts.py` commands take
  `--version` and refuse a folder holding anything but those seven and `SHA256SUMS`, and then look inside the six
  artefacts only (`e7-assets.py`'s `artefacts`): the SBOM zip holds no PE and no notices.
  `e7-artefacts.py notices` is E7-8 part 2's finder: every artefact holds `THIRD-PARTY-NOTICES`, `LICENSE-APACHE`
  and `LICENSE-MIT` exactly once each, at its top folder (`LitePack/` in a zip, the root in an installer), byte-equal
  to the repository's. Names are compared without regard to case or separator, so a second copy anywhere fails (the
  zips read with `zipfile`, the installers through the runner's 7-Zip). And `e7-artefacts.py pes`: every PE inside
  each artefact is classified. A `shipped` PE is one of the six names, at the artefact's machine (0x8664 or 0xAA64),
  carries `.dep-v0` and is byte-equal to the build's, each name the artefact should hold exactly once. An
  `nsis-plugin` is an x86 (0x14C) PE directly under `$PLUGINSDIR` in an installer, each name at most once, byte-equal
  to a file of that name in `nsis-parts.sha256`. The `nsis-uninstaller` is the `uninstall.exe` NSIS writes at install
  time (x86, at the installer's root, exactly one), which 7-Zip rebuilds from this installer's own stub, its bytes
  `[0, S)` up to its first header (S the first 512-byte boundary with NSIS's `EF BE AD DE` `NullsoftInst`, at least
  0x200, the stub an MZ PE). It must carry its own first header at the same S with NSIS's `FH_FLAGS_UNINSTALL` bit set
  (clear in the installer's), have the installer's section table, and equal the installer's `[0, S)` everywhere but
  inside `.rsrc` (the uninstaller's icon is patched in there; R391) and the PE `CheckSum` field. Anything else fails.
  It prints each PE with its class, machine and SHA-256, both flags words, one line per part of the stub where the
  uninstaller differs (its count of ranges and bytes, its first and last range) and every range outside `.rsrc` and
  the `CheckSum` in full (R393), a count per class, and 7-Zip's full listing of each installer. The job uploads
  `release-assets` (the seven assets and `SHA256SUMS`, kept 14 days) and outputs the SHA-256 of `SHA256SUMS`.
- `smoke-x64` (windows-2025) and `smoke-arm64` (windows-11-arm): `SHA256SUMS` checked against `assemble`'s output,
  then `sha256sum -c`. The CLI and portable zips of the runner's architecture are unzipped with Windows' own
  `tar.exe`. From the CLI zip: each PE's machine is the runner's (`e7-pe-sections.py --machine` on x64, `od` on ARM64,
  which has no Python), `lpk.exe --version` names the version, a small folder round-trips through `a` and `x` (each
  file compared with `cmp`), `lpk-check.exe verify` passes the archive, and `lpk export` writes a `.zip` that `lpk x`
  extracts through the sandboxed worker, compared again. From the portable zip, the GUI opens the `.lpk` and the
  `.zip` under `LPK_GUI_SMOKE_REPORT`, each report with no problems and rows rendered (as `ci.yml`'s `portable` job),
  then `lpk-worker.exe --remove-profile` removes the worker's profile.
- `verify-x64` (windows-2025) and `verify-arm64` (windows-11-arm, part 1e): the release's own installer and portable
  zip of the runner's architecture, as a user gets them (`docs/notes/e7-design.md` section 1's `verify`, sections 3
  and 5). Each needs `preflight` and `assemble`, downloads `release-assets`, and checks `SHA256SUMS` against
  `assemble`'s output, then `sha256sum -c`. Python is setup-python's 3.13.7; on windows-11-arm it is the x64 build
  (`architecture: x64`), because setup-python cannot install 3.13.7 for ARM64 there. It runs under Windows 11's x64
  emulation, where x64 programs are expected to see the native registry view and System32 (only x86 programs are
  WOW64-redirected); CI run 43738180914 ran the residue tool so. The job prints `platform.machine()`, `sys.version`
  and `PROCESSOR_ARCHITECTURE`. The steps mirror `ci.yml`'s `portable` and `installer` jobs, the portable part first,
  on the fresh runner, so that nothing the install sets off in Windows lands in its diffs (R400):
  - The portable snapshot: a snapshot (and `cmdkey /list`), the portable zip unzipped with `zipfile` into
    `RUNNER_TEMP\portable-run`, outside the profile; its `lpk.exe` makes a `.lpk` and a `.zip`, and its GUI opens
    both under `LPK_GUI_SMOKE_REPORT` (each report names the archive, has no problems and rendered rows). The GUI's
    WebView2 browser processes (those whose command line names the copy's `data\WebView2`) must be gone within 30 s
    (`ci.yml`'s `webview2_gone`, through `pwsh`; without `pwsh`, every `msedgewebview2.exe` from `tasklist`). Then a
    diff that must show the worker's profile (`--require-worker-profile`), `lpk-worker.exe --remove-profile` and a
    diff that allows nothing; `cmdkey /list` must name no LitePack credential after each.
  - The install: `e7-residue.py snapshot`; `LitePack_<v>_<arch>-setup.exe /S` (exit 0 within 300 s); the installed
    layout (the six PEs, `uninstall.exe`, the notices and both licences, each compared with the repository's with
    `cmp`); `e7-installer-check.py installed <install> <v>` (the Uninstall key, the user `Path`, route C, the `.lpk`
    association and `GuiPath`); every installed PE at the runner's machine (`e7-pe-sections.py --machine`, 0x8664 or
    0xAA64).
  - `lpk` found through the user `Path`: `HKCU\Environment`'s `Path` read (read-only, as `e7-installer-check.py`
    reads it), its entries expanded; the first that holds `lpk.exe` must be the install's `bin\`, and its
    `lpk --version` names the version. With it a small folder round-trips through `a` and `x`, and `lpk export`
    writes a `.zip`.
  - The installed GUI opens the `.lpk` and the `.zip` (checked as above), its WebView2 processes (command line
    naming `org.litepack.gui\WebView2`) must be gone within 30 s, so that the uninstall finds the data folder
    unlocked; then a snapshot and a diff that must show the worker's profile, made by the GUI's own worker run
    (`--require-worker-profile --allow-settings --run-folder <install>`). Only then do `lpk l` and `lpk x` read the
    `.zip` through the installed `bin\lpk-worker.exe` (as `ci.yml`).
  - `uninstall.exe /S`, waited on with `e7-wait-uninstaller.sh`; no install folder left; a snapshot and the diff
    against the install's snapshot with `ci.yml`'s uninstall flags (`--allow-settings --allow-uninstaller-copy
    --run-folder <install>`; the profile not allowed). The temp folder's `ns*.tmp` folders are listed with their
    files after the install and after the uninstall (no verdict): on Windows on ARM, NSIS's plugin folder of the x86
    installer or uninstaller (`ns<letter><one to four hex digits>.tmp`, `GetTempFileName`'s name, holding
    `System.dll`) can stay in the temp folder after an install or an uninstall, as NSIS cannot delete the DLL while
    x86 emulation still maps it; `e7-residue.py` allows that folder with `System.dll` alone (R401, R404).
  - The Start menu's tile records (`HKCU\...\CurrentVersion\Start\TileProperties`) are listed read-only with
    `reg query` after the portable GUI, right after the install and right before the uninstall (no verdict), to show
    whether LitePack's record comes with the shortcut or with the running window (R403); the uninstaller deletes
    `W~org.litepack.gui` (R401).
  - Every diff and wait records a verdict line and the job goes on, so one run prints all of them; the last step
    fails on any. A WebView2 query that fails (`pwsh` with `$ErrorActionPreference = "Stop"`, or `tasklist` itself)
    is a verdict too (R403).
  - **verify-arm64's residue verdicts are scoped to LitePack's own records (R408).** Four runs of `verify-arm64`
    showed four different sets of records the windows-11-arm image wrote on its own: a client Windows still running
    its first-logon tasks while the job runs (Store and Widgets packages, CloudStore, notifications, start-up
    notifications), so a per-record allow-list does not converge there. Its two portable diffs (after the GUI and
    after `--remove-profile`) and its uninstall diff run `e7-residue.py diff --verdict litepack`. There a line not
    allowed is still a verdict when it is LitePack's: `litepack`, `lpk`, LitePack's shell CLSID or its jump list's
    `a233dcd0c3d36a7d` in its path, value name or data, or in their ROT13 (Explorer's UserAssist names programs so);
    a file in, or any text naming (also in ROT13), the run folder; anything under `Run`, `RunOnce`,
    `HKCU\Environment`, `RegisteredApplications`, `Classes\.lpk` or `Uninstall`, whatever its name; the worker
    profile's SID; anything in the temp folder's NSIS folders of LitePack's installer and uninstaller (`ns?XXXX.tmp`,
    `~nsu*.tmp`; the job runs no other NSIS installer); an added AppContainer mapping
    (`...\AppContainer\Mappings\S-1-15-2-...`, a key or a value in it: the worker's, once emptied, has no `Moniker`
    left to name it); and any path a snapshot could not read (R410). Every other line is printed as `OTHER:` for
    reading and counted in the summary (`N not allowed: M LitePack's, K other`), but fails nothing. That includes a
    removal under a name not LitePack's, such as another program's `.zip` value deleted: it prints as `OTHER` here,
    because Windows removes records of its own on this runner during the job (CI run 43757926736), while
    `verify-x64`'s and `ci.yml`'s strict diffs fail on it, and the same code runs on both (R411). The mid-test diff
    after the installed GUI keeps its
    one verdict, a missing worker profile. `verify-x64`, both its diffs, and every `ci.yml` job stay strict (every
    line not allowed is a verdict); LitePack runs the same code on both architectures, and `verify-x64` passed strict
    on three runs running. The cost if this is wrong: a write LitePack made on ARM64 alone, into a Windows area under
    a name not its own, would be printed but would not fail the job. R401 to R407's entries stay, so the `OTHER`
    lines stay few.
  Their results gate nothing yet: no tag and no release exist. The allowances `e7-residue.py` makes were ruled on
  from each runner's own records (R365, R372, R380, R388; R401, R404 and R406 for the verify jobs' first runs),
  never guessed. The windows-11-arm image, a client Windows with Store apps and Firefox, writes more on its own than
  windows-2025 does; each run so far showed a few records of its own (R406: the Start and Search client's WebView2
  data and Firefox's background tasks; R407: the Widgets package's settings hive log). On windows-2025 the Start menu
  host's settings hive log changed once while the installer added its shortcut (R413, run 50623496774), and the
  image's Firefox ran its default-browser agent during a job, writing under its own `Mozilla` folders and key (R414,
  run 50648227964; R406 had allowed only its background-task profiles). Explorer's usage record of the GUI keyed by
  its AppUserModelID is allowed beside the one keyed by its path (R415, CI run 50648249637). The account broker's
  own settings hive changed once while the portable GUI started, 16 ms after a file of its token cache (R416, run
  51268760929, `v0.0.3`). Microsoft Defender once registered itself with Windows' notification platform during the
  portable job (R417, CI run 51498537172): its own key, and the platform's database log. It did so again in CI run
  51508541650, with two last-run times of Windows' notification telemetry (R418). Windows' device census,
  which records its scheduled run under `CurrentVersion\Census`, is allowed on both runners (R407). The signing checks and the upgrade from a previous public release are part 2's.

**The assets.** For version `<v>`: `LitePack_<v>_x64-setup.exe` and `LitePack_<v>_arm64-setup.exe` (the bundler's
names, from `tauri.conf.json`'s `productName`), `litepack-<v>-windows-x64-portable.zip`,
`litepack-<v>-windows-x64-cli.zip`, `litepack-<v>-windows-arm64-portable.zip` and
`litepack-<v>-windows-arm64-cli.zip` (`make-zips.py`'s), `litepack-<v>-sbom.zip` (part 1d, `e7-sboms.py`'s), and
`SHA256SUMS` (`sha256sum`'s text format, `<hex>  <name>`, LF line ends, sorted by name).
`python -I scripts/e7-assets.py expected --version <v>` prints the seven names; its self-test checks them against
`make-zips.py`, `e7-sboms.py` and `productName`. A user checks a download with `sha256sum -c SHA256SUMS
--ignore-missing`.

**The SBOM asset.** `litepack-<v>-sbom.zip` holds the folders `x64/` and `arm64/`, each with one CycloneDX 1.5 JSON
SBOM per shipped binary of that architecture: `lpk.cdx.json`, `lpk-check.cdx.json`, `lpk-worker.cdx.json`,
`lpk-worker-libarchive.cdx.json`, `lpk_shell.cdx.json` and `lpk-gui.cdx.json`, twelve in all. Each is cargo-cyclonedx's
output (`--describe binaries`, the architecture's `--target`, the build's features and lockfiles) with one change:
the checkout's path is rewritten to `/lpk`, the prefix `repro-build.sh` remaps the binaries' paths to (R394). The
rewrite covers every string, in every spelling cargo-cyclonedx writes it: the `path+file:///<checkout>/...`
`bom-ref`s and every `ref` and `dependsOn` naming them (so references stay consistent), and the percent-encoded,
backslashed `download_url` inside the package URL of `lpk-proto` and `lpk-sandbox-sys`, which the `workers/` run
reaches outside its own workspace (`file:///lpk\crates\lpk-proto`). `collect` sets the serial number, a UUID of the
SBOM's own content: `actions/attest` takes no CycloneDX SBOM without one (release run 51230682779), and a random one would
end the reproducible bytes. The JSON is re-serialised with an indent of two.
`collect` then fails if any string still holds the checkout, the cargo home, the user profile or any other Windows
absolute path, plain or percent-encoded. Each SBOM holds the binary as `metadata.component` (its version the
release's), every crate it depends on for that target as a component with its version, licence and package URL, and
the dependency graph (an entry for the binary's own `bom-ref` required, and a non-empty component list; the GUI's must
list `tauri-plugin-updater`, the marker of its updater feature). cargo-cyclonedx reads the workspace's metadata, where
cargo merges the features of every member, so an SBOM may list a crate that only another member's features turn on:
it lists at least what ships, never less. The zip is deterministic as the other zips are (sorted entries, the commit
time, fixed attributes). Until part 2, the SBOMs describe the unsigned build: part 2 attests them with the signed
artefacts (`docs/notes/e7-design.md` section 1).

**The ARM64 installer.** The hooks cannot see the template's `${ARCH}`, so the ARM64 overlay names
`crates/lpk-gui/installer-arm64.nsh` as its hooks file. That file defines `LPK_INSTALLER_ARCH` as `arm64` and includes
`installer.nsh`, whose own definition (`x64`) applies only when nothing is defined. The ARM64 installer refuses on
any PC that is not ARM64. The x64 installer refuses on ARM64, as before, and on 32-bit Windows.

**Unsigned, and deferred to part 2.** Every PE and both installers are unsigned. Part 2 adds signing (with
`signtool verify`), its deployment target, attestation, the draft release and the tag trigger, the updater's
`latest.json` signature, and the proof that the bundler downloads nothing (here it may fetch NSIS itself). The later
steps of part 1 add the rest: part 1d the SBOMs (E8-6's half; done, above), and part 1e the install checks on both architectures (`verify-x64` and
`verify-arm64`, above: a silent install of each architecture's installer, its layout and notices, the GUI and
`bin\lpk.exe` on a `.lpk` and a `.zip`, a silent uninstall and the residue diff, and the portable snapshot). Part 2 then signs the PEs and both installers, and `assemble` checks the
artefacts against the signed files instead (`docs/notes/e7-design.md` section 1). Signing also changes the bytes of
the NSIS parts inside each installer: when it can sign, tauri-bundler 2.10.4 signs its own copies of the
`Plugins/x86-unicode` plugins before makensis packs them, and the stub the uninstaller is rebuilt from is the signed
installer's. So `nsis-parts` must then hash the signed plugin copies of each architecture's bundle, not the NSIS
cache, and the uninstaller rule (its stub equal to the installer's apart from `.rsrc` and `CheckSum`) must be
confirmed again on a signed installer.

**A rehearsal.** Once the workflow is on `main`: `gh workflow run release.yml --ref main`, then
`gh run list --workflow release.yml` and `gh run view <id>`. The artifacts (`unsigned-x64`, `unsigned-arm64`,
`installers`) are kept for 7 days, `release-assets` for 14. They are unsigned test builds, not releases.

## Accounts (E7-1)

Status as of 2026-12-22, from PLAN's E7-1 and D-176. No Azure subscription, tenant, client or object ID, signing
account name or endpoint is in the repository: they live only as secrets of the two GitHub environments and in the
owner's Azure portal. (The profile name `litepack-test` is public already, in D-176, PLAN and STATUS.)

| Item | Status | Notes |
|---|---|---|
| Signing identity | Done (D-176) | The owner's existing Azure Artifact Signing identity validation: individual, Public Trust, Canada, valid to 2027-11-28 (renew before it lapses). Production signs with its Public Trust profile; the `litepack-test` Public Trust Test profile serves rehearsals. No OV certificate. A company formed later for a sold Pro edition needs a new validation. |
| Publisher name | Done | Approved: `Dmytro Andriushchenko`, as the certificate shows it (D-176 (4); the verifier's pinned subject in `scripts/signing-identity-rehearsal.json`). |
| Entra apps | Done | Two single-tenant app registrations, `litepack-release` and `litepack-rehearsal`; no secret, certificate or API permission. |
| GitHub environments | Done | `release`: the owner as required reviewer, deployment policy tags `v*` only. `rehearsal`: no reviewer, branches only, no tags. Six secrets each (client, tenant and subscription IDs, endpoint, account and profile names). |
| Rehearsal federated credential and signer role | Done | Written from the subject a run prints; the Certificate Profile Signer role on the test profile only. Rehearsals 50614098519 and 50619137555 signed and verified (D-182). |
| `release` federated credential and signer role | Done 2026-12-20 | One federated credential with the exact subject `repo:Charon89@46615932/litepack@1400796298:environment:release`; the Certificate Profile Signer role on the production profile only. |
| `v*` tag ruleset | Done 2026-12-20 | The ruleset restricts creating, moving (updating) and deleting `v*` tags to the repository administrator (D-182 condition 10). |
| Product name and package identity | Open | Fixed before E6-3 and E7-4 (the installer's and the package's identifiers). |
| Trademark search | Open | The owner's; pending with the product name. |
| Microsoft Store account | Open | Not created. Needs the publisher name and package identity first. |
| minisign key pair | Done 2026-12-22 | Made by the owner with `cargo tauri signer generate`; key id `8392CF2A97534AE5`. The public key is in `tauri.conf.json` and pinned in `ci.yml` (0.0.2 on); the secret key, protected by a password, and its backups stay with the owner and never enter git. LitePack's alone, shared with no other product. |
| Export-control note | Drafted | `docs/notes/export-control.md`; a note, not legal advice, with a list of points for the owner to confirm. |
| Signed test file and its `signtool verify` output | Open | A file signed with the production profile, the verify output committed (no certificate material). Production signing works since `v0.0.2-rc.1` (D-187); the output is in the release run's log, not committed yet. |

## Signing (E7-3)

E7-3 part 1 builds the two scripts that sign and check, and proves them in CI with a throwaway certificate. The real
signing identity (Azure Artifact Signing, `docs/notes/e7-design.md` section 2) is wired in by part 2; the interface
below is what part 2 calls.

**`scripts/release-sign.ps1`, the one signer** (PowerShell 7; the header of the script is the full reference).
A job step calls it with a list of files and Tauri's `signCommand` calls it with one path (`%1`), so every setting
but the files comes from a `LITEPACK_*` variable or a parameter; a parameter, even an empty one, wins. List and tool
paths must be absolute (a relative path would resolve against the caller's working directory); each is printed once
resolved.

| Parameter | Variable | Meaning |
|---|---|---|
| `-Backend azure\|test` | `LITEPACK_SIGN_BACKEND` | `azure`: Artifact Signing through the dlib; `test`: a store certificate |
| `-UnsignedList` | `LITEPACK_UNSIGNED_SHA256` | the build jobs' binaries |
| `-SignableList` | `LITEPACK_SIGNABLE_SHA256` | the NSIS plugin DLLs the bundler signs, nothing else |
| `-ToolsList` | `LITEPACK_TOOLS_SHA256` | every pinned tool; never signable; `azure` checks `-SignTool` and `-Dlib` on it |
| `-SignedList` | `LITEPACK_SIGNED_SHA256` | read, and appended to after each signature |
| `-Ledger` | `LITEPACK_SIGN_LEDGER` | `kind<TAB>pre<TAB>post<TAB>path` per signature (kind `listed`, `installer`, `uninstaller`); required while a window is open |
| `-BundleDir` | `LITEPACK_BUNDLE_WINDOW` | makensis's output folder; the window is open while it exists |
| `-BundleInstaller` | `LITEPACK_BUNDLE_INSTALLER` | the installer's exact full path |
| `-NsisStub`, `-Python` | `LITEPACK_NSIS_STUB`, `LITEPACK_PYTHON` | optional stub for the uninstaller check; python (default `python`) |
| `-SignTool`, `-Dlib`, `-Metadata` | `LITEPACK_SIGNTOOL`, `LITEPACK_SIGN_DLIB`, `LITEPACK_SIGN_METADATA` | `azure`: all three required, no fallback to the image's signtool; signtool and dlib must be on the tools list |
| `-Thumbprint` | `LITEPACK_SIGN_THUMBPRINT` | `test`: certificate in the current user's store (signtool defaults to the SDK's, highest version) |
| `-Timestamp`, `-DryRun` | `LITEPACK_TIMESTAMP_URL` | default `http://timestamp.acs.microsoft.com`; `-DryRun` prints the command and changes nothing |

Settings that are paths must be fully qualified (`C:\x`, not `\x` or `C:x`); `-Python` is looked up on PATH. A file is signed only if its SHA-256 is on the unsigned or the signable list, is left alone if on the signed list,
and is refused otherwise (name, hash, non-zero exit; nothing is signed when any file is refused). The file is read
once, hashed, copied to a fresh private folder, re-hashed, signed there (three tries with a pause: a timestamp server
outage must not fail a release) and moved back, so the bytes signed are the bytes hashed. The `azure` command is
`signtool sign /fd SHA256 /tr <tsa> /td SHA256 /dlib <dlib> /dmdf <metadata.json> <file>`; the metadata is never printed.

**The bundle window.** tauri-bundler 2.12.4 makes makensis write `<out>\nsis\<arch>\nsis-output.exe`, renames it to
`<out>\bundle\nsis\<name>.exe` and signs it there; the uninstaller is signed through `uninstaller_sign_cmd` with a
makensis temporary file. While a window is open the signer accepts exactly two more files, each once per window: the
installer only at the exact path in `LITEPACK_BUNDLE_INSTALLER`, and one uninstaller directly in the window folder that
`e7-verify-signatures.py uninstaller-check` accepts (an x86 PE with NSIS's first header carrying `FH_FLAGS_UNINSTALL`, checked on the private copy that is then signed;
with `-NsisStub`, whose SHA-256 must be on the tools list, `e7-artefacts.py`'s `uninstaller_check` against the stub). Refused in the window: a `..` segment, a
`\\?\` or `\\.\` device prefix (also with `/`; the same for every setting path), a `:` in the leaf name (a stream), a reparse point (file or folder), a hard-link count above 1, a
second installer or uninstaller. The window variables are set only in the bundle step's own `env:`, never through
`GITHUB_ENV`, and every window has its own fresh ledger file. The signer appends an `intent-<kind>` line (pre-hash, zero post-hash, path) to the ledger before signtool runs and counts intents for "at most once", so a failed signature still uses its slot; the result line follows the signature.

**`scripts/e7-verify-signatures.py`, the verifier.** `<dir> --signed <list> [--identity scripts/signing-identity.json]
[--subject DN] [--issuer DN] [--eku OID] [--allow-nested sha256]`: unpacks every installer (7-Zip) and zip with the code
of `e7-artefacts.py`, finds every PE by content, requires each to be on `signed.sha256`, runs `signtool verify /pa /v
/tw /all`, and fails on: a missing timestamp (no `The signature is timestamped:` line; signtool exits 2 with `SignTool
Warning: File is not timestamped`), more than one signature, no `Hash of file (sha256):` line, a Subject DN that is not
exactly the pinned one (compared by RDNs in order, commas inside quotes or escaped are kept), an Issuer or an EKU that
differs from the pin when pinned. Subject, Issuer and EKUs come from `Get-AuthenticodeSignature` (signtool prints only
a common name). `scripts/signing-identity.json` holds placeholders: the subject must be committed (the legal name as the
certificate shows it), the issuer and EKU OID are filled after the first rehearsal. All three pins are mandatory;
`--allow-unpinned` (the rehearsal's first run only) relaxes the issuer and EKU, never the subject. Exactly one signature
block and a `Hash of file (sha256):` line are always required. An artefact of kind installer that is not a PE fails; a tar that cannot be read is an error; the ledger's intents and results are paired by count (a failed attempt plus a re-run is reported). Every non-PE member must be a known data file (the
notices, `README.txt`, `portable`, `[NSIS].nsi`; the self-test builds the list from `make-zips.py`) or named with `--allow-file`; anything else fails (closed classification). Nested
archives are found by magic, by `zipfile.is_zipfile` and `tarfile.is_tarfile` (junk in front, SFX), bzip2, zstd, wim,
lzma, xz and ISO as well. Any member
that is an archive or installer (zip, msix/appx, 7z, cab, OLE/msi, rar, gzip, xz, an NSIS installer that is not an
uninstaller) fails unless its SHA-256 is given with `--allow-nested`; an allowed one gets `signtool verify` and is
unpacked and checked in turn (three levels). `reconcile --signed f --ledger label=f ... --inputs f ... --asset
arch=installer --uninstaller arch=sha256` (for `assemble`) requires both labels `x64` and `arm64` and a `--uninstaller` for each, and per architecture exactly one
installer and one uninstaller ledger line, every intent line paired with its result and the reverse, every `listed` pre-hash on an input list, every post-hash on `signed.sha256`
and every `signed.sha256` entry made by some ledger line, the installer's post-hash equal to the release asset's and the
uninstaller's equal to the one inside the installer. Not established: that 7-Zip returns the signed uninstaller byte for
byte (check on the first rehearsal; the `pes` check of `e7-artefacts.py` already assumes it can be listed), and that the
NSIS `Stubs` files carry a first header (so `--stub` is optional).

**The self-test** is the job `signing` of `release-checks.yml` (`scripts/release-sign-selftest.ps1`): a throwaway
`CN=LitePack Test` certificate trusted on that runner only, removed with its key at the end, tiny PEs built with `rustc`,
and the cases above: listed, unlisted, tools-only and already-signed files; every window refusal with its message; the
ledger and `reconcile`; the azure pins; a down timestamp server; the verifier on good, unsigned, untimestamped,
untrusted, wrong-subject, wrong-issuer, wrong-EKU and nested sets. No secret, no download, no `release` or `rehearsal`
environment. An NSIS uninstaller cannot be built there, so its acceptance is a dry run on a synthetic one.

### The signing mode (E7-3 part 2a)

**Which run signs.** `release.yml` signs on a `workflow_dispatch` run, in the `rehearsal` GitHub environment. The
`preflight` job resolves one output, `mode` (`unsigned` for a push or pull_request, `rehearsal` for a
`workflow_dispatch` run on a branch; a tag never resolves to `rehearsal`; part 2b-2 adds `release` for a `v*` tag, below), and the `sign` job
(from part 2b-2 `if: ... mode == 'rehearsal' || ... mode == 'release'` and the environment `release`, `rehearsal` or none, by the mode alone) and every later signing choice derive from it alone. An unsigned run skips `sign`; an empty
environment expression gives a job with no environment and no deployment (shown by the probe job of run 50588087009 on
2026-12-20). The `rehearsal`
environment's secrets (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `ARTIFACT_SIGNING_ENDPOINT`,
`ARTIFACT_SIGNING_ACCOUNT`, `ARTIFACT_SIGNING_PROFILE`) point at the Public Trust Test profile; only `sign` has
`id-token: write`, and `scripts/e7-preflight.py workflow` rejects an `environment:`, a `secrets.` reference or an
`id-token` anywhere else (and any environment but the rehearsal one, any secret outside those six). The `release`
environment and the `v*` tag trigger are part 2b-2's.

**The tools** are fetched by the credential-free `tools` job (`scripts/e7-fetch-tools.py`) at the versions and SHA-256
of `scripts/release-tools.env` (how each was computed is in that file): the NuGet packages
`Microsoft.ArtifactSigning.Client` (the dlib, `bin/x64`) and `Microsoft.Windows.SDK.BuildTools` (`signtool.exe`,
`bin/10.0.28000.0/x64`; the dlib needs a signtool newer than the 20348 SDK's), and NSIS 3.13 with `nsis_tauri_utils`
from the URLs `tauri-bundler` pins, laid out as the folder the bundler caches. Everything is listed in `tools.sha256`.
`sign` checks it against that list and its job output, copies the NSIS folder to `%LOCALAPPDATA%\tauri\NSIS`
(every file checked again), and the bundle step fails if the bundler's log says it downloaded NSIS; the cache is
checked again after the bundles. The dlib asks for .NET 10 or later (its `runtimeconfig.json`); the runners' installed
runtimes are printed by the `tools` and `sign` jobs.

**The signing job.** In signing mode `sign` (part 2b-1 split it from `package`, below) prints the OIDC token's `sub` claim and nothing else
(`scripts/e7-oidc-sub.py`: the claim is what an Entra federated credential is written from, since repositories
created after 2026-07-15 have a subject with owner and repository IDs), logs in with `azure/login` (OIDC, secrets
only), writes `metadata.json` under `RUNNER_TEMP` (never printed or uploaded), signs the six PEs of each architecture
through `scripts/release-sign.ps1 -Backend azure` against `unsigned.sha256`, and bundles with `signCommand` (written
into the overlay by `scripts/e7-nsis-overlay.py --sign-script`) pointing at the same script, the bundle window open
on the private `TEMP` folder of that one command (which must be empty after each bundle, and is then removed).
The Artifact Signing dlib echoes the metadata file's keys and values on every signature; `release-sign.ps1` drops that
block from signtool's output (`scripts/release-sign-output.ps1`), each bundle step fails if its log names one of the
three keys (and, from part 2b-1, replaces the metadata file's values and the endpoint's host in every other line), and a step before the uploads checks every non-PE file the job uploads for the key names and for the values (see the guard below). The Azure session
is cleared right after the bundle step (`az account clear`). `--no-binary-patching` stays. It uploads `signed-x64` and
`signed-arm64` (the signed PEs, `shipped.sha256` with their six hashes, and `signed.sha256` with everything the job
signed) and the installers.

**The checks in `assemble`.** The zips are made from the signed PEs; `scripts/e7-verify-signatures.py` runs over every
asset against the identity file of the mode (`scripts/signing-identity-rehearsal.json` in a rehearsal;
`REHEARSAL_CN` and `PRODUCTION_CN` in `scripts/release-identity.env` are only the owner-approved record, nothing reads
them). The test
chain's root is not trusted: `scripts/e7-test-root.py` reads it from a signed file's own certificate table, prints its
SHA-256, and `assemble` imports it into the runner's machine root store only if that SHA-256 equals
`REHEARSAL_TEST_ROOT_SHA256` in `release-identity.env`. While that value is empty the step prints the SHA-256 and
fails, and the controller commits it. `smoke-*` and `verify-*` run the signed assets and do not verify signatures yet
(they need no root); the `verify-*` jobs require every installed PE on `signed.sha256` (part 2b-1, below).

### The hardening before production (E7-3 part 2b-1)

**The job split.** `sign` (environment, `id-token: write`, the secrets) does the credentialed work only (see design
section 1, "What runs beside the credential"); `package` (read-only, no environment) does everything after the bundle and
checks every download against `sign`'s outputs: `shipped_*`, `signed_*`, `ledger_*`, `presign_*` (the lists of each
architecture) and `setups` (the two installers' list). In unsigned mode `package` bundles with `--no-sign` itself (one
job: nothing there is credentialed, so there is nothing to separate). `sign`'s bundle logs are not uploaded (the job log,
which GitHub masks, is enough); the unsigned run's logs and overlays still are. `package` forwards the signed lists'
hashes as its own outputs, so later jobs still `need` `package` only.

**What `sign` uses.** The image's Python by path (3.12 or later, the highest under `RUNNER_TOOL_CACHE`), the image's cargo
(`RUSTUP_TOOLCHAIN=stable`, `RUSTUP_AUTO_INSTALL=0`, `CARGO_NET_OFFLINE=true`), `cargo-tauri.exe` from `tools` by path; no
`setup-python`, no pip, no rustup download. The bundle step also fails if its log shows a crate or toolchain download.

**The identity pins.** `scripts/signing-identity*.json` pin the subject, the issuer and `ekus`, the closed set of the
leaf's EKUs: the verifier requires the leaf's EKUs to equal it (a missing, an extra or a wrong one fails). Artifact
Signing's profile EKU (`1.3.6.1.4.1.311.97.*`) is unique to the certificate profile, so it identifies the profile, not
just any code-signing certificate (Microsoft Learn, "Artifact Signing certificate management", 2026-11-24). The rehearsal
pins the three the Public Trust Test profile carries. Production expects `1.3.6.1.5.5.7.3.3`, `1.3.6.1.4.1.311.97.1.0`
and the profile's own OID, and is left empty: `assemble` prints the leaf's subject, issuer and every EKU before it
verifies, the first production signing shows what to pin, and until then verification fails closed with a message naming
them. `1.3.6.1.4.1.311.10.3.13` is not expected in production: Microsoft's documentation does not say Public Trust leaves
carry it. Signed lists are per architecture (`--signed x64=... --signed arm64=...`): a PE must be on its own
architecture's list. In any mode but `rehearsal` the verifier refuses a chain that contains the committed test root by its
SHA-256 (`REHEARSAL_TEST_ROOT_SHA256`), whatever the store holds; the test-root import runs in `rehearsal` mode only.
`--allow-file` takes `name=sha256`: `modern-wizard.bmp` passes only with the SHA-256 `tools.sha256` lists for NSIS's
`Contrib/Graphics/Wizard/win.bmp`, which the Modern UI copies to `$PLUGINSDIR\modern-wizard.bmp`.

**`pes` in signing mode.** `.dep-v0` and the machine are checked on each `signed-<arch>` PE; `e7-artefacts.py pes
--signed` runs the shipped class against `shipped.sha256` (the signed bytes), compares each NSIS plugin with the
installation's file by its hash without the signature (`strip_signature`: the certificate table cut off, the CheckSum and
the security directory entry zeroed, padded to 8), and compares the uninstaller with the signed installer's stub (CheckSum,
`.rsrc` and the security directory entry may differ). `package` also runs `presign-uninstaller`: the copy of the
uninstaller the signer kept before it signed is an NSIS uninstaller of the signed installer's stub, and the installer's
`uninstall.exe` equals it apart from the signature.

**The metadata guard.** `sign` fails if any non-PE file it uploads names a metadata key or holds a value of the three
secrets (the endpoint URL, the account and profile names, case-sensitive) or the endpoint's host (case-insensitive); the
values must be non-empty and are never printed (only file names and counts). The signer also redacts those values from
signtool's output, drops a `"Metadata":` block whose `{` is on the next line, and prints how many lines it withheld.

**The verify jobs** download `signed-<arch>`, check `signed.sha256` against `package`'s output, and require every PE the
installer wrote (found by content, `uninstall.exe` included) to be on it.

**What part 2b-2 adds** (below): the `v*` tag trigger and the `release` mode, the production pins, the `attest` and
`draft` jobs and the release procedure. The updater signature (minisign, `latest.json`) is the owner's step
for a final version (`scripts/updater-sign.py`).

### Releasing from a tag (E7-3 part 2b-2, E7-2 part 2, E8-6, E8-8)

**What a tag run does.** A push of a tag `v*` is the `release` mode. `preflight` resolves it from the ref first (a `v*`
tag with `push` is `release`; a `v*` tag with any other event, and any other tag, fail; a branch can never be `release`,
a tag can never be `rehearsal`; `scripts/e7-preflight.py --self-test` runs that very step under bash over a table of
events and refs). Its tag step then checks, in the first minute and before anything is built: the tag is `v<workspace
version>` with the version `MAJOR.MINOR.PATCH` or `MAJOR.MINOR.PATCH-rc.N` (no build metadata); the tag points at the
commit that run built; that commit is on `main`'s first-parent history; the production pins of
`scripts/signing-identity.json` are complete (`e7-preflight.py identity`); and a final version (no `-`) has a real updater
key, not the placeholder. Then the unsigned jobs run as in any run; `sign` waits for the owner's approval of the `release`
deployment, logs in with the OIDC token (no stored secret), signs the twelve PEs, checks the first one's certificate
against the pins (`e7-verify-signatures.py leaf`: subject, issuer pattern, the closed EKU set and the root, printed in full)
before it bundles anything, bundles the two installers, and uploads. `package`, `assemble`, the `verify-*`, `smoke-*`,
`install-arm64` and `refuse-arm64-on-x64` jobs run as in a rehearsal, with the production identity and with the committed
test root refused. `attest` and `draft` then run only if every one of them succeeded.

**The pins** (`scripts/signing-identity.json`; the rehearsal's are in `signing-identity-rehearsal.json`): the subject
(the certificate profile's, as the Azure portal lists it), the closed EKU set (`1.3.6.1.4.1.311.97.1.0` the Public Trust
marker, `1.3.6.1.5.5.7.3.3` code signing and the profile's own `1.3.6.1.4.1.311.97.*` OID; not the Test profile's
`1.3.6.1.4.1.311.10.3.13`), the root (Microsoft Identity Verification Root Certificate Authority 2020, SHA-256
`5367f20c...1270`), and an issuer pattern `CN=Microsoft ID Verified CS (EOC|AOC) CA \d\d, O=Microsoft Corporation, C=US`
instead of one intermediate's name (Microsoft rotates the numbered intermediates; with `signtool /pa` and the root pinned
this is not weaker). In `release` the verifier requires every PE's built chain to END in the pinned root (built from the
certificates the signature embeds) and prints `pinned root on N of N PEs`, failing at 0; in a rehearsal it requires the
committed test root on every PE. `RootSelfSigned` needs a chain of two or more certificates, so a lone self-signed leaf
is not a root.

**The jobs after the checks.** `attest` (Linux; `contents: read`, `id-token: write`, `attestations: write`; no
environment, no secret) makes one provenance attestation over the twelve signed PEs (`x64/lpk.exe`, ..., named by
architecture), the seven assets and `SHA256SUMS` (the list `assemble` writes, `attest-subjects.sha256`, whose hash is
`assemble`'s output and is checked again) and one SBOM attestation per signed PE (the build job's CycloneDX file of that
binary, checked against `sboms.sha256`). Its OIDC subject ends in the tag ref, not in `environment:release`, so the Azure
federated credential (an exact match on the environment subject) refuses it, and the six signing identifiers are
environment secrets it cannot read; `actions/attest` runs there and nowhere else (checked by `e7-preflight.py workflow`).
`draft` (Linux; `contents: write` only; no environment, secret or OIDC token) checks the downloaded assets against
`assemble`'s `SHA256SUMS` hash and `e7-assets.py check`, then runs `gh release create v<version> --draft --verify-tag
--latest=false [--prerelease]` with the seven assets and `SHA256SUMS`, and reads the release back with `gh release view
--json` through `e7-assets.py draft-check` (a draft, a pre-release exactly when the version has `-`, exactly the eight
names, each uploaded and not empty). The flags are those of `gh release create --help` (`--draft`, `--prerelease`,
`--verify-tag`, `--latest[=false]`). **Nothing publishes.** `e7-preflight.py workflow` refuses `gh release` outside `draft`,
any `gh release` but `create` and `view`, `--draft=false`, a release edit or upload and a call of the releases API with a
method. GitHub never marks a draft or a pre-release as the latest release; the owner publishes by hand.

**The procedure** (E8-8; one release):
1. **Bump in a pull request:** `python -I scripts/e7-bump-version.py release <version>` (the workspace and `workers/`
   versions, every own path requirement, `tauri.conf.json` and the NSIS overlay's `shell/<version>/`), then `cargo
   update --workspace --offline` in the root, in `workers/` and in `fuzz/`, and `python -I scripts/e7-preflight.py
   version`. A version is at least a PATCH step; `-rc.N` for a pre-release; the first Store version is 1.0.0. NSIS keeps
   the numeric part only in its version resource (`0.0.2-rc.1` and `0.0.2` both show `0.0.2.0`; `FileVersion`,
   `ProductVersion` and `DisplayVersion` keep the full string, and upgrades compare with semver), so once the sparse
   package of E6-3 ships (a version registers once), a release candidate uses up its PATCH.
2. **Merge with no skip marker:** the commit you will tag must not carry `[skip ci]` (or another skip marker) in its
   message: GitHub's documentation says a skip marker in the commit message of a push suppresses the workflows that
   `on: push` would start, and a tag push's head commit is the tagged commit (not tested here). Tag the merge commit, not
   a documentation commit after it.
3. **Checklist before tagging:** the pins in `signing-identity.json` are present (`python -I scripts/e7-preflight.py
   identity`); the `litepack-release` federated credential has the exact subject
   `repo:Charon89@46615932/litepack@1400796298:environment:release` (no wildcard, no second credential) and the signer role
   on the production profile only; the `release` environment's six secrets are set; for a final version the real updater
   key is committed (a final version fails `preflight` with the placeholder).
4. **The owner pushes the tag, or the controller does at the owner's word,** on the merge commit (`git tag v<version> <sha>`,
   `git push origin v<version>`; the ruleset admits only the admin).
5. **The run:** before approving the `release` deployment, confirm the run is for `refs/tags/v<version>`, at the expected
   merge commit, and that `preflight` printed `release checks passed` (a tag run uses the tagged commit's own `release.yml`:
   the ruleset and your approval are the real gates). Approve within a day of the tag push: the run's own artifacts
   (`tools`, the unsigned builds) are kept one day in a release run, and a later approval fails `sign`'s downloads before
   anything is signed. Then approve when `sign` waits. Read the `leaf` step's output (subject,
   issuer, EKUs, chain) and `assemble`'s `pinned root on N of N PEs` line. Then the draft: `draft`'s last step prints its
   check; open the draft in GitHub.
6. **Verify the attestations locally:** `gh attestation verify <file> --repo Charon89/litepack` for an installer and a zip
   from the draft, and for a PE taken out of one (E8-6).
7. **E8-4's round trip and E8-7's statement** (the memory-safety statement in the notes) are the owner's, before publishing.
8. **For a final version only,** the owner runs `python -I scripts/updater-sign.py sign <version> --key <path>` (the two
   installers' minisign signatures and `latest.json`, uploaded to the draft), then anyone runs `python -I
   scripts/updater-sign.py verify <version>`. Run `sign` in PowerShell or Windows Terminal: Git Bash's own window can show
   the password.
9. **Publish** the draft by hand, with its notes written (the workflow's text says it is a draft) and, for a final version,
   as the latest release (`gh release edit v<version> --draft=false --latest`): installed copies read `latest.json` from
   the latest release, and without that mark they never see it. Then run `updater-sign.py verify <version>` again, which
   also checks that mark. This workflow never publishes.
10. **After a final version is public** (E7-9, D-192): `python -I scripts/after-release.py <version>` reads the public
   release and writes its record (`packaging/release.json`), winget's three manifests (`packaging/winget/`) and the
   download page's links (`book/src/download.md`); then `winget validate --manifest packaging/winget`, and commit the
   five files. Until then the download page offers the previous version, whose links keep working. **Sending the
   manifests to winget is the owner's step:** a pull request to `microsoft/winget-pkgs` that adds the three files,
   unchanged, as `manifests/d/DmytroAndriushchenko/LitePack/<version>/` (0.0.3's: microsoft/winget-pkgs#515955, D-193).
   Try `winget install --manifest` on a clean machine first; their template names the schema version it wants. Never
   send one for a pre-release or a draft.

**A failed tag run.** A version is spent once `sign` has uploaded anything. A run that stopped before that (a `preflight`
failure, a rejected or late approval, `sign` failing before its first upload, as the `leaf` check does) has spent nothing:
the admin may delete the tag and push it again, at the same commit or, while no signed file and no attestation of that
version exists, at the commit that fixes the failure. A failed tag run that is past that point is never
re-pushed: delete nothing and move no tag; the next attempt uses the next `-rc.N` (or PATCH). The owner may delete the failed run's
artifacts (in a release run every artifact is kept one day only, `retention-days: 1`, because the draft release holds the
assets; the other modes keep their longer retention). A transient failure of a single job that has uploaded nothing
(a runner error) is `gh run rerun <id> --failed`, which keeps the tag and the approval. Never move a tag that has an
attestation. A tag run uses the tagged commit's own `release.yml`, so the real gates are the repository ruleset and the
owner's approval of the deployment, not the workflow text alone.

