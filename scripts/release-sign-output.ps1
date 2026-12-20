#requires -Version 7.2
# Dot-sourced by release-sign.ps1 and release-sign-selftest.ps1: runs signtool with its output filtered.
#
# The Artifact Signing dlib prints the content of its metadata file (the endpoint, the account name and the
# certificate profile name, with their values) on every signature. They are secrets of the signing environment, and
# the build's logs are uploaded as artifacts, so none of that may reach the output. The filter
#   - drops a block that starts at a line containing "Metadata" (quoted), up to its closing brace; when that line ends
#     after the colon (the "{" is on the next line) it drops lines up to and including the one with the "{" and then the
#     block,
#   - drops every line that names one of the three keys,
#   - replaces, in every other line, the metadata file's VALUES (the endpoint URL, the account name, the profile name:
#     case-sensitive) and the endpoint's host (case-insensitive) with <redacted>, so a stack trace, a request URL or a
#     "no such host" message does not carry them (Initialize-Redaction reads them from the metadata file),
#   - counts what it dropped and prints the count, and keeps every other line and signtool's exit code.

$script:MetadataKeys = '(?i)Endpoint|CodeSigningAccountName|CertificateProfileName'
$script:RedactValues = @()
$script:RedactHosts = @()
$script:Withheld = 0

# Reads the values to redact from the metadata file (never printed). A missing file or key leaves nothing to redact.
# With -Require (the azure backend) it throws unless the three values and the endpoint host were all read: a metadata
# file that lacks a key, or an endpoint that is not a URL, must not leave the output unredacted.
function Initialize-Redaction([string]$metadataPath, [switch]$Require) {
    $script:RedactValues = @()
    $script:RedactHosts = @()
    $script:Withheld = 0
    if (-not $metadataPath -or -not (Test-Path -LiteralPath $metadataPath -PathType Leaf)) {
        if ($Require) { throw 'release-sign: no metadata file to take the values to redact from' }
        return
    }
    $m = [System.IO.File]::ReadAllText($metadataPath) | ConvertFrom-Json
    $values = @()
    foreach ($k in 'Endpoint', 'CodeSigningAccountName', 'CertificateProfileName') {
        $p = $m.PSObject.Properties[$k]
        if ($p -and $p.Value) { $values += [string]$p.Value }
    }
    # Longest first, so a value that contains another is replaced whole.
    $script:RedactValues = @($values | Sort-Object -Property Length -Descending | Select-Object -Unique)
    $ep = $m.PSObject.Properties['Endpoint']
    if ($ep -and $ep.Value) {
        try {
            $h = ([System.Uri][string]$ep.Value).Host
            if ($h) { $script:RedactHosts = @($h) }
        }
        catch { }
    }
    if ($Require -and ($values.Count -ne 3 -or $script:RedactHosts.Count -ne 1)) {
        $script:RedactValues = @()
        $script:RedactHosts = @()
        throw "release-sign: the metadata file gave $($values.Count) of 3 values and $($script:RedactHosts.Count) of 1 host to redact"
    }
}

function Protect-SigningValues([string]$line) {
    foreach ($v in $script:RedactValues) { $line = $line.Replace($v, '<redacted>') }
    foreach ($h in $script:RedactHosts) { $line = [regex]::Replace($line, [regex]::Escape($h), '<redacted>', 'IgnoreCase') }
    return $line
}

function Remove-SigningMetadata([string[]]$lines) {
    $depth = 0
    $pending = $false
    foreach ($line in $lines) {
        if ($pending) {
            $script:Withheld++
            if ($line -match '\{') {
                $pending = $false
                $depth = ([regex]::Matches($line, '\{')).Count - ([regex]::Matches($line, '\}')).Count
            }
            continue
        }
        if ($depth -gt 0) {
            $script:Withheld++
            $depth += ([regex]::Matches($line, '\{')).Count - ([regex]::Matches($line, '\}')).Count
            continue
        }
        if ($line -match '"Metadata"') {
            $script:Withheld++
            if ($line -match '"Metadata"\s*:\s*$') { $pending = $true }
            else { $depth = ([regex]::Matches($line, '\{')).Count - ([regex]::Matches($line, '\}')).Count }
            continue
        }
        if ($line -match $script:MetadataKeys) { $script:Withheld++; continue }
        Protect-SigningValues $line
    }
}

# Runs the program, writes its output (stdout and stderr) without the metadata block, returns its exit code.
function Invoke-FilteredSignTool([string]$exe, [string[]]$argv) {
    $raw = @(& $exe @argv 2>&1 | ForEach-Object { "$_" })
    $rc = $LASTEXITCODE
    $before = $script:Withheld
    foreach ($l in @(Remove-SigningMetadata ($raw -split "`r?`n"))) { Write-Host $l }
    Write-Host "release-sign: $($script:Withheld - $before) lines of signtool output withheld"
    return $rc
}
