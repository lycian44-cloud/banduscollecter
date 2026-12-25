from __future__ import annotations

import os
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.qna.admin_key import ADMIN_PUBLIC_KEY_PEM


def admin_public_pem() -> str:
    override = (os.getenv("QNA_ADMIN_PUBLIC_KEY") or "").strip()
    return override or ADMIN_PUBLIC_KEY_PEM


def _public_key(pem: str | None = None):
    raw = (pem or admin_public_pem()).encode("utf-8")
    return serialization.load_pem_public_key(raw)


def _private_key(pem: str):
    return serialization.load_pem_private_key(pem.encode("utf-8"), password=None)


def seal_for_admin(text: str, *, public_pem: str | None = None) -> dict[str, str]:
    key = os.urandom(32)
    nonce = os.urandom(12)
    cipher = AESGCM(key).encrypt(nonce, text.encode("utf-8"), None)
    wrapped = _public_key(public_pem).encrypt(
        key,
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return {"v": "1", "wrapped_key": wrapped.hex(), "nonce": nonce.hex(), "cipher": cipher.hex()}


def unseal_for_admin(sealed: Any, private_pem: str) -> str:
    if not isinstance(sealed, dict):
        raise ValueError("관리자용 게시글 내용을 열 수 없습니다.")
    wrapped = bytes.fromhex(str(sealed.get("wrapped_key") or ""))
    nonce = bytes.fromhex(str(sealed.get("nonce") or ""))
    cipher = bytes.fromhex(str(sealed.get("cipher") or ""))
    key = _private_key(private_pem).decrypt(
        wrapped,
        padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None),
    )
    return AESGCM(key).decrypt(nonce, cipher, None).decode("utf-8")


def admin_seal_ok(value: Any) -> bool:
    return isinstance(value, dict) and all(str(value.get(key) or "") for key in ("wrapped_key", "nonce", "cipher"))
