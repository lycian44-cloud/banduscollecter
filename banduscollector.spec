from __future__ import annotations

# PyInstaller spec for Windows onedir build (PyQt6 + Playwright).
#
# Build:
#   pyinstaller -y banduscollector.spec
#
# Output:
#   dist/BandusCollector/BandusCollector.exe
#   dist/BandusCollector/playwright-browsers/   (copied by build script)

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


# NOTE: PyInstaller exec() may not define __file__ for spec in some environments.
# Build scripts run from repo root, so use cwd as the project root.
ROOT = Path.cwd().resolve()

hiddenimports = [
    # dotenv loads at runtime
    "dotenv",
    "src.minigames",
    "src.minigames.tactics",
    "src.minigames.tactics.widget",
    "src.qna",
    "src.qna.dialog",
    "cryptography",
]

ICON_PATH = ROOT / "assets" / "app_icon.ico"
if not ICON_PATH.is_file():
    raise SystemExit(f"missing app icon: {ICON_PATH}")

datas = [(str(ICON_PATH), ".")]
datas += collect_data_files("playwright", include_py_files=False)

block_cipher = None

a = Analysis(
    ["src/ui_app.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# exclude_binaries keeps this a real onedir build. Packing binaries into the
# exe makes the bootloader extract to %TEMP%\_MEI* on every launch, and an
# in-app update can then start the new exe against that deleted folder.
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BandusCollector",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON_PATH),
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BandusCollector",
)

