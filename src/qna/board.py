from __future__ import annotations

import hashlib
import hmac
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

from src.qna.admin_access import require_admin_private_key
from src.qna.admin_seal import admin_seal_ok, seal_for_admin, unseal_for_admin

_NAME_RE = re.compile(r"^[0-9A-Za-z가-힣][0-9A-Za-z가-힣 ._-]{0,15}$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_LOCK = threading.Lock()

MAX_POSTS = 80
MAX_ANSWERS = 30
TITLE_MIN = 2
TITLE_MAX = 80
BODY_MIN = 1
BODY_MAX = 2000
PASSWORD_MIN = 4
PASSWORD_MAX = 32
PBKDF2_ROUNDS = 120_000
LOCKED_TITLE = "비밀글입니다"
LOCKED_BODY = "비밀글입니다. 비밀번호를 입력하면 내용을 볼 수 있습니다."
ADMIN_MISSING_BODY = "관리자용 내용이 없어 작성자 비밀번호로만 열 수 있습니다."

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
    return {"v": 2, "posts": []}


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


def validate_password(password: Any) -> str:
    text = str(password or "")
    if "\n" in text or "\r" in text or _CTRL_RE.search(text):
        raise ValueError("비밀번호에 사용할 수 없는 문자가 있습니다.")
    if len(text) < PASSWORD_MIN or len(text) > PASSWORD_MAX:
        raise ValueError(f"비밀번호는 {PASSWORD_MIN}~{PASSWORD_MAX}자여야 합니다.")
    return text


def _ts(value: Any) -> int:
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return 0
    return ts if ts > 0 else 0


def _new_secret(password: str) -> tuple[str, str]:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return salt.hex(), digest.hex()


def _password_matches(password: str, salt_hex: str, digest_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return hmac.compare_digest(actual, expected)


def _seal(password: str, salt_hex: str, text: str) -> dict[str, str]:
    salt = bytes.fromhex(salt_hex)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    nonce = os.urandom(16)
    raw = text.encode("utf-8")
    stream = hashlib.shake_256(key + nonce).digest(len(raw))
    cipher = bytes(a ^ b for a, b in zip(raw, stream))
    mac = hmac.new(key, nonce + cipher, hashlib.sha256).hexdigest()
    return {"nonce": nonce.hex(), "cipher": cipher.hex(), "mac": mac}


def _unseal(password: str, salt_hex: str, sealed: Any) -> str:
    if not isinstance(sealed, dict):
        raise ValueError("비밀글 내용을 열 수 없습니다.")
    try:
        salt = bytes.fromhex(salt_hex)
        nonce = bytes.fromhex(str(sealed.get("nonce") or ""))
        cipher = bytes.fromhex(str(sealed.get("cipher") or ""))
        mac = str(sealed.get("mac") or "")
    except ValueError as exc:
        raise ValueError("비밀글 내용을 열 수 없습니다.") from exc
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    expected = hmac.new(key, nonce + cipher, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, mac):
        raise ValueError("비밀번호가 맞지 않습니다.")
    stream = hashlib.shake_256(key + nonce).digest(len(cipher))
    raw = bytes(a ^ b for a, b in zip(cipher, stream))
    return raw.decode("utf-8")


def _sealed_ok(value: Any) -> bool:
    return isinstance(value, dict) and all(str(value.get(key) or "") for key in ("nonce", "cipher", "mac"))


def _normalize_answer(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        name = validate_name(str(raw.get("name") or ""))
    except ValueError:
        return None
    answer_id = str(raw.get("id") or "").strip()
    if not answer_id:
        return None
    private = bool(raw.get("private"))
    salt = str(raw.get("salt") or "")
    password_hash = str(raw.get("password_hash") or "")
    answer: dict[str, Any] = {
        "id": answer_id[:32],
        "name": name,
        "ts": _ts(raw.get("ts")),
        "private": private,
        "salt": salt,
        "password_hash": password_hash,
    }
    if private:
        if not salt or not password_hash or not _sealed_ok(raw.get("body_sealed")):
            return None
        answer["body_sealed"] = {
            "nonce": str(raw["body_sealed"]["nonce"]),
            "cipher": str(raw["body_sealed"]["cipher"]),
            "mac": str(raw["body_sealed"]["mac"]),
        }
        answer["body"] = ""
    else:
        try:
            answer["body"] = validate_body(raw.get("body"))
        except ValueError:
            return None
    if admin_seal_ok(raw.get("admin_body_sealed")):
        answer["admin_body_sealed"] = dict(raw["admin_body_sealed"])
    return answer


def _normalize_post(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        name = validate_name(str(raw.get("name") or ""))
    except ValueError:
        return None
    post_id = str(raw.get("id") or "").strip()
    if not post_id:
        return None
    private = bool(raw.get("private"))
    salt = str(raw.get("salt") or "")
    password_hash = str(raw.get("password_hash") or "")
    post: dict[str, Any] = {
        "id": post_id[:32],
        "name": name,
        "ts": _ts(raw.get("ts")),
        "private": private,
        "salt": salt,
        "password_hash": password_hash,
        "answers": [],
    }
    if private:
        if not salt or not password_hash or not _sealed_ok(raw.get("title_sealed")) or not _sealed_ok(raw.get("body_sealed")):
            return None
        post["title_sealed"] = dict(raw["title_sealed"])
        post["body_sealed"] = dict(raw["body_sealed"])
        post["title"] = ""
        post["body"] = ""
    else:
        try:
            post["title"] = validate_title(raw.get("title"))
            post["body"] = validate_body(raw.get("body"))
        except ValueError:
            return None
    if admin_seal_ok(raw.get("admin_title_sealed")) and admin_seal_ok(raw.get("admin_body_sealed")):
        post["admin_title_sealed"] = dict(raw["admin_title_sealed"])
        post["admin_body_sealed"] = dict(raw["admin_body_sealed"])
    answers: list[dict[str, Any]] = []
    for item in raw.get("answers") or []:
        answer = _normalize_answer(item)
        if answer is not None:
            answers.append(answer)
    answers.sort(key=lambda row: (row["ts"], row["id"]))
    post["answers"] = answers[-MAX_ANSWERS:]
    return post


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
    return {"v": 2, "posts": posts[:MAX_POSTS]}


def _public_answer(answer: dict[str, Any]) -> dict[str, Any]:
    locked = bool(answer.get("private"))
    return {
        "id": answer["id"],
        "name": answer["name"],
        "ts": answer["ts"],
        "private": locked,
        "locked": locked,
        "has_password": bool(answer.get("password_hash")),
        "body": LOCKED_BODY if locked else answer.get("body") or "",
    }


def public_post(post: dict[str, Any], *, unlocked: bool = False) -> dict[str, Any]:
    private = bool(post.get("private"))
    locked = private and not unlocked
    answers = []
    for answer in post.get("answers") or []:
        if unlocked and answer.get("private") and answer.get("_plain_body"):
            row = _public_answer(answer)
            row["locked"] = False
            row["body"] = answer["_plain_body"]
            answers.append(row)
        else:
            answers.append(_public_answer(answer))
    return {
        "id": post["id"],
        "name": post["name"],
        "ts": post["ts"],
        "private": private,
        "locked": locked,
        "has_password": bool(post.get("password_hash")),
        "title": LOCKED_TITLE if locked else (post.get("title") or ""),
        "body": LOCKED_BODY if locked else (post.get("body") or ""),
        "answers": answers,
    }


def public_posts(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [public_post(post) for post in posts]


def _admin_plain(sealed: Any, private_pem: str) -> str:
    return unseal_for_admin(sealed, private_pem)


def admin_view_post(post: dict[str, Any], private_pem: str) -> dict[str, Any]:
    """Return a board row the admin can read. Ordinary list responses stay locked."""
    opened = dict(post)
    unlocked = True
    if post.get("private"):
        if admin_seal_ok(post.get("admin_title_sealed")) and admin_seal_ok(post.get("admin_body_sealed")):
            opened["title"] = validate_title(_admin_plain(post.get("admin_title_sealed"), private_pem))
            opened["body"] = validate_body(_admin_plain(post.get("admin_body_sealed"), private_pem))
        else:
            unlocked = False
    answers: list[dict[str, Any]] = []
    for answer in post.get("answers") or []:
        row = dict(answer)
        if answer.get("private") and admin_seal_ok(answer.get("admin_body_sealed")):
            row["_plain_body"] = validate_body(_admin_plain(answer.get("admin_body_sealed"), private_pem))
        answers.append(row)
    opened["answers"] = answers
    view = public_post(opened, unlocked=unlocked)
    if post.get("private") and not unlocked:
        view["title"] = LOCKED_TITLE
        view["body"] = ADMIN_MISSING_BODY
        view["locked"] = True
    for index, answer in enumerate(post.get("answers") or []):
        if answer.get("private") and not admin_seal_ok(answer.get("admin_body_sealed")):
            view["answers"][index]["body"] = ADMIN_MISSING_BODY
            view["answers"][index]["locked"] = True
    return view


def _require_password(record: dict[str, Any], password: str) -> str:
    clean = validate_password(password)
    salt = str(record.get("salt") or "")
    digest = str(record.get("password_hash") or "")
    if not salt or not digest:
        raise ValueError("이 글은 예전에 등록되어 수정·삭제 비밀번호가 없습니다.")
    if not _password_matches(clean, salt, digest):
        raise ValueError("비밀번호가 맞지 않습니다.")
    return clean


def _open_post(post: dict[str, Any], password: str) -> dict[str, Any]:
    clean = _require_password(post, password)
    opened = dict(post)
    if post.get("private"):
        opened["title"] = validate_title(_unseal(clean, post["salt"], post.get("title_sealed")))
        opened["body"] = validate_body(_unseal(clean, post["salt"], post.get("body_sealed")))
    opened["answers"] = [dict(answer) for answer in post.get("answers") or []]
    return opened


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


def _find_post(board: dict[str, Any], post_id: str) -> dict[str, Any]:
    pid = str(post_id or "").strip()
    if not pid:
        raise ValueError("게시글을 선택하세요.")
    target = next((post for post in board["posts"] if post["id"] == pid), None)
    if target is None:
        raise ValueError("게시글을 찾을 수 없습니다.")
    return target


def _find_answer(post: dict[str, Any], answer_id: str) -> dict[str, Any]:
    aid = str(answer_id or "").strip()
    target = next((answer for answer in post.get("answers") or [] if answer["id"] == aid), None)
    if target is None:
        raise ValueError("답글을 찾을 수 없습니다.")
    return target


class QnaService:
    def __init__(self, store: BoardStore) -> None:
        self.store = store

    def _load(self) -> dict[str, Any]:
        return normalize_payload(self.store.load())

    def list_posts(self) -> list[dict[str, Any]]:
        return public_posts(self._load()["posts"])

    def list_admin_posts(self, private_pem: str) -> list[dict[str, Any]]:
        pem = require_admin_private_key(private_pem)
        return [admin_view_post(post, pem) for post in self._load()["posts"]]

    def create_post(
        self,
        name: str,
        title: str,
        body: str,
        password: str,
        *,
        private: bool = False,
        ts: int | None = None,
    ) -> dict[str, Any]:
        clean_name = validate_name(name)
        clean_title = validate_title(title)
        clean_body = validate_body(body)
        clean_password = validate_password(password)
        salt, digest = _new_secret(clean_password)
        with _LOCK:
            board = self._load()
            post: dict[str, Any] = {
                "id": uuid.uuid4().hex,
                "name": clean_name,
                "ts": int(ts if ts is not None else time.time()),
                "private": bool(private),
                "salt": salt,
                "password_hash": digest,
                "answers": [],
            }
            if private:
                post["title_sealed"] = _seal(clean_password, salt, clean_title)
                post["body_sealed"] = _seal(clean_password, salt, clean_body)
                post["title"] = ""
                post["body"] = ""
            else:
                post["title"] = clean_title
                post["body"] = clean_body
            # Admin mailer decrypts this copy. The app only ships the public key.
            post["admin_title_sealed"] = seal_for_admin(clean_title)
            post["admin_body_sealed"] = seal_for_admin(clean_body)
            board["posts"].insert(0, post)
            board = normalize_payload(board)
            self.store.save(board)
        stored = next(item for item in board["posts"] if item["id"] == post["id"])
        opened = _open_post(stored, clean_password) if private else stored
        return {
            "ok": True,
            "post": public_post(opened, unlocked=True),
            "posts": public_posts(board["posts"]),
        }

    def unlock_post(self, post_id: str, password: str) -> dict[str, Any]:
        board = self._load()
        opened = _open_post(_find_post(board, post_id), password)
        return {"ok": True, "post": public_post(opened, unlocked=True)}

    def update_post(
        self,
        post_id: str,
        password: str,
        title: str,
        body: str,
        *,
        private: bool | None = None,
    ) -> dict[str, Any]:
        clean_title = validate_title(title)
        clean_body = validate_body(body)
        with _LOCK:
            board = self._load()
            target = _find_post(board, post_id)
            clean_password = _require_password(target, password)
            make_private = bool(target.get("private") if private is None else private)
            target["private"] = make_private
            if make_private:
                target["title_sealed"] = _seal(clean_password, target["salt"], clean_title)
                target["body_sealed"] = _seal(clean_password, target["salt"], clean_body)
                target["title"] = ""
                target["body"] = ""
            else:
                target["title"] = clean_title
                target["body"] = clean_body
                target.pop("title_sealed", None)
                target.pop("body_sealed", None)
            target["admin_title_sealed"] = seal_for_admin(clean_title)
            target["admin_body_sealed"] = seal_for_admin(clean_body)
            board = normalize_payload(board)
            self.store.save(board)
            stored = _find_post(board, post_id)
        opened = _open_post(stored, clean_password) if stored.get("private") else stored
        return {"ok": True, "post": public_post(opened, unlocked=True), "posts": public_posts(board["posts"])}

    def delete_post(self, post_id: str, password: str) -> dict[str, Any]:
        with _LOCK:
            board = self._load()
            target = _find_post(board, post_id)
            _require_password(target, password)
            board["posts"] = [post for post in board["posts"] if post["id"] != target["id"]]
            board = normalize_payload(board)
            self.store.save(board)
        return {"ok": True, "posts": public_posts(board["posts"])}

    def add_answer(
        self,
        post_id: str,
        name: str,
        body: str,
        password: str,
        *,
        private: bool = False,
        ts: int | None = None,
    ) -> dict[str, Any]:
        clean_name = validate_name(name)
        clean_body = validate_body(body)
        clean_password = validate_password(password)
        salt, digest = _new_secret(clean_password)
        with _LOCK:
            board = self._load()
            target = _find_post(board, post_id)
            if len(target["answers"]) >= MAX_ANSWERS:
                raise ValueError(f"답글은 게시글당 {MAX_ANSWERS}개까지 등록할 수 있습니다.")
            answer: dict[str, Any] = {
                "id": uuid.uuid4().hex,
                "name": clean_name,
                "ts": int(ts if ts is not None else time.time()),
                "private": bool(private),
                "salt": salt,
                "password_hash": digest,
            }
            if private:
                answer["body_sealed"] = _seal(clean_password, salt, clean_body)
                answer["body"] = ""
            else:
                answer["body"] = clean_body
            # Admin view decrypts this copy. The app only ships the public key.
            answer["admin_body_sealed"] = seal_for_admin(clean_body)
            target["answers"].append(answer)
            board = normalize_payload(board)
            self.store.save(board)
            updated = _find_post(board, post_id)
        return {"ok": True, "post": public_post(updated), "posts": public_posts(board["posts"])}

    def unlock_answer(self, post_id: str, answer_id: str, password: str) -> dict[str, Any]:
        board = self._load()
        post = _find_post(board, post_id)
        answer = _find_answer(post, answer_id)
        clean = _require_password(answer, password)
        body = _unseal(clean, answer["salt"], answer.get("body_sealed")) if answer.get("private") else answer.get("body") or ""
        view = _public_answer(answer)
        view["locked"] = False
        view["body"] = validate_body(body)
        return {"ok": True, "answer": view}

    def update_answer(
        self,
        post_id: str,
        answer_id: str,
        password: str,
        body: str,
        *,
        private: bool | None = None,
    ) -> dict[str, Any]:
        clean_body = validate_body(body)
        with _LOCK:
            board = self._load()
            post = _find_post(board, post_id)
            answer = _find_answer(post, answer_id)
            clean_password = _require_password(answer, password)
            make_private = bool(answer.get("private") if private is None else private)
            answer["private"] = make_private
            if make_private:
                answer["body_sealed"] = _seal(clean_password, answer["salt"], clean_body)
                answer["body"] = ""
            else:
                answer["body"] = clean_body
                answer.pop("body_sealed", None)
            answer["admin_body_sealed"] = seal_for_admin(clean_body)
            board = normalize_payload(board)
            self.store.save(board)
            updated = _find_post(board, post_id)
        return {"ok": True, "post": public_post(updated), "posts": public_posts(board["posts"])}

    def delete_answer(self, post_id: str, answer_id: str, password: str) -> dict[str, Any]:
        with _LOCK:
            board = self._load()
            post = _find_post(board, post_id)
            answer = _find_answer(post, answer_id)
            _require_password(answer, password)
            post["answers"] = [item for item in post["answers"] if item["id"] != answer["id"]]
            board = normalize_payload(board)
            self.store.save(board)
            updated = _find_post(board, post_id)
        return {"ok": True, "post": public_post(updated), "posts": public_posts(board["posts"])}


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


def _json_result(resp: requests.Response, fallback: str) -> dict[str, Any]:
    _raise_api_error(resp, fallback)
    data = resp.json()
    if not isinstance(data, dict):
        raise RuntimeError(f"{fallback} 응답이 올바르지 않습니다.")
    return data


def fetch_via_api(base: str, timeout: float = 4.0) -> list[dict[str, Any]]:
    resp = requests.get(_api_url(base, "/api/qna"), timeout=timeout, headers={"Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    posts = data.get("posts") if isinstance(data, dict) else data
    if not isinstance(posts, list):
        raise RuntimeError("QnA 게시판 응답 형식이 올바르지 않습니다.")
    return [post for post in posts if isinstance(post, dict) and post.get("id")]


def _dashboard_alive(timeout: float = 0.35) -> bool:
    try:
        resp = requests.get(_api_url(DEFAULT_DASHBOARD_URL, "/api/health"), timeout=timeout)
        return resp.ok
    except requests.RequestException:
        return False


def online_service() -> QnaService:
    return QnaService(MantleBoardStore())


def _mirror_local(payload_posts: list[dict[str, Any]]) -> None:
    # Public responses omit secrets, so the local mirror is updated from the store path only.
    del payload_posts


def _call_with_fallback(api_call, local_call, failure: str) -> dict[str, Any]:
    api = configured_api_base()
    errors: list[str] = []
    if api:
        try:
            return api_call(api)
        except ValueError:
            raise
        except (requests.RequestException, RuntimeError) as exc:
            errors.append(str(exc))
    if _dashboard_alive():
        try:
            return api_call(DEFAULT_DASHBOARD_URL)
        except ValueError:
            raise
        except (requests.RequestException, RuntimeError) as exc:
            errors.append(str(exc))
    try:
        return local_call(online_service())
    except ValueError:
        raise
    except (requests.RequestException, RuntimeError) as exc:
        errors.append(str(exc))
    try:
        return local_call(QnaService(default_file_store()))
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError(failure + ": " + " / ".join(errors)) from exc


def fetch_admin_posts(private_pem: str) -> list[dict[str, Any]]:
    """Load private posts for the admin from the shared board, not the public list API."""
    pem = require_admin_private_key(private_pem)
    errors: list[str] = []
    try:
        return online_service().list_admin_posts(pem)
    except ValueError:
        raise
    except (requests.RequestException, RuntimeError) as exc:
        errors.append(str(exc))
    try:
        return QnaService(default_file_store()).list_admin_posts(pem)
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
        raise RuntimeError("관리자 게시판을 불러오지 못했습니다: " + " / ".join(errors)) from exc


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
        raise RuntimeError("게시판을 불러오지 못했습니다: " + " / ".join(errors)) from exc


def create_post(name: str, title: str, body: str, password: str, *, private: bool = False) -> dict[str, Any]:
    payload = {
        "name": validate_name(name),
        "title": validate_title(title),
        "body": validate_body(body),
        "password": validate_password(password),
        "private": bool(private),
    }

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, "/api/qna"),
            json=payload,
            timeout=8.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "게시글 등록 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.create_post(payload["name"], payload["title"], payload["body"], payload["password"], private=payload["private"]),
        "게시글을 저장하지 못했습니다",
    )


def unlock_post(post_id: str, password: str) -> dict[str, Any]:
    clean = validate_password(password)

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/unlock"),
            json={"password": clean},
            timeout=6.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "비밀글 열기 실패")

    return _call_with_fallback(api_call, lambda svc: svc.unlock_post(post_id, clean), "비밀글을 열지 못했습니다")


def update_post(post_id: str, password: str, title: str, body: str, *, private: bool) -> dict[str, Any]:
    payload = {
        "password": validate_password(password),
        "title": validate_title(title),
        "body": validate_body(body),
        "private": bool(private),
    }

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/update"),
            json=payload,
            timeout=8.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "게시글 수정 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.update_post(post_id, payload["password"], payload["title"], payload["body"], private=payload["private"]),
        "게시글을 수정하지 못했습니다",
    )


def delete_post(post_id: str, password: str) -> dict[str, Any]:
    clean = validate_password(password)

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/delete"),
            json={"password": clean},
            timeout=6.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "게시글 삭제 실패")

    return _call_with_fallback(api_call, lambda svc: svc.delete_post(post_id, clean), "게시글을 삭제하지 못했습니다")


def add_answer(post_id: str, name: str, body: str, password: str, *, private: bool = False) -> dict[str, Any]:
    payload = {
        "name": validate_name(name),
        "body": validate_body(body),
        "password": validate_password(password),
        "private": bool(private),
    }

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/answers"),
            json=payload,
            timeout=8.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "답글 등록 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.add_answer(post_id, payload["name"], payload["body"], payload["password"], private=payload["private"]),
        "답글을 저장하지 못했습니다",
    )


def unlock_answer(post_id: str, answer_id: str, password: str) -> dict[str, Any]:
    clean = validate_password(password)

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/answers/{answer_id}/unlock"),
            json={"password": clean},
            timeout=6.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "비밀 답글 열기 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.unlock_answer(post_id, answer_id, clean),
        "비밀 답글을 열지 못했습니다",
    )


def update_answer(post_id: str, answer_id: str, password: str, body: str, *, private: bool) -> dict[str, Any]:
    payload = {"password": validate_password(password), "body": validate_body(body), "private": bool(private)}

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/answers/{answer_id}/update"),
            json=payload,
            timeout=8.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "답글 수정 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.update_answer(post_id, answer_id, payload["password"], payload["body"], private=payload["private"]),
        "답글을 수정하지 못했습니다",
    )


def delete_answer(post_id: str, answer_id: str, password: str) -> dict[str, Any]:
    clean = validate_password(password)

    def api_call(base: str) -> dict[str, Any]:
        resp = requests.post(
            _api_url(base, f"/api/qna/{post_id}/answers/{answer_id}/delete"),
            json={"password": clean},
            timeout=6.0,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        return _json_result(resp, "답글 삭제 실패")

    return _call_with_fallback(
        api_call,
        lambda svc: svc.delete_answer(post_id, answer_id, clean),
        "답글을 삭제하지 못했습니다",
    )
