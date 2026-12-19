from __future__ import annotations

import sys
from pathlib import Path


def icon_candidates() -> list[Path]:
    """Return icon paths in lookup order for packaged and source runs."""
    candidates: list[Path] = []
    try:
        candidates.append(Path(sys.executable).resolve().parent / "app_icon.ico")
    except OSError:
        pass

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            candidates.append(Path(meipass).resolve() / "app_icon.ico")
        except OSError:
            pass

    repo_root = Path(__file__).resolve().parents[1]
    candidates.append(repo_root / "assets" / "app_icon.ico")
    candidates.append(Path.cwd() / "assets" / "app_icon.ico")
    return candidates


def find_app_icon() -> Path | None:
    seen: set[Path] = set()
    for path in icon_candidates():
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_file():
            return resolved
    return None
