param(
  [switch]$Clean
)

$ErrorActionPreference = "Stop"

# build/windows/build.ps1 -> repo root
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\\..")).Path
Set-Location $repoRoot | Out-Null

$root = (Get-Location).Path
$distDir = Join-Path $root "dist"
$pyiBuildDir = Join-Path $root "build\\banduscollector"
$outDir = Join-Path $distDir "BandusCollector"
$browsersOutDir = Join-Path $outDir "playwright-browsers"

# Cache browsers outside dist (PyInstaller may wipe dist during build)
$cacheDir = Join-Path $root ".cache\\playwright-browsers"

Write-Host "== BandusCollector Windows build =="
Write-Host "root: $root"

if ($Clean) {
  if (Test-Path $distDir) { Remove-Item $distDir -Recurse -Force }
  if (Test-Path $pyiBuildDir) { Remove-Item $pyiBuildDir -Recurse -Force }
}

if (!(Test-Path ".venv")) {
  Write-Host "Creating venv..."
  python -m venv .venv
}

Write-Host "Installing deps..."
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m pip install pyinstaller pillow

Write-Host "Ensuring Playwright Chromium (offline bundle cache)..."
$env:PLAYWRIGHT_BROWSERS_PATH = $cacheDir
& .\.venv\Scripts\python.exe -m playwright install chromium

Write-Host "Building onedir exe..."
& .\.venv\Scripts\pyinstaller.exe -y banduscollector.spec
if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Verifying onedir bundle..."
& .\.venv\Scripts\python.exe (Join-Path $root "build\windows\verify_onedir_bundle.py") $outDir
if ($LASTEXITCODE -ne 0) {
  throw "onedir bundle check failed with exit code $LASTEXITCODE"
}

Write-Host "Copying app icon into dist..."
$iconSrc = "assets\\app_icon.ico"
if (!(Test-Path $iconSrc)) {
  throw "missing app icon: $iconSrc"
}
Copy-Item -Force $iconSrc (Join-Path $outDir "app_icon.ico")

Write-Host "Copying Playwright browsers into dist..."
New-Item -ItemType Directory -Path $browsersOutDir -Force | Out-Null

# robocopy returns non-zero for 'copied files' too; accept 0..7 as success
robocopy $cacheDir $browsersOutDir /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -gt 7) {
  throw "robocopy failed with exit code $LASTEXITCODE"
}

Write-Host "Done."
Write-Host "Output: $outDir"
