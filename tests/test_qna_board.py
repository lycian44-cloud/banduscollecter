from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from src.qna.admin_access import load_admin_private_key, save_admin_private_key
from src.qna.board import (
    ADMIN_MISSING_BODY,
    LOCKED_BODY,
    LOCKED_TITLE,
    MAX_ANSWERS,
    MAX_POSTS,
    MemoryBoardStore,
    QnaService,
    normalize_payload,
    validate_body,
    validate_name,
    validate_password,
    validate_title,
)
from src.qna.notify import ADMIN_EMAIL, build_new_post_message, notify_recipient
from src.web.app import create_app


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


class TestQnaRules(unittest.TestCase):
    def test_name_title_body_and_password_validation(self) -> None:
        self.assertEqual(validate_name("  미르엔  "), "미르엔")
        self.assertEqual(validate_title("  수집이 멈춰요  "), "수집이 멈춰요")
        self.assertEqual(validate_body("로그를 확인해 주세요."), "로그를 확인해 주세요.")
        self.assertEqual(validate_password("abcd"), "abcd")
        with self.assertRaises(ValueError):
            validate_name("http://x")
        with self.assertRaises(ValueError):
            validate_title("?")
        with self.assertRaises(ValueError):
            validate_body("")
        with self.assertRaises(ValueError):
            validate_password("12")

    def test_private_post_hides_content_until_password(self) -> None:
        store = MemoryBoardStore()
        svc = QnaService(store)
        created = svc.create_post("하렌", "세션 문의", "세션이 저장되지 않습니다.", "pass-1", private=True, ts=10)
        listed = svc.list_posts()[0]
        self.assertTrue(listed["locked"])
        self.assertEqual(listed["title"], LOCKED_TITLE)
        self.assertEqual(listed["body"], LOCKED_BODY)
        self.assertNotIn("세션이 저장되지 않습니다.", str(store.payload))
        stored = store.payload["posts"][0]
        self.assertIn("admin_body_sealed", stored)
        self.assertNotIn("admin_body_sealed", listed)
        opened = svc.unlock_post(created["post"]["id"], "pass-1")
        self.assertEqual(opened["post"]["title"], "세션 문의")
        self.assertEqual(opened["post"]["body"], "세션이 저장되지 않습니다.")
        with self.assertRaises(ValueError):
            svc.unlock_post(created["post"]["id"], "wrong")

    def test_edit_and_delete_require_password(self) -> None:
        svc = QnaService(MemoryBoardStore())
        created = svc.create_post("하렌", "엑셀 문의", "행이 비어 있습니다.", "pass-1", ts=10)
        post_id = created["post"]["id"]
        with self.assertRaises(ValueError):
            svc.update_post(post_id, "nope", "엑셀 문의", "다시 확인", private=False)
        updated = svc.update_post(post_id, "pass-1", "엑셀 재문의", "필터를 넓혔습니다.", private=False)
        self.assertEqual(updated["post"]["title"], "엑셀 재문의")
        answered = svc.add_answer(post_id, "실라", "조건을 확인해 보세요.", "reply-1", private=True, ts=11)
        answer_id = answered["post"]["answers"][0]["id"]
        self.assertTrue(answered["post"]["answers"][0]["locked"])
        opened = svc.unlock_answer(post_id, answer_id, "reply-1")
        self.assertEqual(opened["answer"]["body"], "조건을 확인해 보세요.")
        with self.assertRaises(ValueError):
            svc.delete_answer(post_id, answer_id, "bad")
        svc.delete_answer(post_id, answer_id, "reply-1")
        svc.delete_post(post_id, "pass-1")
        self.assertEqual(svc.list_posts(), [])

    def test_posts_answers_and_caps(self) -> None:
        svc = QnaService(MemoryBoardStore())
        created = svc.create_post("하렌", "로그인 세션", "세션 저장이 안 됩니다.", "pass-1", ts=10)
        post_id = created["post"]["id"]
        answered = svc.add_answer(post_id, "실라", "다시 로그인한 뒤 세션 저장을 눌러 보세요.", "pass-2", ts=11)
        self.assertEqual(len(answered["post"]["answers"]), 1)

        for i in range(MAX_ANSWERS - 1):
            svc.add_answer(post_id, "도렌", f"추가 답변 {i}", "pass-2", ts=20 + i)
        with self.assertRaises(ValueError):
            svc.add_answer(post_id, "도렌", "한 개 더", "pass-2", ts=99)

        bulk = QnaService(MemoryBoardStore())
        for i in range(MAX_POSTS + 3):
            bulk.create_post("미르엔", f"질문 {i:02d}", f"내용 {i}", "pass-1", ts=i)
        posts = bulk.list_posts()
        self.assertEqual(len(posts), MAX_POSTS)
        self.assertEqual(posts[0]["title"], f"질문 {MAX_POSTS + 2:02d}")

    def test_legacy_rows_stay_readable(self) -> None:
        board = normalize_payload(
            {
                "posts": [
                    {"id": "ok", "name": "하렌", "title": "정상 질문", "body": "내용", "ts": 2, "answers": []},
                    {"id": "bad", "name": "", "title": "제목", "body": "내용", "ts": 3},
                    "skip",
                ]
            }
        )
        self.assertEqual([post["id"] for post in board["posts"]], ["ok"])
        listed = QnaService(MemoryBoardStore(board)).list_posts()
        self.assertEqual(listed[0]["title"], "정상 질문")
        self.assertFalse(listed[0]["has_password"])

    def test_admin_can_read_private_post_and_reply(self) -> None:
        private_pem, public_pem = _ephemeral_pems()
        with patch.dict(os.environ, {"QNA_ADMIN_PUBLIC_KEY": public_pem}):
            store = MemoryBoardStore()
            svc = QnaService(store)
            created = svc.create_post("하렌", "비공개 제목", "비공개 본문입니다.", "pass-1", private=True, ts=10)
            post_id = created["post"]["id"]
            svc.add_answer(post_id, "실라", "비공개 답글입니다.", "reply-1", private=True, ts=11)
            listed = svc.list_posts()[0]
            self.assertEqual(listed["title"], LOCKED_TITLE)
            self.assertEqual(listed["answers"][0]["body"], LOCKED_BODY)
            self.assertNotIn("admin_body_sealed", listed)
            self.assertNotIn("admin_body_sealed", listed["answers"][0])
            opened = svc.list_admin_posts(private_pem)[0]
            self.assertFalse(opened["locked"])
            self.assertEqual(opened["title"], "비공개 제목")
            self.assertEqual(opened["body"], "비공개 본문입니다.")
            self.assertFalse(opened["answers"][0]["locked"])
            self.assertEqual(opened["answers"][0]["body"], "비공개 답글입니다.")
            self.assertNotIn("비공개 본문입니다.", str(svc.list_posts()))
            other_private, _public = _ephemeral_pems()
            with self.assertRaises(ValueError):
                svc.list_admin_posts(other_private)

    def test_admin_cannot_open_old_private_reply_without_admin_copy(self) -> None:
        private_pem, public_pem = _ephemeral_pems()
        with patch.dict(os.environ, {"QNA_ADMIN_PUBLIC_KEY": public_pem}):
            store = MemoryBoardStore()
            svc = QnaService(store)
            created = svc.create_post("하렌", "비공개 제목", "비공개 본문입니다.", "pass-1", private=True, ts=10)
            post_id = created["post"]["id"]
            svc.add_answer(post_id, "실라", "예전 비공개 답글", "reply-1", private=True, ts=11)
            stored = store.payload["posts"][0]["answers"][0]
            stored.pop("admin_body_sealed", None)
            store.save(store.payload)
            opened = QnaService(store).list_admin_posts(private_pem)[0]
            self.assertEqual(opened["body"], "비공개 본문입니다.")
            self.assertTrue(opened["answers"][0]["locked"])
            self.assertEqual(opened["answers"][0]["body"], ADMIN_MISSING_BODY)

    def test_admin_key_stays_in_local_data_dir(self) -> None:
        private_pem, public_pem = _ephemeral_pems()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"QNA_ADMIN_PUBLIC_KEY": public_pem, "BANDUS_PROJECT_ROOT": tmp, "QNA_ADMIN_PRIVATE_KEY": ""}):
                saved = save_admin_private_key(private_pem)
                self.assertEqual(saved, Path(tmp) / "qna-admin-private.pem")
                self.assertEqual(load_admin_private_key().strip(), private_pem.strip())
                self.assertFalse(saved.is_relative_to(Path(__file__).resolve().parents[1]))

    def test_admin_mail_contains_post_and_default_recipient(self) -> None:
        self.assertEqual(notify_recipient(), ADMIN_EMAIL)
        message = build_new_post_message(
            {"name": "하렌", "title": "수집 문의", "body": "버튼이 안 눌립니다.", "private": True}
        )
        self.assertEqual(message["To"], "lycian44@gmail.com")
        self.assertIn("버튼이 안 눌립니다.", message.get_content())
        self.assertIn("비공개", message.get_content())


