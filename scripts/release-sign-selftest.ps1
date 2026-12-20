# E7-3 part 1: the CI self-test of scripts/release-sign.ps1 and scripts/e7-verify-signatures.py (the job `signing`
# of .github/workflows/release-checks.yml). It needs Windows, PowerShell 7, admin rights (the throwaway certificate is
# trusted in the machine's Root and TrustedPublisher stores), rustc, Python and the Windows SDK's signtool. It uses no
# secret and no network but the timestamp server. It never runs on a developer machine; CI removes the certificate
# afterwards in a workflow step (`if: always()`) that removes the thumbprints it exports to GITHUB_ENV.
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

# Advanced functions: a surplus positional argument (e.g. from a broken quote) throws instead of being dropped.
function Assert {
    [CmdletBinding()]
    param([Parameter(Mandatory, Position = 0)][bool]$cond, [Parameter(Mandatory, Position = 1)][string]$what)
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

# A copy of a hashtable with the entries of another laid over it (`+` fails on a duplicate key).
function Merge([hashtable]$base, [hashtable]$over) {
    $m = $base.Clone()
    foreach ($k in $over.Keys) { $m[$k] = $over[$k] }
    return $m
}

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
$mk = MakePe 'makensis' $in
$u = MakePe 'unlisted' $in
$g = MakePe 'golf' $in
$n = MakePe 'nostamp' $in
$sl = MakePe 'slowtsa' $in
$dlib = Join-Path $Work 'Azure.CodeSigning.Dlib.dll'
Set-Content -LiteralPath $dlib -Value 'not a real dlib' -Encoding ascii

function List([string]$path, [string[]]$files) {
    $lines = $files | ForEach-Object { "$(Sha $_) *$(Split-Path -Leaf $_)" }
    [System.IO.File]::WriteAllText($path, (($lines -join "`n") + "`n"), [System.Text.Encoding]::ASCII)
}
$unsignedList = Join-Path $Work 'unsigned.sha256'
$signableList = Join-Path $Work 'signable.sha256'
$toolsList = Join-Path $Work 'tools.sha256'
$signedList = Join-Path $Work 'signed.sha256'
$ledger = Join-Path $Work 'ledger.tsv'
List $unsignedList @($a, $b, $f, $g, $sl)
List $signableList @($t)
List $toolsList @($t, $mk, $signtool, $dlib)   # every tool, as the real tools.sha256: only $t is also signable
$common = @('-Backend', 'test', '-Thumbprint', $thumb, '-UnsignedList', $unsignedList, '-SignableList', $signableList,
    '-ToolsList', $toolsList, '-SignedList', $signedList, '-Ledger', $ledger, '-SignTool', $signtool)

# 1. Listed files (unsigned list and signable list) are signed and land on the signed list and in the ledger.
$ha, $hb, $ht = (Sha $a), (Sha $b), (Sha $t)
$before = @{ $a = $ha; $b = $hb; $t = $ht }
Assert ((Sign ($common + @($a, $b, $t))) -eq 0) 'a listed file and a signable-listed file are signed (exit 0)'
$signedLines = [System.IO.File]::ReadAllLines($signedList)
Assert ($signedLines.Count -eq 3) 'signed.sha256 has three lines'
$ledgerLines = [System.IO.File]::ReadAllLines($ledger)
Assert ($ledgerLines.Count -eq 6) 'the ledger has six lines: an intent and a result per signature'
foreach ($p in $a, $b, $t) {
    $leaf = Split-Path -Leaf $p
    Assert ((Sha $p) -ne $before[$p]) "$leaf changed"
    Assert ($signedLines -contains "$(Sha $p) *$leaf") "$leaf is on signed.sha256 with its new hash"
    Assert (@($ledgerLines | Where-Object { $_ -like "intent-listed`t$($before[$p])`t$('0' * 64)`t*$leaf" }).Count -eq 1) "$leaf has its intent line before the signature"
    Assert (@($ledgerLines | Where-Object { $_ -like "listed`t$($before[$p])`t$(Sha $p)`t*$leaf" }).Count -eq 1) "$leaf is in the ledger with its pre-hash and post-hash"
    Assert ((Verify $p).Rc -eq 0) "signtool verify /pa passes on $leaf"
}
[void](Verify $a -Show)
# The state after step 1, for the reconcile cases below.
$signed1 = Join-Path $Work 'signed-step1.sha256'
$ledger1 = Join-Path $Work 'ledger-step1.tsv'
Copy-Item -LiteralPath $signedList -Destination $signed1
Copy-Item -LiteralPath $ledger -Destination $ledger1

# 2. An unlisted file, and a tool that is only on the tools list, are refused; a mixed call signs nothing.
$hu, $hf, $hm = (Sha $u), (Sha $f), (Sha $mk)
$rc = Sign ($common + @($u))
Assert ($rc -ne 0) 'an unlisted file is refused (non-zero exit)'
Assert ($script:last -match 'unlisted\.exe' -and $script:last -match $hu -and $script:last -match 'outside the bundle window') 'the refusal names the file and its hash'
Assert ((Sha $u) -eq $hu) 'the unlisted file is byte-identical'
Assert ((Sign ($common + @($mk))) -ne 0 -and (Sha $mk) -eq $hm) 'a tool on the tools list only (makensis) is not signable'
$rc = Sign ($common + @($f, $u))
Assert ($rc -ne 0 -and (Sha $f) -eq $hf -and (Sha $u) -eq $hu) 'a listed and an unlisted file together: refused, neither signed'
Assert ([System.IO.File]::ReadAllLines($signedList).Count -eq 3) 'signed.sha256 is unchanged by the refusals'
Assert ([System.IO.File]::ReadAllLines($ledger).Count -eq 6) 'the ledger is unchanged by the refusals'
Assert ((Sign ($common + @('relative\path.exe'))) -ne 0) 'a relative file that does not exist is refused'
Assert ((Sign (@('-Backend', 'test', '-Thumbprint', $thumb, '-UnsignedList', 'unsigned.sha256', '-SignedList', $signedList, $f))) -ne 0 -and $script:last -match 'fully qualified') 'a relative list path is refused'

# 2b. Path settings: the stub must be on the tools list; drive-relative, rooted-only, relative and device-prefixed
#     paths are refused for a list and for the metadata file.
$hg0 = Sha $g
Assert ((Sign ($common + @('-NsisStub', $u, $g))) -ne 0 -and $script:last -match 'not on the tools list' -and (Sha $g) -eq $hg0) 'an NSIS stub that is not on the tools list is refused'
Assert ((Sign ($common + @('-DryRun', '-NsisStub', $mk, $g))) -eq 0 -and (Sha $g) -eq $hg0) 'an NSIS stub that is on the tools list is accepted (dry run)'
$g5Base = @('-Backend', 'test', '-Thumbprint', $thumb, '-SignedList', $signedList)
Assert ((Sign ($g5Base + @('-UnsignedList', '\dir\f', $f))) -ne 0 -and $script:last -match 'fully qualified') 'a rooted path without a drive (\dir\f) is refused'
Assert ((Sign ($g5Base + @('-UnsignedList', 'C:f', $f))) -ne 0 -and $script:last -match 'fully qualified') 'a drive-relative path (C:f) is refused'
Assert ((Sign (@('-Backend', 'azure', '-Metadata', 'metadata.json', '-DryRun', '-UnsignedList', $unsignedList, '-ToolsList', $toolsList, '-SignedList', $signedList, '-SignTool', $signtool, '-Dlib', $dlib, $g))) -ne 0 -and $script:last -match 'fully qualified') 'a relative -Metadata is refused'
foreach ($prefix in '\\?\', '//?/', '\\.\', '//./') {
    Assert ((Sign ($g5Base + @('-UnsignedList', "${prefix}C:\x\unsigned.sha256", $f))) -ne 0 -and $script:last -match 'device prefix') "a $prefix prefix on a setting path is refused"
}

# 3. A file already on the signed list is left byte-identical (and a second signature is not appended).
$ha2 = Sha $a
Assert ((Sign ($common + @($a))) -eq 0) 'a file already signed: exit 0'
Assert ((Sha $a) -eq $ha2) 'a file already on signed.sha256 is byte-identical afterwards'
Assert ([System.IO.File]::ReadAllLines($signedList).Count -eq 3) 'signed.sha256 gains no line'

# 3b. An explicitly empty parameter beats its variable; a timestamp server that is down fails after three tries and
#     leaves the file as it was.
$hs = Sha $sl
$envFull = @{ LITEPACK_SIGN_BACKEND = 'test'; LITEPACK_SIGN_THUMBPRINT = $thumb; LITEPACK_UNSIGNED_SHA256 = $unsignedList
    LITEPACK_SIGNABLE_SHA256 = $signableList; LITEPACK_SIGNED_SHA256 = $signedList; LITEPACK_SIGNTOOL = $signtool; LITEPACK_SIGN_LEDGER = $ledger }
Assert ((Sign @('-Thumbprint', '', $f) $envFull) -ne 0 -and $script:last -match 'needs -Thumbprint' -and (Sha $f) -eq $hf) 'an empty -Thumbprint beats LITEPACK_SIGN_THUMBPRINT'
Assert ((Sign @('-Timestamp', 'http://127.0.0.1:9/', $sl) $envFull) -ne 0 -and $script:last -match 'three times' -and (Sha $sl) -eq $hs) `
    'a timestamp server that is down: three tries, then failure with the file unchanged'
Assert ([System.IO.File]::ReadAllLines($signedList).Count -eq 3) 'the failed signature left signed.sha256 alone'

# 4. The bundle window, called the way Tauri's signCommand calls it: one path, everything else in the environment.
$bundle = Join-Path $Work 'bundle'
New-Item -ItemType Directory -Force -Path $bundle | Out-Null
$installer = Join-Path $bundle 'LitePack_0.0.0_x64-setup.exe'
$bledger = Join-Path $Work 'bundle-ledger.tsv'
$winEnv = Merge $envFull @{ LITEPACK_SIGN_LEDGER = $bledger; LITEPACK_BUNDLE_WINDOW = $bundle; LITEPACK_BUNDLE_INSTALLER = $installer }
function PlacePe([string]$name, [string]$to) { Copy-Item -LiteralPath (MakePe $name (Join-Path $Work 'src')) -Destination $to -Force }
function Refused {
    [CmdletBinding()]
    param([Parameter(Mandatory, Position = 0)][string]$what, [Parameter(Mandatory, Position = 1)][AllowEmptyString()][string[]]$argv, [Parameter(Mandatory, Position = 2)][hashtable]$envv, [Parameter(Mandatory, Position = 3)][string]$text, [Parameter(Position = 4)][AllowEmptyString()][AllowNull()][string]$file)
    $h = if ($file -and (Test-Path -LiteralPath $file -PathType Leaf)) { Sha $file } else { $null }
    $rc = Sign $argv $envv
    Assert ($rc -ne 0 -and $script:last -match $text) $what
    if ($h) { Assert ((Sha $file) -eq $h) "${what}: the file is byte-identical" }
}
PlacePe 'installerA' $installer
$hi = Sha $installer
Refused 'window closed (no variable): the installer is refused' @($installer) (Merge $envFull @{ LITEPACK_BUNDLE_INSTALLER = $installer }) 'outside the bundle window' $installer
Refused 'window named but its folder does not exist: closed' @($installer) (Merge $winEnv @{ LITEPACK_BUNDLE_WINDOW = (Join-Path $Work 'no-such-folder') }) 'outside the bundle window' $installer
Refused 'an empty -BundleDir beats the variable: closed' @('-BundleDir', '', $installer) $winEnv 'outside the bundle window' $installer
Refused 'window open without a ledger: refused' @($installer) (Merge $winEnv @{ LITEPACK_SIGN_LEDGER = '' }) 'ledger is required' $installer
Refused 'window open: a file outside its folder is refused' @($u) $winEnv 'neither the bundle installer nor a file directly' $u
$notPe = Join-Path $bundle 'text.exe'
Set-Content -LiteralPath $notPe -Value 'not a PE' -Encoding ascii
Refused 'window open: a file that is not a PE is refused' @($notPe) $winEnv 'not a PE' $notPe
Remove-Item -LiteralPath $notPe
$sub = Join-Path $bundle 'sub'
New-Item -ItemType Directory -Force -Path $sub | Out-Null
PlacePe 'insub' (Join-Path $sub 'insub.exe')
Refused 'window open: a PE in a subfolder of the window is refused' @((Join-Path $sub 'insub.exe')) $winEnv 'neither the bundle installer nor a file directly' (Join-Path $sub 'insub.exe')
Refused 'window open: a path with a .. segment is refused' @((Join-Path $sub '..\LitePack_0.0.0_x64-setup.exe')) $winEnv "'\.\.' segment" $installer
Set-Content -LiteralPath $installer -Stream evil -Value 'x'
Refused 'window open: an alternate stream of the installer is refused' @("$installer`:evil") $winEnv "':'" $installer
Remove-Item -LiteralPath $installer -Force
PlacePe 'installerA' $installer
$other = Join-Path $bundle 'other.exe'
PlacePe 'plainx64' $other
Refused 'window open: an x64 PE in the folder is not an uninstaller' @($other) $winEnv 'not an NSIS uninstaller' $other
Remove-Item -LiteralPath $other
# A reparse point and a hard link in the installer's place.
$real = Join-Path $Work 'realpe.exe'
Copy-Item -LiteralPath $installer -Destination $real
Remove-Item -LiteralPath $installer -Force
New-Item -ItemType SymbolicLink -Path $installer -Target $real | Out-Null
Refused 'window open: a symbolic link as the installer is refused' @($installer) $winEnv 'reparse point' $real
Remove-Item -LiteralPath $installer -Force
New-Item -ItemType HardLink -Path $installer -Target $real | Out-Null
Refused 'window open: a hard-linked installer is refused' @($installer) $winEnv 'hard links' $real
Remove-Item -LiteralPath $installer -Force
Remove-Item -LiteralPath $real -Force
PlacePe 'installerA' $installer
$hi = Sha $installer
# The uninstaller: a fake x86 NSIS PE (python's helper), accepted in a dry run, which writes nothing.
$unin = Join-Path $bundle 'uninst-temp.exe'
Assert ((Py @($verifier, 'fake-nsis', $unin)).Rc -eq 0) 'a fake NSIS uninstaller is written'
$rc = Sign @('-DryRun', $unin) $winEnv
Assert ($rc -eq 0 -and $script:last -match 'dry run \(uninstaller\)') 'window open: an NSIS uninstaller in the folder is accepted (dry run)'
Assert (-not (Test-Path -LiteralPath $bledger)) 'a dry run writes no ledger'
Assert ((Sign @($installer) $winEnv) -eq 0) 'window open: the installer at its exact path is signed'
Assert ((Sha $installer) -ne $hi -and ([System.IO.File]::ReadAllLines($signedList) -contains "$(Sha $installer) *$(Split-Path -Leaf $installer)")) 'the installer is on signed.sha256'
$bl = [System.IO.File]::ReadAllLines($bledger)
Assert ($bl.Count -eq 2 -and $bl[0] -like "intent-installer`t$hi`t*" -and $bl[1] -like "installer`t$hi`t$(Sha $installer)`t*") 'the window ledger holds the installer''s intent, then its pre-hash and post-hash'
Assert ((Verify $installer).Rc -eq 0) 'signtool verify /pa passes on the installer'
PlacePe 'installerB' $installer
$hi2 = Sha $installer
Refused 'window open: a second installer in one window is refused' @($installer) $winEnv 'second installer' $installer
$late = Join-Path $Work 'bundle-closed'
New-Item -ItemType Directory -Force -Path $late | Out-Null
PlacePe 'late' (Join-Path $late 'late.exe')
Refused 'window closed again: the next file in a folder is refused' @((Join-Path $late 'late.exe')) $envFull 'outside the bundle window' (Join-Path $late 'late.exe')

# A window whose ledger already holds an uninstaller intent refuses a second uninstaller.
$uledger = Join-Path $Work 'uninstaller-ledger.tsv'
[System.IO.File]::WriteAllText($uledger, "intent-uninstaller`t$('1' * 64)`t$('0' * 64)`tC:\earlier\uninst.exe`n", [System.Text.Encoding]::ASCII)
Refused 'window open: a second uninstaller in one window is refused' @('-DryRun', $unin) (Merge $winEnv @{ LITEPACK_SIGN_LEDGER = $uledger }) 'second uninstaller' $unin

# 4b. The ledger against the signed list.
$inputsArgs = @('--inputs', $unsignedList, '--inputs', $signableList)
$r = Py (@($verifier, 'reconcile', '--signed', $signed1, '--ledger', "listed=$ledger1") + $inputsArgs)
Assert ($r.Rc -ne 0 -and $r.Out -match 'no ledger for x64' -and $r.Out -notmatch 'surplus') 'reconcile needs both architecture ledgers: a listed-only call fails, the listed ledger itself is fine'
$surplus = Join-Path $Work 'signed-surplus.sha256'
Copy-Item -LiteralPath $signed1 -Destination $surplus
[System.IO.File]::AppendAllText($surplus, "$('f' * 64) *surplus.exe`n", [System.Text.Encoding]::ASCII)
$r = Py (@($verifier, 'reconcile', '--signed', $surplus, '--ledger', "listed=$ledger1") + $inputsArgs)
Assert ($r.Rc -ne 0 -and $r.Out -match 'surplus') 'reconcile fails on a signed hash no ledger line made'
$r = Py (@($verifier, 'reconcile', '--signed', $signedList, '--ledger', "x64=$bledger", '--ledger', "listed=$ledger1") + $inputsArgs + @('--asset', "x64=$installer"))
Assert ($r.Rc -ne 0 -and $r.Out -match '0 uninstaller') 'reconcile fails on a window without an uninstaller'
$r = Py (@($verifier, 'reconcile', '--signed', $signedList, '--ledger', "listed=$ledger1", '--ledger', "x64=$bledger") + $inputsArgs)
Assert ($r.Rc -ne 0 -and $r.Out -match 'release asset') 'reconcile compares the installer with the release asset'

# 5. The azure backend: the pinned tools only, the design's command in a dry run, nothing signed, metadata not printed.
$meta = Join-Path $Work 'metadata.json'
Set-Content -LiteralPath $meta -Value '{"Endpoint":"https://secret-marker-host.invalid","CodeSigningAccountName":"secret-marker-account","CertificateProfileName":"secret-marker-profile"}' -Encoding ascii
$hg = Sha $g
$azure = @('-Backend', 'azure', '-Metadata', $meta, '-DryRun', '-UnsignedList', $unsignedList, '-ToolsList', $toolsList, '-SignedList', $signedList)
$rc = Sign ($azure + @('-SignTool', $signtool, '-Dlib', $dlib, $g))
Assert ($rc -eq 0 -and (Sha $g) -eq $hg) 'azure dry run: exit 0 and the file is untouched'
Assert ($script:last -match [regex]::Escape("sign /fd SHA256 /tr $tsa /td SHA256 /dlib $dlib /dmdf $meta")) 'azure dry run prints the design command'
Assert ($script:last -notmatch 'secret-marker') 'the metadata content is not printed'
Assert ((Sign ($azure + @('-Dlib', $dlib, $g))) -ne 0 -and $script:last -match 'needs -SignTool') 'azure backend without -SignTool: no fallback to the image''s'
Assert ((Sign ($azure + @('-SignTool', $signtool, $g))) -ne 0 -and $script:last -match 'needs -Dlib') 'azure backend without a dlib: refused'
$rogue = Join-Path $Work 'rogue-signtool.exe'
Copy-Item -LiteralPath $signtool -Destination $rogue
Add-Content -LiteralPath $rogue -Value 'x' -Encoding ascii
Assert ((Sign ($azure + @('-SignTool', $rogue, '-Dlib', $dlib, $g))) -ne 0 -and $script:last -match 'not on the tools list') 'azure backend: a signtool that is not on the tools list is refused'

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
function Verifier([string]$folder, [string]$list, [string]$subj, [string[]]$extra = @()) {
    return (Py (@($verifier, $folder, '--signed', $list, '--subject', $subj, '--issuer', 'CN=LitePack Test',
        '--eku', '1.3.6.1.5.5.7.3.3', '--mode', 'selftest', '--signtool', $signtool) + $extra))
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
Assert ($r.Rc -eq 0 -and $r.Out -match '3 PEs and packages checked') 'verifier passes on a signed set inside a zip'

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
Assert ($r.Rc -ne 0 -and $r.Out -match "expected 'CN=Someone Else'") 'verifier fails on a wrong expected subject'
$r = Verifier $good $signedList 'CN=LitePack Test, O=Nobody, C=ZZ'
Assert ($r.Rc -ne 0 -and $r.Out -match 'signed by') 'verifier compares the full DN: a longer expected DN does not match'
$r = Py @($verifier, $good, '--signed', $signedList, '--subject', 'CN=LitePack Test', '--issuer', 'CN=Other CA', '--eku', '1.3.6.1.5.5.7.3.3', '--mode', 'selftest', '--signtool', $signtool)
Assert ($r.Rc -ne 0 -and $r.Out -match 'issued by') 'verifier fails on a wrong issuer'
$r = Py @($verifier, $good, '--signed', $signedList, '--subject', 'CN=LitePack Test', '--issuer', 'CN=LitePack Test', '--eku', '1.2.3.4', '--mode', 'selftest', '--signtool', $signtool)
Assert ($r.Rc -ne 0 -and $r.Out -match "missing \['1\.2\.3\.4'\]") 'verifier fails on a missing EKU (the pinned set is closed)'

# A zip inside the asset is refused unless allow-listed, whatever it holds.
$nestedDir = Join-Path $Work 'assets-nested'
$innerDir = Join-Path $Work 'inner'
Zip $innerDir 'inner.zip' @($u)
Zip $nestedDir $zipName @($a, (Join-Path $innerDir 'inner.zip'))
$r = Verifier $nestedDir $signedList $subject
Assert ($r.Rc -ne 0 -and $r.Out -match 'a nested zip' -and $r.Out -match 'allow-list') 'verifier fails on a nested zip that is not allow-listed'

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

# 6. signtool's output without the dlib's metadata block (fake keys and values; the real ones are never used here).
. (Join-Path $PSScriptRoot 'release-sign-output.ps1')
$fakeDlib = Join-Path $Work 'fake-dlib-output.ps1'
Set-Content -LiteralPath $fakeDlib -Encoding ascii -Value @'
param([int]$Code)
Write-Output 'The following certificate was selected:'
Write-Output '    Issuer: fake issuer'
Write-Output '"Metadata": {'
Write-Output '    "Endpoint": "https://fake-endpoint-value.invalid",'
Write-Output '    "CodeSigningAccountName": "fake-account-value",'
Write-Output '    "Nested": { "x": 1 },'
Write-Output '    "CertificateProfileName": "fake-profile-value"'
Write-Output '}'
Write-Output 'after-block line'
Write-Output '"Endpoint": "https://fake-endpoint-value-2.invalid"'
Write-Output 'Successfully signed: fake.exe'
[Console]::Error.WriteLine('stderr line')
exit $Code
'@
$pwshExe = (Get-Process -Id $PID).Path
foreach ($code in 0, 3) {
    $all = @(Invoke-FilteredSignTool $pwshExe @('-NoProfile', '-File', $fakeDlib, [string]$code) 6>&1)
    $rcGot = $all[-1]
    $text = (@($all | Select-Object -SkipLast 1) | ForEach-Object { "$_" }) -join "`n"
    if ($code -eq 0) {
        Assert ($text -notmatch 'Metadata|Endpoint|CodeSigningAccountName|CertificateProfileName') 'signtool output: no metadata key name is printed'
        Assert ($text -notmatch 'fake-endpoint-value|fake-account-value|fake-profile-value|Nested') 'signtool output: no metadata value is printed, nested braces included'
        Assert ($text -match 'fake issuer' -and $text -match 'after-block line' -and $text -match 'Successfully signed' -and $text -match 'stderr line') 'signtool output: every other line, stderr included, is kept'
        Assert ($rcGot -eq 0) 'signtool output: exit code 0 is kept'
    }
    else {
        Assert ($rcGot -eq 3 -and $text -notmatch 'Endpoint') 'signtool output: a failing exit code is kept and the metadata is still dropped'
    }
}
Assert (@(Remove-SigningMetadata @('a', '"Metadata": {', '"Endpoint": "v"')).Count -eq 1) 'an unterminated metadata block drops the rest of the output'

# 6b. The metadata file's VALUES are redacted from lines that name no key; the "Metadata": / "{" shape; the count.
$metaFile = Join-Path $Work 'fake-metadata.json'
Set-Content -LiteralPath $metaFile -Encoding ascii -Value '{"Endpoint":"https://fake-host.invalid","CodeSigningAccountName":"fake-account-value","CertificateProfileName":"fake-profile-value"}'
Initialize-Redaction $metaFile
$kept = @(Remove-SigningMetadata @(
    'Azure.RequestFailedException: No such host is known. (fake-host.invalid:443)',
    'POST https://FAKE-HOST.INVALID/codesigningaccounts/fake-account-value/certificateprofiles/fake-profile-value/sign',
    'a plain line'))
Assert ($kept.Count -eq 3 -and (($kept -join "`n") -notmatch '(?i)fake-host|fake-account-value|fake-profile-value')) 'redaction: the endpoint host (any case), the account and the profile name are gone from lines that name no key'
Assert ($kept[0] -match '\(<redacted>:443\)' -and $kept[2] -eq 'a plain line') 'redaction: the value becomes <redacted>, other lines are untouched'
$script:Withheld = 0
$shape = @(Remove-SigningMetadata @('a', '"Metadata":', '{', '"CodeSigningAccountName":', '"fake-account-value",', '}', 'b'))
Assert ($shape.Count -eq 2 -and $shape[0] -eq 'a' -and $shape[1] -eq 'b') 'a "Metadata": line with its { on the next line drops the whole block'
Assert ($script:Withheld -eq 5) 'the count of withheld lines is kept (5 for that block)'
$noBlock = @(Remove-SigningMetadata @('"Metadata": null', 'kept'))
Assert ($noBlock.Count -eq 1 -and $noBlock[0] -eq 'kept') 'a "Metadata" line with no block is dropped alone and does not swallow the lines after it'
$all = @(Invoke-FilteredSignTool $pwshExe @('-NoProfile', '-File', $fakeDlib, '0') 6>&1)
Assert ((($all | ForEach-Object { "$_" }) -join "`n") -match 'release-sign: \d+ lines of signtool output withheld') 'signtool output: the number of withheld lines is printed'
Initialize-Redaction $metaFile -Require
Assert ($script:RedactValues.Count -eq 3 -and $script:RedactHosts.Count -eq 1) 'redaction -Require: three values and a host are read from a complete metadata file'
$badMeta = Join-Path $Work 'bad-metadata.json'
Set-Content -LiteralPath $badMeta -Encoding ascii -Value '{"Endpoint":"https://fake-host.invalid","CertificateProfileName":"fake-profile-value"}'
$threw = $false
try { Initialize-Redaction $badMeta -Require } catch { $threw = $true }
Assert $threw 'redaction -Require: a metadata file that lacks a key fails'
Set-Content -LiteralPath $badMeta -Encoding ascii -Value '{"Endpoint":"not a url","CodeSigningAccountName":"fake-account-value","CertificateProfileName":"fake-profile-value"}'
$threw = $false
try { Initialize-Redaction $badMeta -Require } catch { $threw = $true }
Assert $threw 'redaction -Require: an endpoint that is not a URL (no host) fails'
Initialize-Redaction $null

# A block swallowed by a syntax slip must fail the job: the number of checks is a constant.
$expected = 119
if ($script:count -ne $expected) { throw "FAILED: $script:count checks ran, $expected expected" }
Write-Host "release-sign self-test: $script:count checks passed"
exit 0
