from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin

import requests

_NAME_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣 ._-]{0,15}$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_LOCK = threading.Lock()

MAX_POSTS = 80
MAX_ANSWERS = 30
TITLE_MIN = 2
TITLE_MAX = 80
BODY_MIN = 1
BODY_MAX = 2000

MANTLE_URL = "https://mantledb.sh/v2/banduscollecter-minigames/qna"
DEFAULT_DASHBOARD_URL = "http://127.0.0.1:8765"
_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "BandusCollector-QnA",
}


class BoardStore(Protocol):
    def load(self) -> dict[str, Any]: ...

    def save(self, payload: dict[str, Any]) -> None: ...


def empty_board() -> dict[str, Any]:
    return {"v": 1, "posts": []}


def validate_name(name: str) -> str:
    cleaned = " ".join(str(name or "").strip().split())
    if not _NAME_RE.fullmatch(cleaned):
        raise ValueError("이름은 1~16자의 한글·영문·숫자와 ._- 만 사용할 수 있습니다.")
    lowered = cleaned.lower()
    if "http" in lowered or "www." in lowered:
        raise ValueError("이름에 주소를 넣을 수 없습니다.")
    return cleaned


def _clean_text(value: Any, *, field: str, minimum: int, maximum: int) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    text = _CTRL_RE.sub("", text)
    if len(text) < minimum or len(text) > maximum:
        raise ValueError(f"{field}은(는) {minimum}~{maximum}자여야 합니다.")
    return text


def validate_title(title: Any) -> str:
    return _clean_text(title, field="제목", minimum=TITLE_MIN, maximum=TITLE_MAX)


def validate_body(body: Any) -> str:
    return _clean_text(body, field="내용", minimum=BODY_MIN, maximum=BODY_MAX)


def _ts(value: Any) -> int:
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return 0
    return ts if ts > 0 else 0