class TestQnaApi(unittest.TestCase):
    def setUp(self) -> None:
        self._store_patch = patch("src.web.app.HybridBoardStore", MemoryBoardStore)
        self._store_patch.start()
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        self._store_patch.stop()

    def test_rejects_bad_question(self) -> None:
        resp = self.client.post(
            "/api/qna",
            json={"name": "???", "title": "질문", "body": "내용", "password": "pass"},
        )
        self.assertEqual(resp.status_code, 400)

    def test_create_list_private_and_reply(self) -> None:
        created = self.client.post(
            "/api/qna",
            json={
                "name": "하렌",
                "title": "엑셀이 비어요",
                "body": "수집 후 행이 없습니다.",
                "password": "pass-1",
                "private": True,
            },
        )
        self.assertEqual(created.status_code, 200, created.text)
        self.assertNotIn("mail_sent", created.json())
        self.assertNotIn("admin_body_sealed", created.json()["post"])
        post_id = created.json()["post"]["id"]
        listed = self.client.get("/api/qna")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["posts"][0]["title"], LOCKED_TITLE)
        self.assertNotIn("admin_body_sealed", listed.json()["posts"][0])
        self.assertNotIn("수집 후 행이 없습니다.", listed.text)
        unlocked = self.client.post(f"/api/qna/{post_id}/unlock", json={"password": "pass-1"})
        self.assertEqual(unlocked.status_code, 200, unlocked.text)
        self.assertEqual(unlocked.json()["post"]["body"], "수집 후 행이 없습니다.")
        answered = self.client.post(
            f"/api/qna/{post_id}/answers",
            json={"name": "실라", "body": "필터 조건을 넓혀 다시 실행해 보세요.", "password": "pass-2"},
        )
        self.assertEqual(answered.status_code, 200, answered.text)
        missing = self.client.post(
            "/api/qna/missing/answers",
            json={"name": "실라", "body": "없는 질문", "password": "pass-2"},
        )
        self.assertEqual(missing.status_code, 400)
