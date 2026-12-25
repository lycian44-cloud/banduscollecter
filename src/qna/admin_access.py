"""Load the admin private key from the local machine.

The key is never stored in the repository or the packaged app. The admin
can set QNA_ADMIN_PRIVATE_KEY or keep the PEM in the app data folder.
"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from src.qna.admin_seal import admin_public_pem


def normalize_private_key(value: str) -> str:
    text = (value or "").strip()
    if "\\n" in text and "\n" not in text:
        text = text.replace("\\n", "\n")
    return text


def admin_key_path() -> Path:
    root = (os.getenv("BANDUS_PROJECT_ROOT") or "").strip()
    if root:
        return Path(root).expanduser() / "qna-admin-private.pem"
    local = (os.getenv("LOCALAPPDATA") or os.getenv("APPDATA") or "").strip()
    if local:
        return Path(local).expanduser() / "BandusCollector" / "qna-admin-private.pem"
    return Path.home() / ".banduscollector" / "qna-admin-private.pem"


def private_key_matches(pem: str) -> bool:
    cleaned = normalize_private_key(pem)
    if "BEGIN" not in cleaned or "PRIVATE KEY" not in cleaned:
        return False
    try:
        private = serialization.load_pem_private_key(cleaned.encode("utf-8"), password=None)
        public = serialization.load_pem_public_key(admin_public_pem().encode("utf-8"))
    except ValueError:
        return False
    return private.public_key().public_numbers() == public.public_numbers()


def require_admin_private_key(pem: str) -> str:
    cleaned = normalize_private_key(pem)
    if not private_key_matches(cleaned):
        raise ValueError("관리자 개인키가 올바르지 않습니다.")
    return cleaned


def load_admin_private_key() -> str:
    env = normalize_private_key(os.getenv("QNA_ADMIN_PRIVATE_KEY") or "")
    if env and private_key_matches(env):
        return env
    path = admin_key_path()
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    cleaned = normalize_private_key(text)
    if private_key_matches(cleaned):
        return cleaned
    return ""


def save_admin_private_key(pem: str) -> Path:
    cleaned = require_admin_private_key(pem)
    path = admin_key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cleaned + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path
