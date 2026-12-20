# E7-3 part 1: the one signer of the release workflow (docs/notes/e7-design.md section 1, "What runs beside the
# credential"). PowerShell 7. It is called by a job step with a list of files, and by Tauri's `signCommand` with one
# path (`%1`), so every setting but the files can come from an environment variable; a parameter wins over its variable.
#
#   pwsh -File scripts/release-sign.ps1 -Backend test|azure [-UnsignedList f] [-ToolsList f] [-SignedList f]
#        [-BundleDir d] [-SignTool exe] [-Timestamp url] [-Thumbprint sha1] [-Dlib dll] [-Metadata json] [-DryRun]
#        <file> [<file> ...]
#
# A file is signed only if its SHA-256 is on the unsigned list or the tools list; a file whose SHA-256 is already on
# the signed list is left alone (exit 0); anything else is refused with its name and hash and a non-zero exit. All
# files are checked before any is signed, so one refusal means nothing was signed. While a bundle window is open
# (-BundleDir names an existing folder: the step that runs the bundler sets it to the folder makensis writes to) a
# PE directly in that folder is accepted too, which is the uninstaller and the installer, whose hashes cannot be
# listed beforehand. After each signature the new SHA-256 and the file's name are appended to the signed list.
#
# Parameter                Environment variable            Meaning
#   -Backend               LITEPACK_SIGN_BACKEND           `azure` or `test`
#   -UnsignedList          LITEPACK_UNSIGNED_SHA256        sha256sum file of the build jobs' binaries
#   -ToolsList             LITEPACK_TOOLS_SHA256           sha256sum file of the pinned tools (NSIS plugin DLLs ...)
#   -SignedList            LITEPACK_SIGNED_SHA256          sha256sum file this script reads and appends to
#   -BundleDir             LITEPACK_BUNDLE_WINDOW          makensis's output folder; unset or empty = window closed
#   -SignTool              LITEPACK_SIGNTOOL               signtool.exe (default: highest Windows SDK x64 one)
#   -Timestamp             LITEPACK_TIMESTAMP_URL          RFC 3161 server (default: Microsoft's, design section 1)
#   -Thumbprint            LITEPACK_SIGN_THUMBPRINT        test backend: certificate in Cert:\CurrentUser\My
#   -Dlib                  LITEPACK_SIGN_DLIB              azure backend: Azure.CodeSigning.Dlib.dll
#   -Metadata              LITEPACK_SIGN_METADATA          azure backend: the metadata.json (never printed)
#   -DryRun                                                print the signtool command, run nothing, write nothing
#
# Nothing here prints a secret, a token or the metadata file's content; the metadata file is only named.
[CmdletBinding(PositionalBinding = $false)]
param(
    [ValidateSet('azure', 'test', '')][string]$Backend = '',
    [string]$UnsignedList = '',
    [string]$ToolsList = '',
    [string]$SignedList = '',
    [string]$BundleDir = '',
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

function Pick([string]$value, [string]$envName, [string]$default = '') {
    if ($value) { return $value }
    $e = [Environment]::GetEnvironmentVariable($envName)
    if ($e) { return $e }
    return $default
}

$Backend = Pick $Backend 'LITEPACK_SIGN_BACKEND'
$UnsignedList = Pick $UnsignedList 'LITEPACK_UNSIGNED_SHA256'
$ToolsList = Pick $ToolsList 'LITEPACK_TOOLS_SHA256'
$SignedList = Pick $SignedList 'LITEPACK_SIGNED_SHA256'
$BundleDir = Pick $BundleDir 'LITEPACK_BUNDLE_WINDOW'
$SignTool = Pick $SignTool 'LITEPACK_SIGNTOOL'
$Timestamp = Pick $Timestamp 'LITEPACK_TIMESTAMP_URL' 'http://timestamp.acs.microsoft.com'
$Thumbprint = Pick $Thumbprint 'LITEPACK_SIGN_THUMBPRINT'
$Dlib = Pick $Dlib 'LITEPACK_SIGN_DLIB'
$Metadata = Pick $Metadata 'LITEPACK_SIGN_METADATA'

function Fail([string]$message) {
    [Console]::Error.WriteLine("release-sign: $message")
    exit 1
}

function Sha256Of([string]$path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
}

# The hashes of a sha256sum file ("<hex> *<name>" or "<hex>  <name>"); a missing file is an empty list only when
# $optional (the signed list starts absent).
function ReadList([string]$path, [string]$what, [bool]$optional) {
    $set = [System.Collections.Generic.HashSet[string]]::new()
    if (-not $path) { Fail "no $what given" }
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

function IsPe([string]$path) {
    $fs = [System.IO.File]::OpenRead($path)
    try {
        $head = New-Object byte[] 64
        if ($fs.Read($head, 0, 64) -lt 64) { return $false }
        if ($head[0] -ne 0x4D -or $head[1] -ne 0x5A) { return $false }
        $off = [BitConverter]::ToInt32($head, 60)
        if ($off -lt 0 -or $off -gt $fs.Length - 4) { return $false }
        [void]$fs.Seek($off, 'Begin')
        $sig = New-Object byte[] 4
        if ($fs.Read($sig, 0, 4) -lt 4) { return $false }
        return ($sig[0] -eq 0x50 -and $sig[1] -eq 0x45 -and $sig[2] -eq 0 -and $sig[3] -eq 0)
    }
    finally { $fs.Dispose() }
}

function FindSignTool([string]$given) {
    if ($given) {
        if (-not (Test-Path -LiteralPath $given -PathType Leaf)) { Fail "no signtool at '$given'" }
        return $given
    }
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

if (-not $Backend) { Fail 'no backend (-Backend azure|test or LITEPACK_SIGN_BACKEND)' }
if (-not $Files -or $Files.Count -eq 0) { Fail 'no file to sign' }
if ($Backend -eq 'test' -and -not $Thumbprint) { Fail 'the test backend needs -Thumbprint (LITEPACK_SIGN_THUMBPRINT)' }
if ($Backend -eq 'azure') {
    if (-not $Dlib) { Fail 'the azure backend needs -Dlib (LITEPACK_SIGN_DLIB)' }
    if (-not $Metadata) { Fail 'the azure backend needs -Metadata (LITEPACK_SIGN_METADATA)' }
}

$unsigned = ReadList $UnsignedList 'unsigned list' $false
$tools = ReadList $ToolsList 'tools list' $false
$signed = ReadList $SignedList 'signed list' $true

# The bundle window: open only while the folder named by -BundleDir exists.
$window = $null
if ($BundleDir -and (Test-Path -LiteralPath $BundleDir -PathType Container)) {
    $window = [System.IO.Path]::GetFullPath($BundleDir).TrimEnd('\', '/')
}

# Decide for every file first; nothing is signed if one is refused.
$todo = @()
$refused = @()
foreach ($f in $Files) {
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) { Fail "no such file: $f" }
    $full = (Resolve-Path -LiteralPath $f).ProviderPath
    $hash = Sha256Of $full
    $name = Split-Path -Leaf $full
    if ($signed.Contains($hash)) {
        Write-Host "release-sign: $name ($hash) is on the signed list: left alone"
    }
    elseif ($unsigned.Contains($hash) -or $tools.Contains($hash)) {
        $todo += [pscustomobject]@{ Path = $full; Name = $name; Hash = $hash; Why = 'listed' }
    }
    elseif ($window -and ([System.IO.Path]::GetDirectoryName($full) -ieq $window) -and (IsPe $full)) {
        $todo += [pscustomobject]@{ Path = $full; Name = $name; Hash = $hash; Why = 'bundle window' }
    }
    else {
        $refused += "$name ($hash)"
    }
}
if ($refused.Count -gt 0) {
    Fail ("refused, on no list and outside the bundle window: " + ($refused -join '; ') + '; nothing was signed')
}
if ($todo.Count -eq 0) { exit 0 }

$exe = FindSignTool $SignTool
$tsa = @('/tr', $Timestamp, '/td', 'SHA256')
foreach ($t in $todo) {
    if ($Backend -eq 'azure') {
        $argv = @('sign', '/fd', 'SHA256') + $tsa + @('/dlib', $Dlib, '/dmdf', $Metadata, $t.Path)
    }
    else {
        $argv = @('sign', '/sha1', $Thumbprint, '/fd', 'SHA256') + $tsa + @($t.Path)
    }
    if ($DryRun) {
        Write-Host ("release-sign: dry run ($($t.Why)): " + (@($exe) + $argv -join ' '))
        continue
    }
    Write-Host "release-sign: signing $($t.Name) ($($t.Hash), $($t.Why)) with the $Backend backend"
    & $exe @argv
    if ($LASTEXITCODE -ne 0) { Fail "signtool failed ($LASTEXITCODE) on $($t.Name)" }
    $after = Sha256Of $t.Path
    if ($after -eq $t.Hash) { Fail "$($t.Name) is byte-identical after signtool: not signed" }
    [System.IO.File]::AppendAllText($SignedList, "$after *$($t.Name)`n", [System.Text.Encoding]::ASCII)
    [void]$signed.Add($after)
    Write-Host "release-sign: $($t.Name) signed, new SHA-256 $after, on the signed list"
}
exit 0
