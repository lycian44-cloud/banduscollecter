from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path


DEFAULT_GITHUB_REPO = "lycian44-cloud/banduscollecter"
SETUP_ASSET_RE = re.compile(r"^BandusCollector-Setup-win-x64-.+\.exe$", re.IGNORECASE)


@dataclass(frozen=True)
class ReleaseInfo:
    tag: str
    version: str
    name: str
    body: str
    html_url: str
    setup_name: str
    setup_url: str
    setup_size: int
    setup_api_url: str = ""


def _normalize_version(value: str) -> tuple[int, ...]:
    raw = (value or "").strip().lstrip("vV")
    parts = re.findall(r"\d+", raw)
    if not parts:
        return (0,)
    return tuple(int(p) for p in parts)


def is_newer(candidate: str, current: str) -> bool:
    return _normalize_version(candidate) > _normalize_version(current)


def github_repo() -> str:
    return (os.getenv("UPDATE_GITHUB_REPO") or DEFAULT_GITHUB_REPO).strip() or DEFAULT_GITHUB_REPO


def _github_token() -> str:
    # Prefer update-specific token, then common GH tokens.
    for key in ("UPDATE_GITHUB_TOKEN", "GITHUB_TOKEN", "GH_TOKEN"):
        value = (os.getenv(key) or "").strip()
        if value:
            return value
    return ""


def _github_headers(*, for_download: bool = False) -> dict[str, str]:
    headers = {
        "User-Agent": "BandusCollector-Updater",
        "Accept": "application/octet-stream" if for_download else "application/vnd.github+json",
    }
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _http_error_hint(exc: urllib.error.HTTPError, owner_repo: str) -> str:
    if exc.code in {401, 403, 404}:
        return (
            f"GitHub Release에 접근하지 못했습니다(HTTP {exc.code}). "
            f"저장소가 Private이면 브라우저/앱 모두 권한 없이는 설치파일이 404로 보입니다. "
            f"해결: 1) 저장소를 Public으로 변경하거나, "
            f"2) `.env`에 UPDATE_GITHUB_TOKEN(Release 읽기 권한)을 설정하세요. "
            f"repo={owner_repo}"
        )
    return f"GitHub 요청 실패(HTTP {exc.code}): {owner_repo}"


def fetch_latest_release(repo: str | None = None, *, timeout: float = 20.0) -> ReleaseInfo:
    owner_repo = repo or github_repo()
    api = f"https://api.github.com/repos/{owner_repo}/releases/latest"
    req = urllib.request.Request(api, headers=_github_headers(for_download=False))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_http_error_hint(exc, owner_repo)) from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"GitHub Release 조회 실패: {exc}") from exc

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise RuntimeError("최신 Release 태그를 찾지 못했습니다.")

    assets = data.get("assets") or []
    setup = None
    for asset in assets:
        name = str(asset.get("name") or "")
        if SETUP_ASSET_RE.match(name):
            setup = asset
            break
    if setup is None:
        raise RuntimeError(
            "최신 Release에 설치 파일(BandusCollector-Setup-win-x64-*.exe)이 없습니다. "
            f"페이지: {data.get('html_url') or ''}"
        )

    return ReleaseInfo(
        tag=tag,
        version=tag.lstrip("vV"),
        name=str(data.get("name") or tag),
        body=str(data.get("body") or ""),
        html_url=str(data.get("html_url") or ""),
        setup_name=str(setup.get("name") or ""),
        setup_url=str(setup.get("browser_download_url") or ""),
        setup_size=int(setup.get("size") or 0),
        setup_api_url=str(setup.get("url") or ""),
    )


def download_file(url: str, dest: Path, *, timeout: float = 600.0, on_progress=None, api_asset_url: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    # For private repos, asset API URL + Authorization is more reliable than browser_download_url.
    download_url = api_asset_url or url
    req = urllib.request.Request(download_url, headers=_github_headers(for_download=True))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(_http_error_hint(exc, github_repo())) from exc
    return dest


def download_setup(release: ReleaseInfo, *, download_dir: Path | None = None, on_progress=None) -> Path:
    target_dir = download_dir or Path(tempfile.gettempdir()) / "BandusCollectorUpdates"
    dest = target_dir / release.setup_name
    return download_file(
        release.setup_url,
        dest,
        on_progress=on_progress,
        api_asset_url=release.setup_api_url,
    )


def _stable_setup_copy(setup_path: Path) -> Path:
    """Copy installer under %LOCALAPPDATA%\\BandusCollector\\updates for a stable path."""
    import shutil

    path = Path(setup_path).resolve()
    base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "BandusCollector" / "updates"
    base.mkdir(parents=True, exist_ok=True)
    dest = base / path.name
    try:
        if path != dest:
            shutil.copy2(path, dest)
        return dest
    except OSError:
        return path


def mark_independent_frozen_launch() -> None:
    """Tell a later PyInstaller bootloader to ignore inherited _MEI state.

    The frozen app starts the installer and then exits. The installer inherits
    this process environment and launches the newly installed exe. Without a
    reset, that exe reuses the previous ``%TEMP%\\_MEI*`` folder after it has
    already been deleted, and Windows reports that python312.dll is missing.
    """
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


def launch_setup_and_exit(setup_path: Path, *, delay_seconds: int = 0) -> None:
    """Start the installer, then the caller should quit the app.

    Prefer immediate ShellExecute/os.startfile. The Inno installer uses
    CloseApplications, so a delayed PowerShell helper is unnecessary and was
    unreliable (app quit with no installer UI).
    """
    path = Path(setup_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    launch_path = _stable_setup_copy(path)
    mark_independent_frozen_launch()

    launched = False
    if os.name == "nt":
        try:
            import ctypes

            # > 32 means success for ShellExecuteW
            rc = int(
                ctypes.windll.shell32.ShellExecuteW(
                    None,
                    "open",
                    str(launch_path),
                    None,
                    str(launch_path.parent),
                    1,
                )
            )
            launched = rc > 32
        except Exception:
            launched = False

    if not launched:
        try:
            os.startfile(str(launch_path))  # type: ignore[attr-defined]
            launched = True
        except Exception:
            launched = False

    if not launched:
        # Last resort: break away from any job object and run via cmd.
        wait = max(1, int(delay_seconds) or 1)
        bat = launch_path.parent / "_run_update.cmd"
        bat.write_text(
            "@echo off\r\n"
            f"timeout /t {wait} /nobreak >nul\r\n"
            f'start "" "{launch_path}"\r\n',
            encoding="utf-8",
        )
        creationflags = 0x00000008 | 0x00000200 | 0x01000000  # DETACHED|NEW_GROUP|BREAKAWAY
        subprocess.Popen(
            ["cmd.exe", "/c", str(bat)],
            cwd=str(launch_path.parent),
            close_fds=False,
            creationflags=creationflags,
        )


def open_setup_folder(setup_path: Path) -> None:
    path = Path(setup_path).resolve()
    folder = path.parent if path.exists() else path.parent
    try:
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(str(folder))  # type: ignore[attr-defined]
    except Exception:
        os.startfile(str(folder))  # type: ignore[attr-defined]


def check_for_update(current_version: str, repo: str | None = None) -> ReleaseInfo | None:
    release = fetch_latest_release(repo=repo)
    if is_newer(release.version, current_version):
        return release
    return None


def open_release_page(release: ReleaseInfo | None = None) -> None:
    url = (release.html_url if release else "") or f"https://github.com/{github_repo()}/releases/latest"
    try:
        os.startfile(url)  # type: ignore[attr-defined]
    except Exception:
        subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)
