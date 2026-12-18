"""Fail the release build unless the packaged app version matches the installer version.

The version string lives inside the PyInstaller PYZ archive, not as plain text in the exe.
Scanning the raw exe previously warned and continued, which shipped 0.1.12 bytes as 0.1.13–0.1.15.
"""

from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path


def _strings(code: types.CodeType, acc: list[str]) -> None:
    for const in code.co_consts:
        if isinstance(const, str):
            acc.append(const)
        elif isinstance(const, tuple):
            for item in const:
                if isinstance(item, str):
                    acc.append(item)
        elif isinstance(const, types.CodeType):
            _strings(const, acc)


def baked_version(exe: Path) -> str:
    from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

    archive = CArchiveReader(str(exe))
    raw = archive.extract("PYZ.pyz")
    scratch = Path(tempfile.mkdtemp(prefix="bandus-ver-")) / "scan.pyz"
    scratch.write_bytes(raw)
    try:
        zarchive = ZlibArchiveReader(str(scratch))
        module = zarchive.extract("src")
    finally:
        scratch.unlink(missing_ok=True)
        scratch.parent.rmdir()
    if not isinstance(module, types.CodeType):
        raise RuntimeError(f"Packaged src module is {type(module).__name__}, expected code")
    found: list[str] = []
    _strings(module, found)
    versions = [item for item in found if item[:1].isdigit() and item.count(".") >= 2]
    if len(versions) != 1:
        raise RuntimeError(f"Expected one version string in src, found {versions}")
    return versions[0]


def main() -> int:
    if len(sys.argv) != 3:
        print("usage: verify_baked_version.py <BandusCollector.exe> <version>", file=sys.stderr)
        return 2
    exe = Path(sys.argv[1])
    expected = sys.argv[2].lstrip("vV")
    if not exe.is_file():
        print(f"exe missing: {exe}", file=sys.stderr)
        return 2
    actual = baked_version(exe)
    if actual != expected:
        print(f"baked version {actual} != requested {expected}", file=sys.stderr)
        return 1
    print(f"baked version {actual} matches {expected}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
