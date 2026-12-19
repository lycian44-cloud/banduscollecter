from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from src.updater import launch_setup_and_exit, mark_independent_frozen_launch


class TestUpdaterLaunch(unittest.TestCase):
    def test_mark_independent_frozen_launch_sets_reset_flag(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PYINSTALLER_RESET_ENVIRONMENT", None)
            mark_independent_frozen_launch()
            self.assertEqual(os.environ.get("PYINSTALLER_RESET_ENVIRONMENT"), "1")

    def test_launch_setup_marks_reset_before_starting_installer(self) -> None:
        setup = Path(__file__).resolve()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PYINSTALLER_RESET_ENVIRONMENT", None)
            with mock.patch("src.updater._stable_setup_copy", return_value=setup):
                with mock.patch("src.updater.os.startfile", create=True):
                    with mock.patch("src.updater.subprocess.Popen"):
                        launch_setup_and_exit(setup)
            self.assertEqual(os.environ.get("PYINSTALLER_RESET_ENVIRONMENT"), "1")


if __name__ == "__main__":
    unittest.main()
