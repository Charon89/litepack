# E7-3 part 1: the CI self-test of scripts/release-sign.ps1 and scripts/e7-verify-signatures.py (the job `signing`
# of .github/workflows/release-checks.yml). It needs Windows, PowerShell 7, admin rights (the throwaway certificate is
# trusted in the machine's Root and TrustedPublisher stores), rustc, Python and the Windows SDK's signtool. It uses no
# secret and no network but the timestamp server. It never runs on a developer machine; CI removes the certificate
# afterwards with scripts/release-sign-cleanup.ps1 (step `if: always()`).
#
#   pwsh -File scripts/release-sign-selftest.ps1 -Work <empty folder>
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Work)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$signer = Join-Path $PSScriptRoot 'release-sign.ps1'
$verifier = Join-Path $PSScriptRoot 'e7-verify-signatures.py'
$subject = 'CN=LitePack Test'
$tsa = 'http://timestamp.acs.microsoft.com'
$script:count = 0

function Assert([bool]$cond, [string]$what) {
    if (-not $cond) { throw "FAILED: $what" }
    $script:count++
    Write-Host "ok   $what"
}

function Sha([string]$p) { (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLowerInvariant() }

# Highest Windows SDK x64 signtool, versions compared numerically.
function FindSignTool {
    $bin = Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Windows Kits\10\bin'
    $best = Get-ChildItem -LiteralPath $bin -Directory |
        Where-Object { $v = $null; [version]::TryParse($_.Name, [ref]$v) -and (Test-Path (Join-Path $_.FullName 'x64\signtool.exe')) } |
        Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
    return (Join-Path $best.FullName 'x64\signtool.exe')
}
$signtool = FindSignTool
Write-Host "signtool: $signtool"

# Runs the signer in its own pwsh, returns the exit code and keeps its output.
$script:last = ''
function Sign([string[]]$argv, [hashtable]$envVars = @{}) {
    $saved = @{}
    foreach ($k in $envVars.Keys) { $saved[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $envVars[$k]) }
    try {
        $script:last = (& pwsh -NoProfile -File $signer @argv 2>&1 | Out-String)
        $rc = $LASTEXITCODE
    }
    finally { foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) } }
    Write-Host $script:last
    Write-Host "(exit $rc)"
    return $rc
}

function Verify([string]$file, [switch]$Show) {
    $out = (& $signtool verify /pa /v /tw $file 2>&1 | Out-String)
    $rc = $LASTEXITCODE
    if ($Show) { Write-Host "--- signtool verify /pa /v /tw $(Split-Path -Leaf $file) (exit $rc) ---"; Write-Host $out; Write-Host '--- end ---' }
    return [pscustomobject]@{ Rc = $rc; Out = $out }
}

function Py([string[]]$argv) {
    $out = (& python -I @argv 2>&1 | Out-String)
    $rc = $LASTEXITCODE
    Write-Host $out
    Write-Host "(exit $rc)"
    return [pscustomobject]@{ Rc = $rc; Out = $out }
}

New-Item -ItemType Directory -Force -Path $Work | Out-Null
$Work = (Resolve-Path $Work).ProviderPath

# --- the two scripts' own self-tests -------------------------------------------------------------------------------
Assert ((Py @((Join-Path $PSScriptRoot 'e7-verify-signatures.py'), '--self-test')).Rc -eq 0) 'e7-verify-signatures.py --self-test'
Assert ((Py @((Join-Path $PSScriptRoot 'e7-artefacts.py'), '--self-test')).Rc -eq 0) 'e7-artefacts.py --self-test'

# --- a throwaway certificate, trusted on this runner only ----------------------------------------------------------
$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject $subject -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddDays(2)
$thumb = $cert.Thumbprint
if ($env:GITHUB_ENV) { "LITEPACK_TEST_THUMB=$thumb" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8 }
$cer = Join-Path $Work 'test.cer'
Export-Certificate -Cert "Cert:\CurrentUser\My\$thumb" -FilePath $cer | Out-Null
foreach ($store in 'Root', 'TrustedPublisher') {
    & certutil -addstore -f $store $cer | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "certutil -addstore $store failed" }
}
Write-Host "throwaway certificate $subject, thumbprint $thumb, trusted in Root and TrustedPublisher"

