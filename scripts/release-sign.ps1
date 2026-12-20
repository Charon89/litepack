# E7-3: the one signer of the release workflow (docs/notes/e7-design.md section 1, "What runs beside the
# credential"). PowerShell 7. It is called by a job step with a list of files, and by Tauri's `signCommand` with one
# path (`%1`), so every setting but the files can come from an environment variable; a parameter, even an explicitly
# empty one, wins over its variable. Paths of lists and settings must be absolute (relative ones would resolve against
# the caller's working directory, which differs between a job step and Tauri's call); every resolved path is printed.
#
#   pwsh -File scripts/release-sign.ps1 -Backend test|azure -UnsignedList f -SignedList f [-SignableList f]
#        [-ToolsList f] [-Ledger f] [-BundleDir d -BundleInstaller exe -NsisStub exe] [-SignTool exe] [-Dlib dll]
#        [-Metadata json] [-Thumbprint sha1] [-Timestamp url] [-DryRun] <file> [<file> ...]
#
# What is signed. A file is signed only if its SHA-256 (of the bytes read once, see below) is on the unsigned list
# (the build jobs' binaries) or the signable list (the NSIS plugin DLLs the bundler signs, and nothing else: the tools
# list names signtool, the dlib, cargo-tauri and makensis, which must never be signed). A file whose SHA-256 is already
# on the signed list is left alone (exit 0). Anything else is refused with its name and hash and a non-zero exit. All
# files are checked before any is signed, so one refusal means nothing was signed.
#
# The bundle window. The two files makensis writes during the bundle cannot be listed beforehand. While a window is open
# (-BundleDir names an existing folder) exactly two more files are accepted, each at most once per window (the ledger
# of the window is the memory): (a) the installer, only at the exact full path in -BundleInstaller, a regular file
# (tauri-bundler 2.12.4 renames makensis's `nsis-output.exe` to `<out>\\bundle\\nsis\\<name>.exe` and signs it there);
# (b) the uninstaller, a file directly in -BundleDir (makensis's temporary file, `%1` of the bundler's
# uninstaller_sign_cmd) that is an x86 PE with NSIS's first header carrying FH_FLAGS_UNINSTALL and a valid stub PE
# (scripts/e7-verify-signatures.py uninstaller-check, built on e7-artefacts.py's code; with -NsisStub, the hash-checked
# stub is also compared by that script's `uninstaller_check`). Both are refused if: the path has a `..` segment or a
# `\\?\` prefix, the leaf name has a `:` (an alternate stream), the file or its folder is a reparse point, or the file
# has a hard-link count above 1. The window variables must be set only in the bundle step's own `env:`, never through
# GITHUB_ENV, so that no other step can open a window.
#
# Hash and sign the same bytes. The file is read once, hashed, copied into a fresh private folder, re-hashed there,
# signed there (up to three tries with a pause, a timestamp server outage must not fail a release), and moved back over
# the original; nothing is trusted that changes after the read.
#
# After each signature the new SHA-256 and name go to the signed list and a line `kind<TAB>pre<TAB>post<TAB>path`
# (kind: listed, installer, uninstaller) to the ledger, which scripts/e7-verify-signatures.py reconcile checks.
#
# Parameter        Environment variable          Meaning
#   -Backend       LITEPACK_SIGN_BACKEND         `azure` or `test`
#   -UnsignedList  LITEPACK_UNSIGNED_SHA256      sha256sum file of the build jobs' binaries
#   -SignableList  LITEPACK_SIGNABLE_SHA256      sha256sum file of the NSIS plugin DLLs (the only signable tools)
#   -ToolsList     LITEPACK_TOOLS_SHA256         sha256sum file of every pinned tool; azure checks -SignTool and -Dlib on it
#   -SignedList    LITEPACK_SIGNED_SHA256        sha256sum file this script reads and appends to
#   -Ledger        LITEPACK_SIGN_LEDGER          the ledger; required while a window is open
#   -BundleDir     LITEPACK_BUNDLE_WINDOW        makensis's output folder; unset or empty = window closed
#   -BundleInstaller LITEPACK_BUNDLE_INSTALLER   the installer's exact full path
#   -NsisStub      LITEPACK_NSIS_STUB            optional: the checked NSIS stub, passed to the uninstaller check
#   -Python        LITEPACK_PYTHON               python for that check (default `python`)
#   -SignTool      LITEPACK_SIGNTOOL             azure: required, checked on the tools list; test: default is the SDK's
#   -Dlib          LITEPACK_SIGN_DLIB            azure: required, checked on the tools list
#   -Metadata      LITEPACK_SIGN_METADATA        azure: the metadata.json (never printed)
#   -Thumbprint    LITEPACK_SIGN_THUMBPRINT      test: certificate in Cert:\CurrentUser\My
#   -Timestamp     LITEPACK_TIMESTAMP_URL        RFC 3161 server (default: Microsoft's, design section 1)
#   -DryRun                                      print the signtool command, run nothing, write nothing
#
# Nothing here prints a secret, a token or the metadata file's content; the metadata file is only named.
[CmdletBinding(PositionalBinding = $false)]
param(
    [ValidateSet('azure', 'test', '')][string]$Backend = '',
    [string]$UnsignedList = '',
    [string]$SignableList = '',
    [string]$ToolsList = '',
    [string]$SignedList = '',
    [string]$Ledger = '',
    [string]$BundleDir = '',
    [string]$BundleInstaller = '',
    [string]$NsisStub = '',
    [string]$Python = '',
    [string]$SignTool = '',
    [string]$Timestamp = '',
    [string]$Thumbprint = '',
    [string]$Dlib = '',
    [string]$Metadata = '',
    [switch]$DryRun,
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Files
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# A parameter that was passed, even as an empty string, wins over its variable.
function Pick([string]$pname, [string]$value, [string]$envName, [string]$default = '') {
    if ($script:PSBoundParameters.ContainsKey($pname)) { return $value }
    $e = [Environment]::GetEnvironmentVariable($envName)
    if ($e) { return $e }
    return $default
}

$Backend = Pick 'Backend' $Backend 'LITEPACK_SIGN_BACKEND'
$UnsignedList = Pick 'UnsignedList' $UnsignedList 'LITEPACK_UNSIGNED_SHA256'
$SignableList = Pick 'SignableList' $SignableList 'LITEPACK_SIGNABLE_SHA256'
$ToolsList = Pick 'ToolsList' $ToolsList 'LITEPACK_TOOLS_SHA256'
$SignedList = Pick 'SignedList' $SignedList 'LITEPACK_SIGNED_SHA256'
$Ledger = Pick 'Ledger' $Ledger 'LITEPACK_SIGN_LEDGER'
$BundleDir = Pick 'BundleDir' $BundleDir 'LITEPACK_BUNDLE_WINDOW'
$BundleInstaller = Pick 'BundleInstaller' $BundleInstaller 'LITEPACK_BUNDLE_INSTALLER'
$NsisStub = Pick 'NsisStub' $NsisStub 'LITEPACK_NSIS_STUB'
$Python = Pick 'Python' $Python 'LITEPACK_PYTHON' 'python'
$SignTool = Pick 'SignTool' $SignTool 'LITEPACK_SIGNTOOL'
$Timestamp = Pick 'Timestamp' $Timestamp 'LITEPACK_TIMESTAMP_URL' 'http://timestamp.acs.microsoft.com'
$Thumbprint = Pick 'Thumbprint' $Thumbprint 'LITEPACK_SIGN_THUMBPRINT'
$Dlib = Pick 'Dlib' $Dlib 'LITEPACK_SIGN_DLIB'
$Metadata = Pick 'Metadata' $Metadata 'LITEPACK_SIGN_METADATA'

function Fail([string]$message) {
    [Console]::Error.WriteLine("release-sign: $message")
    exit 1
}

function Sha256OfBytes([byte[]]$bytes) {
    return [BitConverter]::ToString([System.Security.Cryptography.SHA256]::HashData($bytes)).Replace('-', '').ToLowerInvariant()
}

function Sha256Of([string]$path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
}

# A setting that is a path must be absolute; it is printed once resolved.
function AbsPath([string]$what, [string]$path) {
    if (-not [System.IO.Path]::IsPathRooted($path) -or $path.StartsWith('\\?\') -or $path -match '(^|[\\/])\.\.([\\/]|$)') {
        Fail "$what must be an absolute path without '..' or a \\?\ prefix, got '$path'"
    }
    $full = [System.IO.Path]::GetFullPath($path)
    Write-Host "release-sign: $what = $full"
    return $full
}

# The hashes of a sha256sum file ("<hex> *<name>" or "<hex>  <name>"); a missing file is an empty list only when
# $optional (the signed list starts absent).
function ReadList([string]$path, [string]$what, [bool]$optional) {
    $set = [System.Collections.Generic.HashSet[string]]::new()
    if (-not $path) { Fail "no $what given" }
    $path = AbsPath $what $path
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        if ($optional) { return , $set }
        Fail "the $what '$path' does not exist"
    }
    foreach ($line in [System.IO.File]::ReadAllLines($path)) {
        if (-not $line.Trim()) { continue }
        if ($line -notmatch '^([0-9a-fA-F]{64}) [ *](.+)$') { Fail "the $what '$path' has a line that is not '<sha256>  <name>'" }
        [void]$set.Add($Matches[1].ToLowerInvariant())
    }
    return , $set
}

function IsPeBytes([byte[]]$b) {
    if ($b.Length -lt 64 -or $b[0] -ne 0x4D -or $b[1] -ne 0x5A) { return $false }
    $off = [BitConverter]::ToInt32($b, 60)
    if ($off -lt 0 -or $off -gt $b.Length - 4) { return $false }
    return ($b[$off] -eq 0x50 -and $b[$off + 1] -eq 0x45 -and $b[$off + 2] -eq 0 -and $b[$off + 3] -eq 0)
}

function FindSignTool {
    $pf = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if (-not $pf) { Fail 'no ProgramFiles(x86): pass -SignTool' }
    $bin = Join-Path $pf 'Windows Kits\10\bin'
    $best = $null
    if (Test-Path -LiteralPath $bin) {
        foreach ($d in Get-ChildItem -LiteralPath $bin -Directory) {
            $v = $null
            if (-not [version]::TryParse($d.Name, [ref]$v)) { continue }
            $exe = Join-Path $d.FullName 'x64\signtool.exe'
            if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
            if ($null -eq $best -or $v -gt $best.Version) { $best = [pscustomobject]@{ Version = $v; Path = $exe } }
        }
    }
    if ($null -eq $best) { Fail "no signtool.exe under '$bin\<version>\x64' (pass -SignTool)" }
    return $best.Path
}

# The checks every file shares: no `..`, no `\\?\`, no `:` in the leaf (an alternate data stream).
function PathProblem([string]$f) {
    if ($f.StartsWith('\\?\') -or $f.StartsWith('//?/')) { return "the path has a \\?\ prefix: $f" }
    if ($f -match '(^|[\\/])\.\.([\\/]|$)') { return "the path has a '..' segment: $f" }
    $leaf = [System.IO.Path]::GetFileName($f)
    if ($leaf.Contains(':')) { return "the leaf name has a ':' (an alternate stream): $f" }
    return $null
}

# The extra checks of a window file: a regular file, no reparse point (itself or its folder), one hard link.
function WindowFileProblem([string]$full) {
    $item = Get-Item -LiteralPath $full -Force
    if ($item.PSIsContainer) { return 'a folder, not a file' }
    if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { return 'a reparse point' }
    $dir = Get-Item -LiteralPath ([System.IO.Path]::GetDirectoryName($full)) -Force
    if ($dir.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { return 'in a folder that is a reparse point' }
    $links = @(& fsutil hardlink list $full 2>$null | Where-Object { $_.Trim() })
    if ($LASTEXITCODE -ne 0) { return 'a file whose hard links cannot be counted' }
    if ($links.Count -gt 1) { return "a file with $($links.Count) hard links" }
    return $null
}

if (-not $Backend) { Fail 'no backend (-Backend azure|test or LITEPACK_SIGN_BACKEND)' }
if (-not $Files -or $Files.Count -eq 0) { Fail 'no file to sign' }
if ($Backend -eq 'test' -and -not $Thumbprint) { Fail 'the test backend needs -Thumbprint (LITEPACK_SIGN_THUMBPRINT)' }

$unsigned = ReadList $UnsignedList 'unsigned list' $false
$signable = if ($SignableList) { ReadList $SignableList 'signable list' $false } else { , [System.Collections.Generic.HashSet[string]]::new() }
$signed = ReadList $SignedList 'signed list' $true
$SignedList = [System.IO.Path]::GetFullPath($SignedList)

# The azure backend signs with the pinned tools only: both given explicitly and on the tools list.
if ($Backend -eq 'azure') {
    if (-not $SignTool) { Fail 'the azure backend needs -SignTool (LITEPACK_SIGNTOOL), the pinned one: no fallback to the image''s' }
    if (-not $Dlib) { Fail 'the azure backend needs -Dlib (LITEPACK_SIGN_DLIB)' }
    if (-not $Metadata) { Fail 'the azure backend needs -Metadata (LITEPACK_SIGN_METADATA)' }
    $tools = ReadList $ToolsList 'tools list' $false
    $SignTool = AbsPath 'signtool' $SignTool
    $Dlib = AbsPath 'dlib' $Dlib
    foreach ($p in @($SignTool, $Dlib)) {
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { Fail "no such tool file: $p" }
        if (-not $tools.Contains((Sha256Of $p))) { Fail "$p is not on the tools list (its SHA-256 is $(Sha256Of $p))" }
    }
    $exe = $SignTool
}
else {
    $exe = if ($SignTool) { AbsPath 'signtool' $SignTool } else { FindSignTool }
}

# The bundle window: open only while the folder named by -BundleDir exists.
$window = $null
if ($BundleDir) {
    $bd = AbsPath 'bundle window' $BundleDir
    if (Test-Path -LiteralPath $bd -PathType Container) { $window = $bd.TrimEnd('\', '/') }
}
$installerPath = $null
$ledgerPath = $null
$ledgerKinds = @()
if ($window) {
    if (-not $Ledger) { Fail 'a bundle window is open: the ledger is required (-Ledger, LITEPACK_SIGN_LEDGER)' }
    if ($BundleInstaller) { $installerPath = AbsPath 'bundle installer' $BundleInstaller }
}
if ($Ledger) {
    $ledgerPath = AbsPath 'ledger' $Ledger
    if (Test-Path -LiteralPath $ledgerPath) {
        $ledgerKinds = @([System.IO.File]::ReadAllLines($ledgerPath) | Where-Object { $_ } | ForEach-Object { ($_ -split "`t")[0] })
    }
}

# Decide for every file first; nothing is signed if one is refused.
$todo = @()
$refused = @()
$windowKinds = @{ installer = [bool]($ledgerKinds -contains 'installer'); uninstaller = [bool]($ledgerKinds -contains 'uninstaller') }
foreach ($f in $Files) {
    $problem = PathProblem $f
    if ($problem) { $refused += $problem; continue }
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { Fail "no such file: $f" }
    $full = (Resolve-Path -LiteralPath $f).ProviderPath
    $bytes = [System.IO.File]::ReadAllBytes($full)   # read once: the same bytes are hashed, copied and signed
    $hash = Sha256OfBytes $bytes
    $name = Split-Path -Leaf $full
    $kind = $null
    if ($signed.Contains($hash)) {
        Write-Host "release-sign: $name ($hash) is on the signed list: left alone"
        continue
    }
    elseif ($unsigned.Contains($hash) -or $signable.Contains($hash)) {
        $kind = 'listed'
    }
    elseif ($window) {
        $dir = [System.IO.Path]::GetDirectoryName($full)
        $isInstaller = $installerPath -and ($full -ieq $installerPath)
        $why = $null
        if (-not (IsPeBytes $bytes)) { $why = 'not a PE' }
        else { $why = WindowFileProblem $full }
        if ($why) { $refused += "$name ($hash): refused in the bundle window: $why" }
        elseif ($isInstaller) {
            if ($windowKinds.installer) { $refused += "$name ($hash): a second installer in one bundle window" }
            else { $kind = 'installer'; $windowKinds.installer = $true }
        }
        elseif ($dir -ieq $window) {
            if ($windowKinds.uninstaller) { $refused += "$name ($hash): a second uninstaller in one bundle window" }
            else {
                $pyArgs = @('-I', (Join-Path $PSScriptRoot 'e7-verify-signatures.py'), 'uninstaller-check', $full)
                if ($NsisStub) { $pyArgs += @('--stub', (AbsPath 'nsis stub' $NsisStub)) }
                $out = (& $Python @pyArgs 2>&1 | Out-String).Trim()
                if ($LASTEXITCODE -ne 0) { $refused += "$name ($hash): not an NSIS uninstaller: $out" }
                else { $kind = 'uninstaller'; $windowKinds.uninstaller = $true }
            }
        }
        else { $refused += "$name ($hash): on no list and neither the bundle installer nor a file directly in the bundle folder" }
    }
    else {
        $refused += "$name ($hash): on no list and outside the bundle window"
    }
    if ($kind) { $todo += [pscustomobject]@{ Path = $full; Name = $name; Hash = $hash; Kind = $kind; Bytes = $bytes } }
}
if ($refused.Count -gt 0) {
    Fail ('refused: ' + ($refused -join '; ') + '; nothing was signed')
}
if ($todo.Count -eq 0) { exit 0 }

$tsa = @('/tr', $Timestamp, '/td', 'SHA256')
foreach ($t in $todo) {
    if ($DryRun) {
        $shown = @($t.Path)
    }
    else {
        # Hash and sign the same bytes: a private copy of what was read, re-hashed before signing.
        $priv = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N'))
        [void](New-Item -ItemType Directory -Path $priv)
        $work = Join-Path $priv $t.Name
        [System.IO.File]::WriteAllBytes($work, $t.Bytes)
        if ((Sha256Of $work) -ne $t.Hash) { Fail "$($t.Name): the private copy does not have the listed hash" }
        $shown = @($work)
    }
    if ($Backend -eq 'azure') {
        $argv = @('sign', '/fd', 'SHA256') + $tsa + @('/dlib', $Dlib, '/dmdf', $Metadata) + $shown
    }
    else {
        $argv = @('sign', '/sha1', $Thumbprint, '/fd', 'SHA256') + $tsa + $shown
    }
    if ($DryRun) {
        Write-Host ("release-sign: dry run ($($t.Kind)): " + (@($exe) + $argv -join ' '))
        continue
    }
    Write-Host "release-sign: signing $($t.Name) ($($t.Hash), $($t.Kind)) with the $Backend backend"
    $ok = $false
    foreach ($try in 1..3) {
        & $exe @argv
        if ($LASTEXITCODE -eq 0) { $ok = $true; break }
        Write-Host "release-sign: signtool failed ($LASTEXITCODE) on $($t.Name), try $try of 3"
        if ($try -lt 3) {
            Start-Sleep -Seconds (5 * $try * $try)
            [System.IO.File]::WriteAllBytes($work, $t.Bytes)   # a failed try must leave the pre-sign bytes
        }
    }
    if (-not $ok) { Remove-Item -LiteralPath $priv -Recurse -Force -ErrorAction SilentlyContinue; Fail "signtool failed on $($t.Name) three times" }
    $after = Sha256Of $work
    if ($after -eq $t.Hash) { Fail "$($t.Name) is byte-identical after signtool: not signed" }
    Move-Item -LiteralPath $work -Destination $t.Path -Force
    Remove-Item -LiteralPath $priv -Recurse -Force
    [System.IO.File]::AppendAllText($SignedList, "$after *$($t.Name)`n", [System.Text.Encoding]::ASCII)
    if ($ledgerPath) {
        [System.IO.File]::AppendAllText($ledgerPath, "$($t.Kind)`t$($t.Hash)`t$after`t$($t.Path)`n", [System.Text.UTF8Encoding]::new($false))
    }
    [void]$signed.Add($after)
    Write-Host "release-sign: $($t.Name) signed ($($t.Kind)), new SHA-256 $after, on the signed list"
}
exit 0
