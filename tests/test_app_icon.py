from __future__ import annotations

import unittest
from pathlib import Path

from src.app_icon import find_app_icon

ROOT = Path(__file__).resolve().parents[1]
ICON = ROOT / "assets" / "app_icon.ico"
INSTALLER = ROOT / "build" / "windows" / "installer.iss"
RELEASE = ROOT / "build" / "windows" / "build_release.ps1"
SPEC = ROOT / "banduscollector.spec"


class TestAppIconPackaging(unittest.TestCase):
    def test_icon_file_has_windows_sizes(self) -> None:
        self.assertTrue(ICON.is_file(), "assets/app_icon.ico must be tracked")
        data = ICON.read_bytes()
        self.assertGreater(len(data), 1000)
        self.assertEqual(data[:4], b"\x00\x00\x01\x00")
        count = int.from_bytes(data[4:6], "little")
        self.assertGreaterEqual(count, 6)
        sizes = set()
        for index in range(count):
            entry = 6 + index * 16
            width = data[entry] or 256
            height = data[entry + 1] or 256
            sizes.add((width, height))
        for size in ((16, 16), (32, 32), (48, 48), (256, 256)):
            self.assertIn(size, sizes)

    def test_find_app_icon_uses_repo_asset(self) -> None:
        found = find_app_icon()
        self.assertIsNotNone(found)
        self.assertEqual(found, ICON.resolve())

    def test_installer_shortcuts_use_exe_icon(self) -> None:
        text = INSTALLER.read_text(encoding="utf-8")
        self.assertIn('IconFilename: "{app}\\{#AppExeName}"', text)
        self.assertNotIn('IconFilename: "{app}\\app_icon.ico"', text)
        self.assertIn("SetupIconFile=..\\..\\assets\\app_icon.ico", text)

    def test_release_build_requires_and_copies_icon(self) -> None:
        text = RELEASE.read_text(encoding="utf-8")
        self.assertIn("assets\\app_icon.ico", text)
        self.assertIn("Copy-Item -Force $iconSrc $iconDst", text)
        self.assertIn("App icon missing", text)

    def test_pyinstaller_spec_requires_icon(self) -> None:
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("missing app icon", text)
        self.assertIn("icon=str(ICON_PATH)", text)

    def test_pyinstaller_spec_is_real_onedir(self) -> None:
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("exclude_binaries=True", text)
        exe_block = text.split("exe = EXE(", 1)[1].split("coll = COLLECT(", 1)[0]
        self.assertIn("exclude_binaries=True", exe_block)
        self.assertNotIn("a.binaries", exe_block)
        self.assertNotIn("a.datas", exe_block)
