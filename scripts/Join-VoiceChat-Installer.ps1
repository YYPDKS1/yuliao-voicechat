<#
.SYNOPSIS
  Merge and verify the split VoiceChat 2.10.0 installer.

.DESCRIPTION
  VoiceChat-Setup-2.10.0.exe is about 3.41 GiB, which exceeds GitHub's 2 GB
  per-release-asset limit. It is published as two parts:
    VoiceChat-Setup-2.10.0.exe.001
    VoiceChat-Setup-2.10.0.exe.002
  Download both parts and this script into the same folder, then run:
    powershell -ExecutionPolicy Bypass -File .\Join-VoiceChat-Installer.ps1
  The script merges the parts, verifies size and SHA-256, and writes
  VoiceChat-Setup-2.10.0.exe next to the parts.

.PARAMETER Directory
  Folder containing the parts. Defaults to the folder containing this script,
  or the current directory when the script is piped into Invoke-Expression.

.PARAMETER Force
  Overwrite an existing VoiceChat-Setup-2.10.0.exe.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\Join-VoiceChat-Installer.ps1
#>
[CmdletBinding()]
param(
    [string]$Directory,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$baseName = 'VoiceChat-Setup-2.10.0.exe'
$partCount = 2
$expectedHash = '9F158F29910B99B62FB8C5B67F0C9A6BBC8D2327578C195B819D08224C8D1D46'
$expectedSize = 3660338498

if ([string]::IsNullOrWhiteSpace($Directory)) {
    if ($PSScriptRoot) {
        $Directory = $PSScriptRoot
    } else {
        $Directory = (Get-Location).Path
    }
}
$Directory = [System.IO.Path]::GetFullPath($Directory)

$parts = @()
for ($i = 1; $i -le $partCount; $i++) {
    $name = '{0}.{1:D3}' -f $baseName, $i
    $path = Join-Path $Directory $name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing part: $path`nDownload all parts from the GitHub Release and put them in the same folder as this script."
    }
    $parts += $path
}

$output = Join-Path $Directory $baseName
if ((Test-Path -LiteralPath $output) -and -not $Force) {
    throw "Output already exists: $output`nRe-run with -Force to overwrite it."
}
$temp = "$output.partial"
if (Test-Path -LiteralPath $temp) {
    Remove-Item -LiteralPath $temp -Force
}

Write-Host "Merging $partCount parts..."
try {
    $outStream = [System.IO.File]::Open($temp, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    try {
        foreach ($part in $parts) {
            $inStream = [System.IO.File]::OpenRead($part)
            try {
                $inStream.CopyTo($outStream, 4MB)
            } finally {
                $inStream.Dispose()
            }
        }
    } finally {
        $outStream.Dispose()
    }

    $actualSize = (Get-Item -LiteralPath $temp).Length
    if ($actualSize -ne $expectedSize) {
        throw "Size mismatch: got $actualSize bytes, expected $expectedSize bytes."
    }

    Write-Host 'Verifying SHA-256 (this may take a moment)...'
    $actualHash = (Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash.ToUpperInvariant()
    if ($actualHash -ne $expectedHash) {
        throw "SHA-256 mismatch:`n  got      $actualHash`n  expected $expectedHash"
    }

    Move-Item -LiteralPath $temp -Destination $output -Force
} catch {
    Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
    throw
}

$result = Get-Item -LiteralPath $output
Write-Host 'OK: installer merged and verified.' -ForegroundColor Green
Write-Host "  File: $($result.FullName)"
Write-Host "  Size: $($result.Length) bytes"
Write-Host "  SHA-256: $expectedHash"
Write-Host 'Double-click the installer to start. If SmartScreen appears, choose More info -> Run anyway.'
