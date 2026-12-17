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


def fetch_latest_release(repo: str | None = None, *, timeout: float = 20.0) -> ReleaseInfo:
    owner_repo = repo or github_repo()
    api = f"https://api.github.com/repos/{owner_repo}/releases/latest"
    req = urllib.request.Request(
        api,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "BandusCollector-Updater",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub Release 조회 실패(HTTP {exc.code}): {owner_repo}") from exc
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
    )


def download_file(url: str, dest: Path, *, timeout: float = 120.0, on_progress=None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BandusCollector-Updater",
            "Accept": "application/octet-stream",
        },
    )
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
    return dest


def download_setup(release: ReleaseInfo, *, download_dir: Path | None = None, on_progress=None) -> Path:
    target_dir = download_dir or Path(tempfile.gettempdir()) / "BandusCollectorUpdates"
    dest = target_dir / release.setup_name
    return download_file(release.setup_url, dest, on_progress=on_progress)


def launch_setup_and_exit(setup_path: Path) -> None:
    """Run the downloaded installer, then ask the current process to exit."""
    path = Path(setup_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))
    # Interactive installer so the user can confirm upgrade.
    subprocess.Popen([str(path)], close_fds=True)


def check_for_update(current_version: str, repo: str | None = None) -> ReleaseInfo | None:
    release = fetch_latest_release(repo=repo)
    if is_newer(release.version, current_version):
        return release
    return None