def _normalize_answer(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        name = validate_name(str(raw.get("name") or ""))
        body = validate_body(raw.get("body"))
    except ValueError:
        return None
    answer_id = str(raw.get("id") or "").strip() or uuid.uuid4().hex
    return {"id": answer_id[:32], "name": name, "body": body, "ts": _ts(raw.get("ts"))}


def _normalize_post(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        name = validate_name(str(raw.get("name") or ""))
        title = validate_title(raw.get("title"))
        body = validate_body(raw.get("body"))
    except ValueError:
        return None
    post_id = str(raw.get("id") or "").strip()
    if not post_id:
        return None
    answers: list[dict[str, Any]] = []
    for item in raw.get("answers") or []:
        answer = _normalize_answer(item)
        if answer is not None:
            answers.append(answer)
    answers.sort(key=lambda row: (row["ts"], row["id"]))
    return {
        "id": post_id[:32],
        "name": name,
        "title": title,
        "body": body,
        "ts": _ts(raw.get("ts")),
        "answers": answers[-MAX_ANSWERS:],
    }


def normalize_payload(data: Any) -> dict[str, Any]:
    posts_raw = []
    if isinstance(data, dict):
        posts_raw = data.get("posts") or []
    elif isinstance(data, list):
        posts_raw = data
    posts: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(posts_raw, list):
        for item in posts_raw:
            post = _normalize_post(item)
            if post is None or post["id"] in seen:
                continue
            seen.add(post["id"])
            posts.append(post)
    posts.sort(key=lambda row: (row["ts"], row["id"]), reverse=True)
    return {"v": 1, "posts": posts[:MAX_POSTS]}


class MemoryBoardStore:
    def __init__(self, payload: dict[str, Any] | None = None) -> None:
        self.payload = normalize_payload(payload or empty_board())

    def load(self) -> dict[str, Any]:
        return normalize_payload(self.payload)

    def save(self, payload: dict[str, Any]) -> None:
        self.payload = normalize_payload(payload)


class FileBoardStore:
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


class MantleBoardStore:
    def __init__(self, url: str = MANTLE_URL, timeout: float = 8.0) -> None:
        self.url = url
        self.timeout = timeout

    def load(self) -> dict[str, Any]:
        resp = requests.get(self.url, timeout=self.timeout, headers=_HEADERS)
        if resp.status_code == 404:
            return empty_board()
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError("QnA 게시판 응답이 JSON이 아닙니다.") from exc
        return normalize_payload(data)

    def save(self, payload: dict[str, Any]) -> None:
        body = normalize_payload(payload)
        headers = dict(_HEADERS)
        headers["Content-Type"] = "application/json"
        resp = requests.post(self.url, json=body, timeout=self.timeout, headers=headers)
        resp.raise_for_status()


class HybridBoardStore:
    """Prefer the shared online document; keep a local copy as backup."""

    def __init__(self) -> None:
        self.online = MantleBoardStore()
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
                raise RuntimeError("QnA 게시판을 저장하지 못했습니다.") from exc
            raise


def default_file_store() -> FileBoardStore:
    root = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    base = Path(root).expanduser() if root else Path.cwd()
    return FileBoardStore(base / "output" / "qna_board.json")


class QnaService:
    def __init__(self, store: BoardStore) -> None:
        self.store = store

    def list_posts(self) -> list[dict[str, Any]]:
        return list(normalize_payload(self.store.load())["posts"])

    def create_post(self, name: str, title: str, body: str, *, ts: int | None = None) -> dict[str, Any]:
        clean_name = validate_name(name)
        clean_title = validate_title(title)
        clean_body = validate_body(body)
        with _LOCK:
            board = normalize_payload(self.store.load())
            post = {
                "id": uuid.uuid4().hex,
                "name": clean_name,
                "title": clean_title,
                "body": clean_body,
                "ts": int(ts if ts is not None else time.time()),
                "answers": [],
            }
            board["posts"].insert(0, post)
            board = normalize_payload(board)
            self.store.save(board)
        return {"ok": True, "post": post, "posts": board["posts"]}

    def add_answer(self, post_id: str, name: str, body: str, *, ts: int | None = None) -> dict[str, Any]:
        pid = str(post_id or "").strip()
        if not pid:
            raise ValueError("질문을 선택하세요.")
        clean_name = validate_name(name)
        clean_body = validate_body(body)
        with _LOCK:
            board = normalize_payload(self.store.load())
            target = next((post for post in board["posts"] if post["id"] == pid), None)
            if target is None:
                raise ValueError("질문을 찾을 수 없습니다.")
            if len(target["answers"]) >= MAX_ANSWERS:
                raise ValueError(f"답변은 질문당 {MAX_ANSWERS}개까지 등록할 수 있습니다.")
            answer = {
                "id": uuid.uuid4().hex,
                "name": clean_name,
                "body": clean_body,
                "ts": int(ts if ts is not None else time.time()),
            }
            target["answers"].append(answer)
            board = normalize_payload(board)
            self.store.save(board)
            updated = next(post for post in board["posts"] if post["id"] == pid)
        return {"ok": True, "post": updated, "posts": board["posts"]}


def configured_api_base() -> str:
    return (os.getenv("QNA_BOARD_URL") or os.getenv("MINIGAME_LEADERBOARD_URL") or "").strip().rstrip("/")


def _api_url(base: str, path: str) -> str:
    return urljoin(base.rstrip("/") + "/", path.lstrip("/"))


def _raise_api_error(resp: requests.Response, fallback: str) -> None:
    if resp.status_code < 400:
        return
    detail = ""
    try:
        payload = resp.json()
        detail = str(payload.get("detail") or payload.get("error") or "")
    except ValueError:
        detail = resp.text[:200]
    raise ValueError(detail or f"{fallback} ({resp.status_code})")


def fetch_via_api(base: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    resp = requests.get(_api_url(base, "/api/qna"), timeout=timeout, headers={"Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    posts = data.get("posts") if isinstance(data, dict) else data
    if not isinstance(posts, list):
        raise RuntimeError("QnA 게시판 응답 형식이 올바르지 않습니다.")
    return normalize_payload({"posts": posts})["posts"]


def create_via_api(base: str, name: str, title: str, body: str, timeout: float = 6.0) -> dict[str, Any]:
    resp = requests.post(
        _api_url(base, "/api/qna"),
        json={"name": validate_name(name), "title": validate_title(title), "body": validate_body(body)},
        timeout=timeout,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    _raise_api_error(resp, "질문 등록 실패")
    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError("질문 등록 응답이 올바르지 않습니다.")
    return data


def answer_via_api(base: str, post_id: str, name: str, body: str, timeout: float = 6.0) -> dict[str, Any]:
    resp = requests.post(
        _api_url(base, f"/api/qna/{post_id}/answers"),
        json={"name": validate_name(name), "body": validate_body(body)},
        timeout=timeout,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    _raise_api_error(resp, "답변 등록 실패")
    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError("답변 등록 응답이 올바르지 않습니다.")
    return data


def _dashboard_alive(timeout: float = 0.35) -> bool:
    try:
        resp = requests.get(_api_url(DEFAULT_DASHBOARD_URL, "/api/health"), timeout=timeout)
        return resp.ok
    except requests.RequestException:
        return False


def online_service() -> QnaService:
    return QnaService(MantleBoardStore())


def _mirror_local(payload_posts: list[dict[str, Any]]) -> None:
    try:
        default_file_store().save({"v": 1, "posts": payload_posts})
    except OSError:
        pass


def fetch_posts() -> list[dict[str, Any]]:
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return fetch_via_api(api)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return fetch_via_api(DEFAULT_DASHBOARD_URL, timeout=3.0)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        return online_service().list_posts()
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        errors.append(str(exc))
    try:
        return QnaService(default_file_store()).list_posts()
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("QnA 게시판을 불러오지 못했습니다: " + " / ".join(errors)) from exc


def create_post(name: str, title: str, body: str) -> dict[str, Any]:
    clean_name = validate_name(name)
    clean_title = validate_title(title)
    clean_body = validate_body(body)
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return create_via_api(api, clean_name, clean_title, clean_body)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return create_via_api(DEFAULT_DASHBOARD_URL, clean_name, clean_title, clean_body)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        result = online_service().create_post(clean_name, clean_title, clean_body)
        _mirror_local(result.get("posts") or [])
        return result
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        errors.append(str(exc))
    try:
        return QnaService(default_file_store()).create_post(clean_name, clean_title, clean_body)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("질문을 저장하지 못했습니다: " + " / ".join(errors)) from exc


def add_answer(post_id: str, name: str, body: str) -> dict[str, Any]:
    clean_name = validate_name(name)
    clean_body = validate_body(body)
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return answer_via_api(api, post_id, clean_name, clean_body)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return answer_via_api(DEFAULT_DASHBOARD_URL, post_id, clean_name, clean_body)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        result = online_service().add_answer(post_id, clean_name, clean_body)
        _mirror_local(result.get("posts") or [])
        return result
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        errors.append(str(exc))
    try:
        return QnaService(default_file_store()).add_answer(post_id, clean_name, clean_body)
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("답변을 저장하지 못했습니다: " + " / ".join(errors)) from exc
