<style>
.lp-actions a.lp-main, .lp-actions a.lp-main:visited { display: inline-block; margin: 0.6rem 0 1rem; padding: 0.7rem 1.4rem; border: 1px solid #1b66be; border-radius: 6px; background: #1b66be; color: #fff; font-weight: 600; text-decoration: none; }
.lp-actions a:hover { text-decoration: underline; }
</style>

# Download

LitePack is free and open source. It needs Windows 10 (22H2 or later) or Windows 11.

<div class="lp-actions"><a class="lp-main" href="https://github.com/Charon89/litepack/releases/latest">Get the latest release on GitHub</a></div>

The files are at the bottom of that page, under **Assets**.

## Which file

| | Most PCs (Intel or AMD) | Windows on ARM |
|---|---|---|
| **Installer**, for most people | `LitePack_…_x64-setup.exe` | `LitePack_…_arm64-setup.exe` |
| **Portable**, for a USB stick or a quick try | `litepack-…-windows-x64-portable.zip` | `litepack-…-windows-arm64-portable.zip` |
| **Command line only**, for scripts and servers | `litepack-…-windows-x64-cli.zip` | `litepack-…-windows-arm64-cli.zip` |

The dots stand for the version. If you are not sure which kind of PC you have, open Windows' **Settings**, then
**System** and **About**, and look at **System type**.

- **The installer** adds LitePack to the Explorer right-click menu and opens `.lpk` files. It installs for your Windows
  account only and needs no administrator rights.
- **The portable version** needs no installation: unzip it and run `LitePack\lpk-gui.exe`. Its settings stay beside it.
- **The command line version** is `lpk.exe` without the app. See [the `lpk` command](cli/lpk.md).

## The first start

Windows may show a warning (SmartScreen) when you start a new release, until enough people have run it. Every LitePack
program is signed: check that the publisher is **Dmytro Andriushchenko** before you go on.

LitePack is young. Keep your original files until you have tested an archive (**Test** in the app, or `lpk t`).

To share files with someone who does not have LitePack, export the archive to ZIP or 7z.

## Updates and removal

The installed app asks GitHub for a new version at most once a day, and installs one only when you click. You can turn
this off in [Settings](guide/settings.md). A portable copy only tells you that a new version exists. The
[privacy policy](privacy.md) says exactly what the check sends.

To remove LitePack, uninstall it in Windows' **Installed apps**. Your settings stay unless you tick the box that removes
them. To remove a portable copy, first open **About** from its Settings and choose **Remove the sandbox profile**, then
delete its folder.

## Check your download

GitHub records that each release was built from [the public source code](https://github.com/Charon89/litepack). With
[GitHub's command line tool](https://cli.github.com/) you can check a file you downloaded:

```
gh attestation verify <file> --repo Charon89/litepack
```

Each release also has a `SHA256SUMS` file. PowerShell's `Get-FileHash <file>` prints the value to compare with it.

{{#include footer.md}}
