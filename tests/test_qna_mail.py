from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from src.qna.admin_seal import seal_for_admin, unseal_for_admin
from src.qna.board import MemoryBoardStore, QnaService


def _load_mailer():
    path = Path(__file__).resolve().parents[1] / "scripts" / "qna_mail_new_posts.py"
    spec = importlib.util.spec_from_file_location("qna_mail_new_posts", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["qna_mail_new_posts"] = module
    spec.loader.exec_module(module)
    return module


mailer = _load_mailer()


def _ephemeral_pems() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


class TestAdminSeal(unittest.TestCase):
    def test_round_trip_with_ephemeral_key(self) -> None:
        private_pem, public_pem = _ephemeral_pems()
        sealed = seal_for_admin("비밀 제목", public_pem=public_pem)
        self.assertEqual(unseal_for_admin(sealed, private_pem), "비밀 제목")
        other_private, _other_public = _ephemeral_pems()
        with self.assertRaises(Exception):
            unseal_for_admin(sealed, other_private)


class TestMailer(unittest.TestCase):
    def test_first_run_baselines_without_sending(self) -> None:
        saved: list[dict] = []
        sent: list[dict] = []
        result = mailer.run_mailer(
            posts=[{"id": "old", "ts": 1, "name": "하렌", "title": "예전 글", "body": "내용"}],
            state={"v": 1, "ready": False, "seen": []},
            send=lambda post: sent.append(post) or True,
            persist=saved.append,
        )
        self.assertTrue(result["baseline"])
        self.assertEqual(result["sent"], 0)
        self.assertEqual(sent, [])
        self.assertEqual(saved[-1]["seen"], ["old"])
        self.assertTrue(saved[-1]["ready"])

    def test_sends_private_post_after_unseal(self) -> None:
        private_pem, public_pem = _ephemeral_pems()
        post = {
            "id": "new-1",
            "ts": 20,
            "name": "하렌",
            "private": True,
            "title": "",
            "body": "",
            "admin_title_sealed": seal_for_admin("비공개 제목", public_pem=public_pem),
            "admin_body_sealed": seal_for_admin("비공개 내용입니다.", public_pem=public_pem),
        }
        sent: list[dict] = []
        saved: list[dict] = []
        result = mailer.run_mailer(
            posts=[post],
            state={"v": 1, "ready": True, "seen": []},
            private_pem=private_pem.replace("\n", "\\n"),
            send=lambda item: sent.append(item) or True,
            persist=saved.append,
        )
        self.assertEqual(result["sent"], 1)
        self.assertEqual(sent[0]["title"], "비공개 제목")
        self.assertEqual(sent[0]["body"], "비공개 내용입니다.")
        self.assertEqual(saved[-1]["seen"], ["new-1"])

    def test_failed_send_is_not_marked_seen(self) -> None:
        saved: list[dict] = []
        with self.assertRaises(RuntimeError):
            mailer.run_mailer(
                posts=[{"id": "new-2", "ts": 3, "name": "하렌", "title": "공개 글", "body": "본문"}],
                state={"v": 1, "ready": True, "seen": []},
                send=lambda _item: False,
                persist=saved.append,
            )
        self.assertEqual(saved, [])

    def test_created_private_post_keeps_admin_seal_out_of_public_view(self) -> None:
        store = MemoryBoardStore()
        created = QnaService(store).create_post(
            "하렌", "세션 문의", "세션이 저장되지 않습니다.", "pass-1", private=True, ts=10
        )
        listed = created["posts"][0]
        self.assertNotIn("admin_title_sealed", listed)
        self.assertNotIn("admin_body_sealed", listed)
        stored = store.payload["posts"][0]
        self.assertIn("admin_title_sealed", stored)
        self.assertIn("admin_body_sealed", stored)
        self.assertNotIn("세션 문의", str(store.payload))
        self.assertNotIn("세션이 저장되지 않습니다.", str(store.payload))