# --- tiny PEs ------------------------------------------------------------------------------------------------------
function MakePe([string]$name, [string]$dir) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $src = Join-Path $Work "$name.rs"
    Set-Content -LiteralPath $src -Value "fn main() { println!(`"$name`"); }" -Encoding ascii
    # From the work folder: rust-toolchain.toml of the repository would make rustup install its toolchain.
    Push-Location $Work
    try { & rustc --edition 2021 -C opt-level=0 -o (Join-Path $dir "$name.exe") $src 2>&1 | Out-Host } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "rustc failed for $name" }
    return (Join-Path $dir "$name.exe")
}
$in = Join-Path $Work 'in'
$a = MakePe 'alpha' $in
$b = MakePe 'bravo' $in
$f = MakePe 'foxtrot' $in
$t = MakePe 'tool' $in
$u = MakePe 'unlisted' $in
$g = MakePe 'golf' $in
$n = MakePe 'nostamp' $in
$w = MakePe 'window' (Join-Path $Work 'bundle')
$w2 = MakePe 'late' (Join-Path $Work 'bundle-closed')

function List([string]$path, [string[]]$files) {
    $lines = $files | ForEach-Object { "$(Sha $_) *$(Split-Path -Leaf $_)" }
    [System.IO.File]::WriteAllText($path, (($lines -join "`n") + "`n"), [System.Text.Encoding]::ASCII)
}
$unsignedList = Join-Path $Work 'unsigned.sha256'
$toolsList = Join-Path $Work 'tools.sha256'
$signedList = Join-Path $Work 'signed.sha256'
List $unsignedList @($a, $b, $f, $g)
List $toolsList @($t)
$common = @('-Backend', 'test', '-Thumbprint', $thumb, '-UnsignedList', $unsignedList, '-ToolsList', $toolsList, '-SignedList', $signedList, '-SignTool', $signtool)

# 1. Listed files (unsigned list and tools list) are signed and land on the signed list.
$ha, $hb, $ht = (Sha $a), (Sha $b), (Sha $t)
Assert ((Sign ($common + @($a, $b, $t))) -eq 0) 'a listed file and a tools-listed file are signed (exit 0)'
$signedLines = [System.IO.File]::ReadAllLines($signedList)
Assert ($signedLines.Count -eq 3) 'signed.sha256 has three lines'
foreach ($p in $a, $b, $t) {
    Assert ((Sha $p) -ne ((@{ $a = $ha; $b = $hb; $t = $ht })[$p])) "$(Split-Path -Leaf $p) changed"
    Assert ($signedLines -contains "$(Sha $p) *$(Split-Path -Leaf $p)") "$(Split-Path -Leaf $p) is on signed.sha256 with its new hash"
    Assert ((Verify $p).Rc -eq 0) "signtool verify /pa passes on $(Split-Path -Leaf $p)"
}
[void](Verify $a -Show)

# 2. An unlisted file is refused, and a call that mixes a listed and an unlisted file signs nothing.
$hu, $hf = (Sha $u), (Sha $f)
$rc = Sign ($common + @($u))
Assert ($rc -ne 0) 'an unlisted file is refused (non-zero exit)'
Assert ($script:last -match 'unlisted\.exe' -and $script:last -match $hu) 'the refusal names the file and its hash'
Assert ((Sha $u) -eq $hu) 'the unlisted file is byte-identical'
$rc = Sign ($common + @($f, $u))
Assert ($rc -ne 0 -and (Sha $f) -eq $hf -and (Sha $u) -eq $hu) 'a listed and an unlisted file together: refused, neither signed'
Assert ([System.IO.File]::ReadAllLines($signedList).Count -eq 3) 'signed.sha256 is unchanged by the refusals'

# 3. A file already on the signed list is left byte-identical (and a second signature is not appended).
$ha2 = Sha $a
Assert ((Sign ($common + @($a))) -eq 0) 'a file already signed: exit 0'
Assert ((Sha $a) -eq $ha2) 'a file already on signed.sha256 is byte-identical afterwards'
Assert ([System.IO.File]::ReadAllLines($signedList).Count -eq 3) 'signed.sha256 gains no line'

# 4. The bundle window: a PE in its folder is accepted only while it is open. Open = the variable names an existing
#    folder; the call is made the way Tauri's signCommand makes it, with one path and everything else in the environment.
$bundle = Join-Path $Work 'bundle'
$tauriEnv = @{
    LITEPACK_SIGN_BACKEND = 'test'; LITEPACK_SIGN_THUMBPRINT = $thumb; LITEPACK_UNSIGNED_SHA256 = $unsignedList
    LITEPACK_TOOLS_SHA256 = $toolsList; LITEPACK_SIGNED_SHA256 = $signedList; LITEPACK_SIGNTOOL = $signtool
}
$hw = Sha $w
Assert ((Sign @($w) $tauriEnv) -ne 0 -and (Sha $w) -eq $hw) 'window closed (no variable): a file in the bundle folder is refused'
Assert ((Sign @($w) ($tauriEnv + @{ LITEPACK_BUNDLE_WINDOW = (Join-Path $Work 'no-such-folder') })) -ne 0 -and (Sha $w) -eq $hw) `
    'window named but its folder does not exist: closed, refused'
