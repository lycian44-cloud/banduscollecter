from __future__ import annotations

import os
import sys
from pathlib import Path


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _exe_dir() -> Path:
    """Return the directory that contains bundled assets.

    - onedir: prefer the folder containing sys.executable (next to playwright-browsers)
    - onefile: fall back to sys._MEIPASS if present
    """
    try:
        exe_dir = Path(sys.executable).resolve().parent
        # If onedir bundle contains browsers next to the exe, always prefer it.
        if (exe_dir / "playwright-browsers").exists():
            return exe_dir
    except OSError:
        exe_dir = None

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            meipass_dir = Path(meipass).resolve()
            if (meipass_dir / "playwright-browsers").exists():
                return meipass_dir
            return meipass_dir
        except OSError:
            pass

    if exe_dir is not None:
        return exe_dir
    return Path.cwd()


def _default_app_data_dir(app_name: str = "BandusCollector") -> Path:
    # Prefer LOCALAPPDATA (non-roaming; better for large browser binaries / outputs)
    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or str(Path.home())
    return (Path(base) / app_name).resolve()


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def apply_runtime_env() -> None:
    """Set environment variables for packaged / local runtime.

    - Packaged: keep outputs out of Program Files; use bundled Playwright browsers.
    - Local/dev: if browsers exist under ``.cache/playwright-browsers``, point Playwright there
      so login/collect works without a second ``playwright install`` into %LOCALAPPDATA%.
    """
    if not _is_frozen():
        if not (os.getenv("PLAYWRIGHT_BROWSERS_PATH") or "").strip():
            local_browsers = _repo_root() / ".cache" / "playwright-browsers"
            chrome = local_browsers / "chromium-1217" / "chrome-win64" / "chrome.exe"
            # Also accept any chromium-* folder that already has chrome.exe.
            if chrome.exists() or any(local_browsers.glob("chromium-*/chrome-win64/chrome.exe")):
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(local_browsers.resolve())
        return

    exe_dir = _exe_dir()
    data_dir = _default_app_data_dir()

    # Config path base: used to resolve .env/output defaults in src/config.py.
    os.environ.setdefault("BANDUS_PROJECT_ROOT", str(data_dir))

    # Ensure default output paths exist early (best-effort).
    try:
        (data_dir / "output").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    # Playwright offline browsers location (we bundle it into dist/<App>/playwright-browsers).
    browsers_dir = exe_dir / "playwright-browsers"
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers_dir))

