<p align="center">
  <img src="book/src/images/logo.png" width="96" height="96" alt="">
</p>

<h1 align="center">LitePack</h1>

<p align="center">
  <b>Smaller archives for the files you really have.</b><br>
  A free, open-source archiver for Windows that also shrinks photos, PDFs and Office files, and gives them back bit for bit.
</p>

<p align="center">
  <a href="https://github.com/Charon89/litepack/releases/latest"><img src="https://img.shields.io/github/v/release/Charon89/litepack?label=latest&color=257de0" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-257de0" alt="For Windows 10 and 11">
  <img src="https://img.shields.io/badge/x64%20%7C%20ARM64-257de0" alt="For x64 and ARM64">
  <a href="#licence"><img src="https://img.shields.io/badge/licence-Apache--2.0%20or%20MIT-257de0" alt="Licence: Apache 2.0 or MIT"></a>
</p>

<p align="center">
  <a href="https://github.com/Charon89/litepack/releases/latest"><b>Download</b></a> &nbsp;·&nbsp;
  <a href="https://charon89.github.io/litepack/">Documentation</a> &nbsp;·&nbsp;
  <a href="https://charon89.github.io/litepack/bench/results.html">Benchmarks</a> &nbsp;·&nbsp;
  <a href="https://charon89.github.io/litepack/spec/lpk-v1.html">Format specification</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="book/src/images/app-dark.webp">
    <img src="book/src/images/app-light.webp" width="860" alt="LitePack with an archive of holiday photos and PDFs open: 8.3 MB packed into 6.3 MB, with a preview of one photo">
  </picture>
</p>

## Why LitePack

Most archivers barely shrink photos, PDFs and Office files, because those are already compressed inside. LitePack opens up
that inner compression, packs the contents better, and rebuilds the original file exactly when you extract it.

- **Photos and documents get smaller.** JPEG, PDF, Office, PNG and APK files are repacked and come back bit for bit.
- **Repeated data is stored once,** even when it is spread over many files, such as several versions of a folder.
- **Damage can be repaired.** Add recovery records, and LitePack can rebuild an archive with damaged parts.
- **Privacy is built in.** A password encrypts the contents and, if you want, the file names too.
- **Archives keep their history.** Update an archive from a folder, and go back to an earlier version later.
- **It opens what others send you:** ZIP, 7z, RAR, tar, ISO and more. It also exports to ZIP and 7z.

You can use it as a Windows app, from the Explorer right-click menu, or with the command line tool `lpk`.

## How small, and how fast

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="book/src/images/size-dark.svg">
    <img src="book/src/images/size-light.svg" width="760" alt="Archive size as a percentage of the original. Photos and documents: LitePack Balanced 65.7%, LitePack Fast 71.1%, 7-Zip Ultra 76.8%, WinRAR Best solid 77.9%. Code, logs and backups: LitePack Balanced 29.9%, 7-Zip Ultra 31.1%, WinRAR Best solid 32.7%, LitePack Fast 38.2%.">
  </picture>
</p>

A smaller archive can take longer to make. For the photos and documents above:

| | Archive size | Packing | Unpacking |
|---|--:|--:|--:|
| **LitePack Fast** | 71.1% | 54.2 MB/s | 240.3 MB/s |
| **LitePack Balanced** | 65.7% | 3.1 MB/s | 47.0 MB/s |
| 7-Zip Ultra | 76.8% | 19.3 MB/s | 198.2 MB/s |
| WinRAR Best, solid | 77.9% | 40.4 MB/s | 208.1 MB/s |

**Fast** suits everyday use. Choose **Balanced** when size matters more than time. LitePack is not the smallest or the
fastest for every kind of file: for music, for example, 7-Zip and WinRAR make smaller archives.

