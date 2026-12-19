from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "build" / "windows" / "verify_onedir_bundle.py"
RELEASE = ROOT / "build" / "windows" / "build_release.ps1"
BUILD = ROOT / "build" / "windows" / "build.ps1"


def _load_verify():
    spec = importlib.util.spec_from_file_location("verify_onedir_bundle", VERIFY)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify_onedir_bundle


class TestOnedirBundleCheck(unittest.TestCase):
    def test_build_scripts_require_onedir_check(self) -> None:
        release = RELEASE.read_text(encoding="utf-8")
        build = BUILD.read_text(encoding="utf-8")
        self.assertIn("verify_onedir_bundle.py", release)
        self.assertIn("verify_onedir_bundle.py", build)
        self.assertTrue(VERIFY.is_file())

    def test_missing_internal_dll_fails(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            dist = Path(raw)
            (dist / "BandusCollector.exe").write_bytes(b"exe")
            with self.assertRaises(RuntimeError) as ctx:
                _load_verify()(dist)
            self.assertIn("python312.dll", str(ctx.exception))

    def test_packed_python_dll_inside_exe_fails(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            dist = Path(raw)
            (dist / "BandusCollector.exe").write_bytes(b"exe")
            internal = dist / "_internal"
            internal.mkdir()
            (internal / "python312.dll").write_bytes(b"dll")

            archive = mock.Mock()
            archive.options = ["pyi-contents-directory _internal"]
            archive.toc = {"python312.dll": object()}
            with mock.patch(
                "PyInstaller.archive.readers.CArchiveReader",
                return_value=archive,
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    _load_verify()(dist)
            self.assertIn("packed inside the exe", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