Assert ((Sign @($u) ($tauriEnv + @{ LITEPACK_BUNDLE_WINDOW = $bundle })) -ne 0 -and (Sha $u) -eq $hu) 'window open: a file outside its folder is still refused'
$notPe = Join-Path $bundle 'text.exe'
Set-Content -LiteralPath $notPe -Value 'not a PE' -Encoding ascii
Assert ((Sign @($notPe) ($tauriEnv + @{ LITEPACK_BUNDLE_WINDOW = $bundle })) -ne 0) 'window open: a file that is not a PE is refused'
Remove-Item -LiteralPath $notPe
Assert ((Sign @($w) ($tauriEnv + @{ LITEPACK_BUNDLE_WINDOW = $bundle })) -eq 0) 'window open: a PE in the bundle folder is signed'
Assert ((Sha $w) -ne $hw -and ([System.IO.File]::ReadAllLines($signedList) -contains "$(Sha $w) *window.exe")) 'the window file is on signed.sha256'
Assert ((Verify $w).Rc -eq 0) 'signtool verify /pa passes on the window file'
$hw2 = Sha $w2
Assert ((Sign @($w2) $tauriEnv) -ne 0 -and (Sha $w2) -eq $hw2) 'window closed again: the next file in a folder is refused'

# 5. The azure backend's dry run: the command of the design, nothing signed, the metadata not printed.
$meta = Join-Path $Work 'metadata.json'
Set-Content -LiteralPath $meta -Value '{"secret-marker-should-not-print": 1}' -Encoding ascii
$hg = Sha $g
$rc = Sign @('-Backend', 'azure', '-Dlib', 'Azure.CodeSigning.Dlib.dll', '-Metadata', $meta, '-DryRun', '-UnsignedList', $unsignedList,
    '-ToolsList', $toolsList, '-SignedList', $signedList, '-SignTool', $signtool, $g)
Assert ($rc -eq 0 -and (Sha $g) -eq $hg) 'azure dry run: exit 0 and the file is untouched'
Assert ($script:last -match [regex]::Escape("sign /fd SHA256 /tr $tsa /td SHA256 /dlib Azure.CodeSigning.Dlib.dll /dmdf $meta")) `
    'azure dry run prints the design command'
Assert ($script:last -notmatch 'secret-marker') 'the metadata content is not printed'
Assert ((Sign @('-Backend', 'azure', '-DryRun', '-UnsignedList', $unsignedList, '-ToolsList', $toolsList, '-SignedList', $signedList, $g)) -ne 0) `
    'azure backend without a dlib: refused'

