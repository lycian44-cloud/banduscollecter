param(
  [string]$AppName = "BandusCollector"
)

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path
Set-Location $repoRoot | Out-Null

$distDir = Join-Path (Get-Location).Path "dist\\$AppName"
if (!(Test-Path $distDir)) {
  throw "dist not found: $distDir (run build\\windows\\build.ps1 first)"
}

$artifactsDir = Join-Path (Get-Location).Path "artifacts"
New-Item -ItemType Directory -Path $artifactsDir -Force | Out-Null

$zipPath = Join-Path $artifactsDir "$AppName-win-x64.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

Write-Host "Zipping: $distDir -> $zipPath"
Compress-Archive -Path (Join-Path $distDir "*") -DestinationPath $zipPath -Force

# Optional: bundle vcredist if present next to installer.iss
$vcredist = Join-Path $PSScriptRoot "vcredist_x64.exe"
if (Test-Path $vcredist) {
  $vzip = Join-Path $artifactsDir "vcredist_x64.zip"
  if (Test-Path $vzip) { Remove-Item $vzip -Force }
  Write-Host "Zipping: $vcredist -> $vzip"
  Compress-Archive -Path $vcredist -DestinationPath $vzip -Force
}

Write-Host "Done."
Write-Host "Artifact: $zipPath"
