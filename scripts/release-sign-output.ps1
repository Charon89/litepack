# Dot-sourced by release-sign.ps1 and release-sign-selftest.ps1: runs signtool with its output filtered.
#
# The Artifact Signing dlib prints the content of its metadata file (the endpoint, the account name and the
# certificate profile name, with their values) on every signature. They are secrets of the signing environment, and
# the build's logs are uploaded as artifacts, so none of that may reach the output. The filter drops
#   - a block that starts at a line containing "Metadata" (quoted), up to its closing brace, and
#   - every line that names one of the three keys,
# and keeps every other line and signtool's exit code.

$script:MetadataKeys = '(?i)Endpoint|CodeSigningAccountName|CertificateProfileName'

function Remove-SigningMetadata([string[]]$lines) {
    $depth = 0
    foreach ($line in $lines) {
        if ($depth -gt 0) {
            $depth += ([regex]::Matches($line, '\{')).Count - ([regex]::Matches($line, '\}')).Count
            continue
        }
        if ($line -match '"Metadata"') {
            $depth = ([regex]::Matches($line, '\{')).Count - ([regex]::Matches($line, '\}')).Count
            continue
        }
        if ($line -match $script:MetadataKeys) { continue }
        $line
    }
}

# Runs the program, writes its output (stdout and stderr) without the metadata block, returns its exit code.
function Invoke-FilteredSignTool([string]$exe, [string[]]$argv) {
    $raw = @(& $exe @argv 2>&1 | ForEach-Object { "$_" })
    $rc = $LASTEXITCODE
    foreach ($l in @(Remove-SigningMetadata ($raw -split "`r?`n"))) { Write-Host $l }
    return $rc
}