# --- the verifier --------------------------------------------------------------------------------------------------
$ver = '0.0.0'
function Zip([string]$folder, [string]$name, [string[]]$files) {
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $stage = Join-Path $folder 'stage'
    New-Item -ItemType Directory -Force -Path (Join-Path $stage 'LitePack') | Out-Null
    foreach ($p in $files) { Copy-Item -LiteralPath $p -Destination (Join-Path $stage 'LitePack') }
    Compress-Archive -Path (Join-Path $stage 'LitePack') -DestinationPath (Join-Path $folder $name) -Force
    Remove-Item -Recurse -Force $stage
}
function Verifier([string]$folder, [string]$list, [string]$subj) {
    return (Py @($verifier, $folder, '--signed', $list, '--subject', $subj, '--signtool', $signtool))
}
$zipName = "litepack-$ver-windows-x64-cli.zip"

# A signature without a timestamp, made by signtool directly (the signer always timestamps).
& $signtool sign /sha1 $thumb /fd SHA256 $n 2>&1 | Out-Host
Assert ($LASTEXITCODE -eq 0) 'signtool signs a PE without a timestamp'
[void](Verify $n -Show)
$listWithN = Join-Path $Work 'signed-with-nostamp.sha256'
Copy-Item -LiteralPath $signedList -Destination $listWithN
[System.IO.File]::AppendAllText($listWithN, "$(Sha $n) *nostamp.exe`n", [System.Text.Encoding]::ASCII)

$good = Join-Path $Work 'assets-good'
Zip $good $zipName @($a, $b, $t)
$r = Verifier $good $signedList $subject
Assert ($r.Rc -eq 0 -and $r.Out -match '3 PEs checked') 'verifier passes on a signed set inside a zip'

$unsignedDir = Join-Path $Work 'assets-unsigned'
Zip $unsignedDir $zipName @($a, $u)
$r = Verifier $unsignedDir $signedList $subject
Assert ($r.Rc -ne 0 -and $r.Out -match 'unlisted\.exe' -and $r.Out -match 'not on the signed list') 'verifier fails on an unsigned PE inside a zip'

$nostampDir = Join-Path $Work 'assets-nostamp'
Zip $nostampDir $zipName @($a, $n)
$r = Verifier $nostampDir $listWithN $subject
Assert ($r.Rc -ne 0 -and $r.Out -match 'nostamp\.exe' -and $r.Out -match 'not timestamped') 'verifier fails on a PE signed without a timestamp'
$r = Verifier $nostampDir $signedList $subject
Assert ($r.Rc -ne 0) 'verifier fails on that PE when it is also missing from the list'

$r = Verifier $good $signedList 'CN=Someone Else'
Assert ($r.Rc -ne 0 -and $r.Out -match "expected 'Someone Else'") 'verifier fails on a wrong expected subject'
$r = Verifier $good $signedList "CN=LitePack Test, O=Nobody, C=ZZ"
Assert ($r.Rc -eq 0) 'verifier takes the CN of a full DN'

# An untrusted root: a second throwaway certificate, in the user's store only (never exported, never trusted).
$cert2 = New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=LitePack Untrusted' -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddDays(2)
if ($env:GITHUB_ENV) { "LITEPACK_TEST_THUMB2=$($cert2.Thumbprint)" | Out-File -FilePath $env:GITHUB_ENV -Append -Encoding utf8 }
$x = MakePe 'untrusted' $in
& $signtool sign /sha1 $cert2.Thumbprint /fd SHA256 /tr $tsa /td SHA256 $x 2>&1 | Out-Host
Assert ($LASTEXITCODE -eq 0) 'signtool signs a PE with an untrusted certificate'
$r = Verify $x -Show
Assert ($r.Rc -ne 0) 'signtool verify /pa fails on an untrusted root'
$untrustedList = Join-Path $Work 'signed-with-untrusted.sha256'
Copy-Item -LiteralPath $signedList -Destination $untrustedList
[System.IO.File]::AppendAllText($untrustedList, "$(Sha $x) *untrusted.exe`n", [System.Text.Encoding]::ASCII)
$untrustedDir = Join-Path $Work 'assets-untrusted'
Zip $untrustedDir $zipName @($a, $x)
$r = Verifier $untrustedDir $untrustedList $subject
Assert ($r.Rc -ne 0 -and $r.Out -match 'untrusted\.exe') 'verifier fails on a PE whose root is not trusted'

Write-Host "release-sign self-test: $script:count checks passed"
exit 0
