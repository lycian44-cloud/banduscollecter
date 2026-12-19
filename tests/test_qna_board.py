from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.qna.board import (
    MAX_ANSWERS,
    MAX_POSTS,
    MemoryBoardStore,
    QnaService,
    normalize_payload,
    validate_body,
    validate_name,
    validate_title,
)
from src.web.app import create_app


class TestQnaRules(unittest.TestCase):
    def test_name_title_and_body_validation(self) -> None:
        self.assertEqual(validate_name("  미르엔  "), "미르엔")
        self.assertEqual(validate_title("  수집이 멈춰요  "), "수집이 멈춰요")
        self.assertEqual(validate_body("로그를 확인해 주세요."), "로그를 확인해 주세요.")
        with self.assertRaises(ValueError):
            validate_name("http://x")
        with self.assertRaises(ValueError):
            validate_title("?")
        with self.assertRaises(ValueError):
            validate_body("")
        with self.assertRaises(ValueError):
            validate_body("가" * 2001)

    def test_posts_answers_and_caps(self) -> None:
        svc = QnaService(MemoryBoardStore())
        created = svc.create_post("하렌", "로그인 세션", "세션 저장이 안 됩니다.", ts=10)
        post_id = created["post"]["id"]
        answered = svc.add_answer(post_id, "실라", "다시 로그인한 뒤 세션 저장을 눌러 보세요.", ts=11)
        self.assertEqual(len(answered["post"]["answers"]), 1)
        self.assertEqual(svc.list_posts()[0]["title"], "로그인 세션")

        for i in range(MAX_ANSWERS - 1):
            svc.add_answer(post_id, "도렌", f"추가 답변 {i}", ts=20 + i)
        with self.assertRaises(ValueError):
            svc.add_answer(post_id, "도렌", "한 개 더", ts=99)

        board = MemoryBoardStore()
        bulk = QnaService(board)
        for i in range(MAX_POSTS + 3):
            bulk.create_post("미르엔", f"질문 {i:02d}", f"내용 {i}", ts=i)
        posts = bulk.list_posts()
        self.assertEqual(len(posts), MAX_POSTS)
        self.assertEqual(posts[0]["title"], f"질문 {MAX_POSTS + 2:02d}")

    def test_invalid_rows_are_dropped(self) -> None:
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


class TestQnaApi(unittest.TestCase):
    def setUp(self) -> None:
        self._store_patch = patch("src.web.app.HybridBoardStore", MemoryBoardStore)
        self._store_patch.start()
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        self._store_patch.stop()

    def test_rejects_bad_question(self) -> None:
        resp = self.client.post("/api/qna", json={"name": "???", "title": "질문", "body": "내용"})
        self.assertEqual(resp.status_code, 400)

    def test_create_list_and_answer(self) -> None:
        created = self.client.post(
            "/api/qna",
            json={"name": "하렌", "title": "엑셀이 비어요", "body": "수집 후 행이 없습니다."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        post_id = created.json()["post"]["id"]
        answered = self.client.post(
            f"/api/qna/{post_id}/answers",
            json={"name": "실라", "body": "필터 조건을 넓혀 다시 실행해 보세요."},
        )
        self.assertEqual(answered.status_code, 200, answered.text)
        listed = self.client.get("/api/qna")
        self.assertEqual(listed.status_code, 200)
        posts = listed.json()["posts"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["answers"][0]["name"], "실라")

        missing = self.client.post(
            "/api/qna/missing/answers",
            json={"name": "실라", "body": "없는 질문"},
        )
        self.assertEqual(missing.status_code, 400)
