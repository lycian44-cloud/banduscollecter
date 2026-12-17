param(
  [string]$AppVersion = "0.1.1"
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path
Set-Location $repoRoot | Out-Null

$iss = Join-Path $PSScriptRoot "installer.iss"
if (!(Test-Path $iss)) { throw "missing Inno Setup script: $iss" }

$distExe = Join-Path (Get-Location).Path "dist\\BandusCollector\\BandusCollector.exe"
if (!(Test-Path $distExe)) {
  throw "missing dist exe: $distExe (run build\\windows\\build.ps1 first)"
}

function Find-ISCC {
  $paths = @()
  $pf86 = [Environment]::GetFolderPath("ProgramFilesX86")
  $pf = [Environment]::GetFolderPath("ProgramFiles")
  if ($pf86) { $paths += (Join-Path (Join-Path $pf86 "Inno Setup 6") "ISCC.exe") }
  if ($pf) { $paths += (Join-Path (Join-Path $pf "Inno Setup 6") "ISCC.exe") }

  $existing = $paths | Where-Object { $_ -and (Test-Path $_ -PathType Leaf) }
  if ($existing.Count -gt 0) { return $existing[0] }

  $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }

  return $null
}

$iscc = Find-ISCC
if (!$iscc -or $iscc -eq "C") {
  $fallback = "C:\\Program Files (x86)\\Inno Setup 6\\ISCC.exe"
  if (Test-Path $fallback -PathType Leaf) {
    $iscc = $fallback
  } else {
    throw "ISCC.exe not found. Install Inno Setup 6, or add ISCC.exe to PATH."
  }
}

$artifactsDir = Join-Path (Get-Location).Path "artifacts"
New-Item -ItemType Directory -Path $artifactsDir -Force | Out-Null

Write-Host "Building installer with ISCC..."
& "$iscc" "$iss" "/DAppVersion=$AppVersion"

Write-Host "Done."
Write-Host "Artifacts dir: $artifactsDir"

Write-Host "Installer output is under: artifacts\\"

