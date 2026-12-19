"""Email newly stored board posts. Intended for GitHub Actions.

SMTP credentials and the admin private key come from the environment.
The public app does not send mail and does not contain those secrets.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests

from src.qna.admin_seal import admin_seal_ok, unseal_for_admin
from src.qna.board import MANTLE_URL, normalize_payload
from src.qna.notify import send_new_post_email

STATE_URL = "https://mantledb.sh/v2/banduscollecter-minigames/qna-mail-state"
_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "BandusCollector-QnA-Mailer",
}


def normalize_private_key(value: str) -> str:
    text = (value or "").strip()
    if "\\n" in text and "\n" not in text:
        text = text.replace("\\n", "\n")
    return text


def load_board_posts(url: str = MANTLE_URL, timeout: float = 12.0) -> list[dict[str, Any]] | None:
    resp = requests.get(url, timeout=timeout, headers=_HEADERS)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError("QnA 게시판 응답이 JSON이 아닙니다.") from exc
    return list(normalize_payload(data)["posts"])


def load_state(url: str = STATE_URL, timeout: float = 12.0) -> dict[str, Any]:
    resp = requests.get(url, timeout=timeout, headers=_HEADERS)
    if resp.status_code == 404:
        return {"v": 1, "ready": False, "seen": []}
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict):
        return {"v": 1, "ready": False, "seen": []}
    seen = [str(item) for item in (data.get("seen") or []) if str(item)]
    return {"v": 1, "ready": bool(data.get("ready")), "seen": seen}


def save_state(state: dict[str, Any], url: str = STATE_URL, timeout: float = 12.0) -> None:
    headers = dict(_HEADERS)
    headers["Content-Type"] = "application/json"
    resp = requests.post(url, json=state, timeout=timeout, headers=headers)
    resp.raise_for_status()


def post_for_mail(post: dict[str, Any], private_pem: str) -> dict[str, Any]:
    title = str(post.get("title") or "")
    body = str(post.get("body") or "")
    sealed = admin_seal_ok(post.get("admin_title_sealed")) and admin_seal_ok(post.get("admin_body_sealed"))
    if sealed:
        if not private_pem:
            raise RuntimeError("게시글 내용을 열려면 QNA_ADMIN_PRIVATE_KEY가 필요합니다.")
        title = unseal_for_admin(post.get("admin_title_sealed"), private_pem)
        body = unseal_for_admin(post.get("admin_body_sealed"), private_pem)
    elif post.get("private") or not title or not body:
        raise RuntimeError(f"게시글 {post.get('id')}의 내용을 메일로 보낼 수 없습니다.")
    return {
        "id": post.get("id"),
        "name": post.get("name") or "",
        "title": title,
        "body": body,
        "private": bool(post.get("private")),
    }


def pending_posts(posts: list[dict[str, Any]], state: dict[str, Any]) -> list[dict[str, Any]]:
    if not state.get("ready"):
        return []
    seen = set(state.get("seen") or [])
    fresh = [post for post in posts if str(post.get("id") or "") not in seen]
    fresh.sort(key=lambda row: (int(row.get("ts") or 0), str(row.get("id") or "")))
    return fresh


def run_mailer(
    *,
    posts: list[dict[str, Any]] | None = None,
    state: dict[str, Any] | None = None,
    private_pem: str | None = None,
    send=send_new_post_email,
    persist=None,
) -> dict[str, Any]:
    if posts is None:
        loaded = load_board_posts()
        if loaded is None:
            return {"ok": True, "baseline": False, "sent": 0, "seen": 0, "skipped": "board missing"}
        board_posts = loaded
    else:
        board_posts = posts
    current = state if state is not None else load_state()
    pem = normalize_private_key(private_pem if private_pem is not None else (os.getenv("QNA_ADMIN_PRIVATE_KEY") or ""))

    if not current.get("ready"):
        ready_state = {
            "v": 1,
            "ready": True,
            "seen": [str(post.get("id")) for post in board_posts if post.get("id")],
        }
        if persist is not None:
            persist(ready_state)
        elif state is None:
            save_state(ready_state)
        return {"ok": True, "baseline": True, "sent": 0, "seen": len(ready_state["seen"])}

    sent = 0
    seen = list(current.get("seen") or [])
    for post in pending_posts(board_posts, current):
        payload = post_for_mail(post, pem)
        if not send(payload):
            raise RuntimeError(f"게시글 {post.get('id')} 메일을 보내지 못했습니다.")
        seen.append(str(post.get("id")))
        sent += 1
        current = {"v": 1, "ready": True, "seen": seen}
        if persist is not None:
            persist(current)
        elif state is None:
            save_state(current)
    return {"ok": True, "baseline": False, "sent": sent, "seen": len(seen)}


def main() -> int:
    try:
        result = run_mailer()
    except Exception as exc:  # noqa: BLE001
        print(str(exc), file=sys.stderr)
        return 1
    if result.get("baseline"):
        print(f"baseline saved for {result['seen']} existing posts")
    else:
        print(f"sent {result['sent']} new post mail(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
