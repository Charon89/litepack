# E7-3 part 2a (rehearsal diagnosis, removable): Tauri's signCommand, wrapping scripts/release-sign.ps1. It prints the
# folder and name of the file the bundler hands to the signer (`%1`) and its SHA-256 before and after, then runs the
# signer with the same arguments and returns its exit code. It prints no secret.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
foreach ($f in $args) {
    if (Test-Path -LiteralPath $f -PathType Leaf) {
        $full = (Resolve-Path -LiteralPath $f).ProviderPath
        $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $full).Hash.ToLowerInvariant()
        Write-Host "sign-trace: signer received folder '$(Split-Path -Parent $full)' name '$(Split-Path -Leaf $full)' sha256 $h"
    }
    else { Write-Host "sign-trace: signer received '$f' (not a file)" }
}
# Diagnosis only: makensis hands the uninstaller over as %TEMP%\nst<4 hex>.tmp, outside any bundle window the signer
# would open. For that one file the window is opened on its folder, so that the rehearsal shows a signed uninstaller
# (the part 1 rework replaces this with an exact-path rule).
foreach ($f in $args) {
    if ((Test-Path -LiteralPath $f -PathType Leaf) -and ((Split-Path -Leaf $f) -match '^nst[0-9A-Fa-f]{4}\.tmp$')) {
        $env:LITEPACK_BUNDLE_WINDOW = Split-Path -Parent (Resolve-Path -LiteralPath $f).ProviderPath
        Write-Host "sign-trace: window opened on '$($env:LITEPACK_BUNDLE_WINDOW)' for $(Split-Path -Leaf $f)"
    }
}
& (Join-Path $PSScriptRoot 'release-sign.ps1') @args
$rc = $LASTEXITCODE
foreach ($f in $args) {
    if (Test-Path -LiteralPath $f -PathType Leaf) {
        $full = (Resolve-Path -LiteralPath $f).ProviderPath
        $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $full).Hash.ToLowerInvariant()
        Write-Host "sign-trace: exit $rc, '$(Split-Path -Leaf $full)' now sha256 $h"
    }
}
exit $rc
