"""Fail the release build unless the PyInstaller output is a real onedir bundle.

The previous spec packed python312.dll into BandusCollector.exe. The bootloader
then extracted that DLL to %TEMP%\\_MEI* on every launch. After an in-app update
the new process could look in the deleted folder and show:
Failed to load Python DLL '...\\_MEI...\\python312.dll'.
"""

from __future__ import annotations

import sys
from pathlib import Path


def verify_onedir_bundle(dist_dir: Path) -> None:
    exe = dist_dir / "BandusCollector.exe"
    dll = dist_dir / "_internal" / "python312.dll"
    if not exe.is_file():
        raise RuntimeError(f"missing onedir exe: {exe}")
    if not dll.is_file():
        raise RuntimeError(f"missing onedir python DLL: {dll}")

    from PyInstaller.archive.readers import CArchiveReader

    archive = CArchiveReader(str(exe))
    options = [str(item) for item in (archive.options or [])]
    if not any(item.startswith("pyi-contents-directory") for item in options):
        raise RuntimeError(f"exe is not an onedir build: options={options}")

    packed = [
        name
        for name in archive.toc
        if str(name).replace("\\", "/").lower().endswith("python312.dll")
    ]
    if packed:
        raise RuntimeError(
            "python312.dll is packed inside the exe; rebuild with exclude_binaries=True"
        )


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_onedir_bundle.py <dist/BandusCollector>", file=sys.stderr)
        return 2
    dist_dir = Path(sys.argv[1])
    try:
        verify_onedir_bundle(dist_dir)
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        return 1
    print(f"onedir bundle ok: {dist_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
