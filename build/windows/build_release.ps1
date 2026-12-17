param(
  [string]$Version = "0.1.10"
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

Write-Host "==> Version: $Version"
Write-Host "==> PyInstaller build"
python -m PyInstaller -y banduscollector.spec

$distApp = Join-Path $Root "dist\BandusCollector"
$browsersSrc = Join-Path $Root ".cache\playwright-browsers"
$browsersDst = Join-Path $distApp "playwright-browsers"
if (Test-Path $browsersSrc) {
  Write-Host "==> Copy playwright browsers"
  if (Test-Path $browsersDst) { Remove-Item $browsersDst -Recurse -Force }
  Copy-Item $browsersSrc $browsersDst -Recurse -Force
} else {
  Write-Warning "Local playwright browsers not found at $browsersSrc"
}

$iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) {
  $iscc = "C:\Program Files\Inno Setup 6\ISCC.exe"
}
if (-not (Test-Path $iscc)) {
  throw "ISCC.exe not found. Install Inno Setup 6 first."
}

Write-Host "==> Inno Setup"
& $iscc "/DAppVersion=$Version" (Join-Path $Root "build\windows\installer.iss")

$setup = Join-Path $Root "artifacts\BandusCollector-Setup-win-x64-$Version.exe"
if (-not (Test-Path $setup)) {
  throw "Setup not found: $setup"
}
Write-Host "==> Done: $setup"
