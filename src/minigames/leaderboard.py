from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin

import requests

from src.minigames.catalog import GAME_IDS, GAMES, TOP_N

_NAME_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣 ._-]{0,15}$")
_LOCK = threading.Lock()

# Public shared document. The id is not a credential; writes are still validated
# by this module and by the dashboard/leaderboard HTTP API.
MANTLE_NS = "banduscollecter-minigames"
MANTLE_PATH = "leaderboard"
MANTLE_URL = f"https://mantledb.sh/v2/{MANTLE_NS}/{MANTLE_PATH}"

DEFAULT_DASHBOARD_URL = "http://127.0.0.1:8765"


class ScoreStore(Protocol):
    def load(self) -> dict[str, Any]: ...

    def save(self, payload: dict[str, Any]) -> None: ...


def empty_board() -> dict[str, Any]:
    return {"v": 1, "games": {gid: [] for gid in GAME_IDS}}


def validate_game_id(game_id: str) -> str:
    gid = str(game_id or "").strip()
    if gid not in GAMES:
        raise ValueError("알 수 없는 게임입니다.")
    return gid


def validate_name(name: str) -> str:
    cleaned = " ".join(str(name or "").strip().split())
    if not _NAME_RE.fullmatch(cleaned):
        raise ValueError("이름은 1~16자의 한글·영문·숫자와 ._- 만 사용할 수 있습니다.")
    lowered = cleaned.lower()
    if "http" in lowered or "www." in lowered:
        raise ValueError("이름에 주소를 넣을 수 없습니다.")
    return cleaned


def validate_score(game_id: str, score: Any) -> int:
    gid = validate_game_id(game_id)
    if isinstance(score, bool) or score is None:
        raise ValueError("점수는 정수여야 합니다.")
    if isinstance(score, float):
        if not score.is_integer():
            raise ValueError("점수는 정수여야 합니다.")
        score = int(score)
    elif isinstance(score, str):
        raw = score.strip()
        if not re.fullmatch(r"-?\d+", raw):
            raise ValueError("점수는 정수여야 합니다.")
        score = int(raw)
    elif not isinstance(score, int):
        raise ValueError("점수는 정수여야 합니다.")
    max_score = int(GAMES[gid]["max_score"])
    if score < 0 or score > max_score:
        raise ValueError(f"점수는 0 이상 {max_score} 이하여야 합니다.")
    return score


def _entry_ts(value: Any) -> int:
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, ts)


