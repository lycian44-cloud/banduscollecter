from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "build" / "windows" / "installer.iss"


class TestInstallerUpgrade(unittest.TestCase):
    def test_setup_removes_previous_install_before_copying_files(self) -> None:
        text = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("function PrepareToInstall", text)
        self.assertIn("CloseRunningApp()", text)
        self.assertIn("/VERYSILENT /NORESTART /SUPPRESSMSGBOXES _?=", text)
        self.assertIn("ewWaitUntilTerminated", text)
        self.assertIn("ResultCode <> 0", text)
        self.assertIn("WaitForPreviousUninstall()", text)
        prepare = text.split("function PrepareToInstall", 1)[1]
        self.assertLess(prepare.find("CloseRunningApp()"), prepare.find("UninstallPreviousVersion()"))

    def test_postinstall_launch_resets_pyinstaller_environment(self) -> None:
        text = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("PYINSTALLER_RESET_ENVIRONMENT=1", text)
        self.assertIn("{app}\\{#AppExeName}", text)


if __name__ == "__main__":
    unittest.main()