<sub>Measured on 28 and 30 October 2026 with development builds, on an Intel Core Ultra 9 285K with Windows 11. The
mixes combine up to nine kinds of files, and some speeds rest on a single run. The
[benchmark page](https://charon89.github.io/litepack/bench/results.html) has every tool, setting and kind of file; the
numbers here come from [this report](bench/reports/phase1-2026-10-30-full.md).</sub>

## Get LitePack

Download it from the **[latest release](https://github.com/Charon89/litepack/releases/latest)**. Every form comes for x64
(most PCs) and for ARM64.

| | File | Good for |
|---|---|---|
| **Installer** | `LitePack_…_x64-setup.exe` | Most people. Adds the Explorer menu and opens `.lpk` files. It installs for your account only, without administrator rights. |
| **Portable** | `litepack-…-windows-x64-portable.zip` | Trying it out, or a USB stick. Unzip it and run `LitePack\lpk-gui.exe`; its settings stay beside it. |
| **Command line** | `litepack-…-windows-x64-cli.zip` | Scripts and servers: `lpk.exe`, without the app. |

It needs Windows 10 22H2 or later.

- **LitePack is young.** Keep your original files until you have tested an archive (**Test** in the app, or `lpk t`).
- **Windows may warn about a new release** (SmartScreen) until enough people have run it. Every program is signed; check
  that the publisher is Dmytro Andriushchenko.
- **To share with someone who doesn't have LitePack,** export the archive to ZIP or 7z.

<details>
<summary><b>What the installer and the portable version change on your PC</b></summary>

**The installer** puts LitePack in `%LOCALAPPDATA%\LitePack`, adds the Explorer menu and the `.lpk` file type, and puts
`lpk` on your `PATH`. The x64 installer stops on ARM64 Windows and points to the ARM64 build. Uninstalling removes what it
added. Your settings stay unless you tick the box, or pass `/DELETEAPPDATA` to a silent uninstall.

**The portable version** keeps its settings and state in `data\` beside itself and registers nothing with Windows. Opening
a ZIP, 7z, RAR or other archive creates one Windows sandbox profile. **Remove the sandbox profile** in the About box (from
**Settings**), or `lpk-worker.exe --remove-profile`, removes it.

**Updates:** the installed app asks GitHub for a new version at most once a day, and installs one only when you click. You
can turn this off in **Settings**. A portable copy only tells you that a new version exists. The
[privacy policy](https://charon89.github.io/litepack/privacy.html) says exactly what the check sends.

</details>

## From the command line

```powershell
lpk a photos.lpk "D:\Photos"                 # pack a folder (Fast)
lpk a photos.lpk "D:\Photos" --balanced      # smaller, slower
lpk a photos.lpk "D:\Photos" --recovery 5    # add 5% of repair data
lpk t photos.lpk                             # test it
lpk x photos.lpk "D:\Restored"               # unpack
lpk x download.rar "D:\Unpacked"             # other formats too
lpk repair damaged.lpk repaired.lpk          # rebuild damaged parts
lpk export photos.lpk photos.zip             # for people without LitePack
```

The [`lpk` reference](https://charon89.github.io/litepack/cli/lpk.html) lists every command and option.

## Built to be trusted

- **Every chunk is checked** when it is read, so a damaged archive is reported, not silently unpacked.
- **Other people's formats run in a sandbox.** ZIP, 7z, RAR and the rest are read by a separate process that can't reach your
  other files or the network. See the [security model](https://charon89.github.io/litepack/security.html).
- **No tracking.** The update check is the only request the app makes on its own.
- **An open format.** The [`.lpk` specification](https://charon89.github.io/litepack/spec/lpk-v1.html) is public, and an
  independent decoder, `lpk-check`, ships with LitePack.
- **Verifiable downloads.** GitHub records that each release was built from this repository:
  `gh attestation verify <file> --repo Charon89/litepack`.

## For developers

LitePack is written in Rust, with a Tauri app on top.

<details>
<summary><b>Build it from source</b></summary>

LitePack targets Windows 10 22H2 and later, on x64 and ARM64. The engine and the command line also build on Linux,
where CI tests them.

You need two things:
- **Rust:** run `rustup toolchain install` in the repository to get the version pinned in `rust-toolchain.toml`.
- **On Windows:** Visual Studio 2022 Build Tools, with the C++ workload.

`scripts/setup-windows.ps1` installs both. Then:

```
cargo build --release --workspace
cd workers
cargo build --release
cd ..
```

The first command builds `lpk.exe`, `lpk-check.exe` and the libarchive worker in `target/release/`. The second
builds the Rust worker; the `workers/` workspace's own configuration puts it in the same `target/release/`, beside
`lpk.exe`, which looks for its workers there. `.lpk` archives need no worker.

The GUI is built with the Tauri CLI. Install it with `cargo install tauri-cli --version 2.12.4 --locked`, then run
`cargo tauri build --ci -- --locked` in `crates/lpk-gui`.

**The zips.** After those builds, from the repository root (the version is the one in `Cargo.toml`):

```
python scripts/make-zips.py --bin target/release --arch x64 --version 0.0.3 --timestamp $(git log -1 --format=%ct) --out dist
```

This writes the portable zip and the command-line zip into `dist/`. The timestamp, here the commit's time, is the one
every entry carries: given the same timestamp and the same Python build, the zips are byte-identical.

**The installer.** After the builds above, in `crates/lpk-gui`:

```
cargo tauri build --ci --config tauri.nsis.conf.json -- --locked
```

This writes `LitePack_<version>_x64-setup.exe` to `target/release/bundle/nsis/`. The Tauri CLI downloads NSIS the
first time. A plain `cargo tauri build` makes no installer.

</details>

<details>
<summary><b>Find your way around the repository</b></summary>

| Path | What it holds |
|---|---|
| `crates/` | The Rust workspace: the format (`lpk-format`), the engine (`lpk-core`, `lpk-api`), the command line (`lpk-cli`), the GUI host (`lpk-gui`), the Explorer menu handler (`lpk-shell`), the libarchive worker, an independent decoder (`lpk-check`) and the benchmark harness (`lpk-bench`) |
| `workers/` | The sandboxed Rust worker and its format readers, in a workspace of their own |
| `apps/gui/` | The GUI's HTML, CSS and JavaScript |
| `book/` | The documentation site (mdBook) |
| `docs/` | The plan, the decisions, the status, the format specification, the CLI reference, the security model, the licensing policy and the release procedure (`RELEASING.md`) |
| `bench/` | The corpus lock file, the committed measurements (`bench/results/`) and the reports |
| `fuzz/` | The fuzz targets |
| `scripts/` | Machine setup, packaging (`make-zips.py`), and the checks CI runs |

</details>

<details>
<summary><b>How it is developed</b></summary>

- **The plan:** the work follows the ordered task list in [`docs/PLAN.md`](docs/PLAN.md).
- **The decisions:** each one is recorded in [`docs/DECISIONS.md`](docs/DECISIONS.md).
- **The status:** [`docs/STATUS.md`](docs/STATUS.md) says where the work stands.
- **The method:** its sources and the competitor analysis are in
  [`docs/LitePack-Method-v2.md`](docs/LitePack-Method-v2.md).
- **The tools:** LitePack is developed with Claude Code; the working notes are in
  [`docs/CLAUDE-CODE.md`](docs/CLAUDE-CODE.md).

</details>

Found a bug or have an idea? [Open an issue](https://github.com/Charon89/litepack/issues). Please report vulnerabilities
privately, as [`SECURITY.md`](SECURITY.md) describes, and never in a public issue.

## Licence

LitePack is free under either the Apache License 2.0 ([`LICENSE-APACHE`](LICENSE-APACHE)) or the MIT licence
([`LICENSE-MIT`](LICENSE-MIT)), at your option. The licences of the code it is built from are in
[`THIRD-PARTY-NOTICES`](THIRD-PARTY-NOTICES), and more about them is in the
[licence policy](https://charon89.github.io/litepack/licensing.html).

<sub>The photo in the screenshot is from Wikimedia Commons, dedicated to the public domain (CC0).</sub>