def sanitize_entry(game_id: str, raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        name = validate_name(str(raw.get("name", "")))
        score = validate_score(game_id, raw.get("score"))
    except ValueError:
        return None
    return {"name": name, "score": score, "ts": _entry_ts(raw.get("ts"))}


def trim_top(game_id: str, entries: list[Any]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for raw in entries:
        item = sanitize_entry(game_id, raw)
        if item is not None:
            cleaned.append(item)
    cleaned.sort(key=lambda e: (-int(e["score"]), int(e["ts"]), str(e["name"])))
    return cleaned[:TOP_N]


def normalize_payload(payload: Any) -> dict[str, Any]:
    board = empty_board()
    games = {}
    if isinstance(payload, dict):
        games = payload.get("games") if isinstance(payload.get("games"), dict) else payload
    if not isinstance(games, dict):
        games = {}
    for gid in GAME_IDS:
        raw_list = games.get(gid, [])
        if not isinstance(raw_list, list):
            raw_list = []
        board["games"][gid] = trim_top(gid, raw_list)
    return board


def apply_score(
    payload: Any,
    game_id: str,
    name: str,
    score: Any,
    ts: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Validate, insert, and keep at most TOP_N rows. Returns (board, entry, ranked)."""
    gid = validate_game_id(game_id)
    clean_name = validate_name(name)
    clean_score = validate_score(gid, score)
    board = normalize_payload(payload)
    entry = {"name": clean_name, "score": clean_score, "ts": int(ts if ts is not None else time.time())}
    current = list(board["games"][gid])
    current.append(entry)
    trimmed = trim_top(gid, current)
    board["games"][gid] = trimmed
    ranked = any(
        row["name"] == entry["name"] and row["score"] == entry["score"] and row["ts"] == entry["ts"]
        for row in trimmed
    )
    return board, entry, ranked


class MemoryScoreStore:
    def __init__(self, payload: dict[str, Any] | None = None) -> None:
        self._payload = normalize_payload(payload or empty_board())

    def load(self) -> dict[str, Any]:
        return normalize_payload(self._payload)

    def save(self, payload: dict[str, Any]) -> None:
        self._payload = normalize_payload(payload)


class FileScoreStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return empty_board()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return empty_board()
        return normalize_payload(data)

    def save(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(normalize_payload(payload), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


class MantleScoreStore:
    def __init__(self, url: str = MANTLE_URL, timeout: float = 8.0) -> None:
        self.url = url
        self.timeout = timeout

    def load(self) -> dict[str, Any]:
        resp = requests.get(self.url, timeout=self.timeout, headers={"Accept": "application/json"})
        if resp.status_code == 404:
            return empty_board()
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError("온라인 점수판 응답이 JSON이 아닙니다.") from exc
        return normalize_payload(data)

    def save(self, payload: dict[str, Any]) -> None:
        body = normalize_payload(payload)
        resp = requests.post(
            self.url,
            json=body,
            timeout=self.timeout,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        resp.raise_for_status()


class LeaderboardService:
    def __init__(self, store: ScoreStore) -> None:
        self.store = store

    def top(self, game_id: str) -> list[dict[str, Any]]:
        gid = validate_game_id(game_id)
        board = normalize_payload(self.store.load())
        return list(board["games"][gid])

    def submit(self, game_id: str, name: str, score: Any) -> dict[str, Any]:
        with _LOCK:
            board, entry, ranked = apply_score(self.store.load(), game_id, name, score)
            self.store.save(board)
        gid = validate_game_id(game_id)
        return {
            "ok": True,
            "ranked": ranked,
            "entry": entry,
            "scores": board["games"][gid],
        }


class HybridScoreStore:
    """Prefer the shared online document; keep a local copy as backup."""

    def __init__(self) -> None:
        self.online = MantleScoreStore()
        self.local = default_file_store()

    def load(self) -> dict[str, Any]:
        try:
            payload = self.online.load()
            try:
                self.local.save(payload)
            except OSError:
                pass
            return payload
        except (requests.RequestException, RuntimeError, ValueError):
            return self.local.load()

    def save(self, payload: dict[str, Any]) -> None:
        body = normalize_payload(payload)
        local_error: Exception | None = None
        try:
            self.local.save(body)
        except OSError as exc:
            local_error = exc
        try:
            self.online.save(body)
        except (requests.RequestException, RuntimeError) as exc:
            if local_error is not None:
                raise RuntimeError("점수판을 저장하지 못했습니다.") from exc
            raise


def default_file_store() -> FileScoreStore:
    root = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    base = Path(root).expanduser() if root else Path.cwd()
    return FileScoreStore(base / "output" / "minigame_leaderboard.json")


def configured_api_base() -> str:
    return (os.getenv("MINIGAME_LEADERBOARD_URL") or "").strip().rstrip("/")


def _api_url(base: str, path: str) -> str:
    return urljoin(base.rstrip("/") + "/", path.lstrip("/"))


def fetch_via_api(base: str, game_id: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    gid = validate_game_id(game_id)
    resp = requests.get(
        _api_url(base, f"/api/minigames/scores/{gid}"),
        timeout=timeout,
        headers={"Accept": "application/json"},
    )
    resp.raise_for_status()
    data = resp.json()
    scores = data.get("scores") if isinstance(data, dict) else data
    if not isinstance(scores, list):
        raise RuntimeError("리더보드 응답 형식이 올바르지 않습니다.")
    return trim_top(gid, scores)


def submit_via_api(base: str, game_id: str, name: str, score: Any, timeout: float = 6.0) -> dict[str, Any]:
    gid = validate_game_id(game_id)
    clean_name = validate_name(name)
    clean_score = validate_score(gid, score)
    resp = requests.post(
        _api_url(base, "/api/minigames/scores"),
        json={"game": gid, "name": clean_name, "score": clean_score},
        timeout=timeout,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    if resp.status_code >= 400:
        detail = ""
        try:
            payload = resp.json()
            detail = str(payload.get("detail") or payload.get("error") or "")
        except ValueError:
            detail = resp.text[:200]
        raise ValueError(detail or f"점수 등록 실패 ({resp.status_code})")
    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError("점수 등록 응답이 올바르지 않습니다.")
    scores = data.get("scores") if isinstance(data.get("scores"), list) else []
    data["scores"] = trim_top(gid, scores)
    return data


def _dashboard_alive(timeout: float = 0.35) -> bool:
    try:
        resp = requests.get(_api_url(DEFAULT_DASHBOARD_URL, "/api/health"), timeout=timeout)
        return resp.ok
    except requests.RequestException:
        return False


def online_service() -> LeaderboardService:
    return LeaderboardService(MantleScoreStore())


def fetch_scores(game_id: str) -> list[dict[str, Any]]:
    gid = validate_game_id(game_id)
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return fetch_via_api(api, gid)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return fetch_via_api(DEFAULT_DASHBOARD_URL, gid, timeout=3.0)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        return online_service().top(gid)
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        errors.append(str(exc))
    try:
        return LeaderboardService(default_file_store()).top(gid)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("리더보드를 불러오지 못했습니다: " + " / ".join(errors)) from exc


def submit_score(game_id: str, name: str, score: Any) -> dict[str, Any]:
    gid = validate_game_id(game_id)
    clean_name = validate_name(name)
    clean_score = validate_score(gid, score)
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return submit_via_api(api, gid, clean_name, clean_score)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return submit_via_api(DEFAULT_DASHBOARD_URL, gid, clean_name, clean_score)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        result = online_service().submit(gid, clean_name, clean_score)
        try:
            FileScoreStore(default_file_store().path).save(
                apply_score(default_file_store().load(), gid, clean_name, clean_score)[0]
            )
        except OSError:
            pass
        return result
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        errors.append(str(exc))
    try:
        return LeaderboardService(default_file_store()).submit(gid, clean_name, clean_score)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("점수를 저장하지 못했습니다: " + " / ".join(errors)) from exc
