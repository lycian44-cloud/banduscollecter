param(
  [string]$Version = "0.1.22"
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

function Assert-LastExitCode([string]$Step) {
  if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    throw "$Step failed with exit code $LASTEXITCODE"
  }
}

# Prefer project venv (PyInstaller lives there). System python may lack it.
$python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  $python = (Get-Command python -ErrorAction Stop).Source
}
Write-Host "==> Version: $Version"
Write-Host "==> Python: $python"
& $python -c "import PyInstaller,sys; print('PyInstaller', PyInstaller.__version__, 'Python', sys.version)"
Assert-LastExitCode "PyInstaller import check"

$iconSrc = Join-Path $Root "assets\app_icon.ico"
if (-not (Test-Path $iconSrc)) {
  throw "App icon missing: $iconSrc"
}

Write-Host "==> PyInstaller build"
& $python -m PyInstaller -y banduscollector.spec
Assert-LastExitCode "PyInstaller"

$distApp = Join-Path $Root "dist\BandusCollector"
$distExe = Join-Path $distApp "BandusCollector.exe"
if (-not (Test-Path $distExe)) {
  throw "Dist exe missing after build: $distExe"
}

$iconDst = Join-Path $distApp "app_icon.ico"
Copy-Item -Force $iconSrc $iconDst
if (-not (Test-Path $iconDst)) {
  throw "Failed to copy app icon into dist: $iconDst"
}

# The app version is inside the PyInstaller archive. Fail if it is not the release version.
Write-Host "==> Verify baked app version"
& $python (Join-Path $Root "build\windows\verify_baked_version.py") $distExe $Version
Assert-LastExitCode "baked version check"

Write-Host "==> Verify onedir bundle"
& $python (Join-Path $Root "build\windows\verify_onedir_bundle.py") $distApp
Assert-LastExitCode "onedir bundle check"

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
Assert-LastExitCode "Inno Setup"

$setup = Join-Path $Root "artifacts\BandusCollector-Setup-win-x64-$Version.exe"
if (-not (Test-Path $setup)) {
  throw "Setup not found: $setup"
}
Write-Host "==> Done: $setup"
