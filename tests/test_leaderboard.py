from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.minigames.leaderboard import (
    LeaderboardService,
    MemoryScoreStore,
    apply_score,
    empty_board,
    trim_top,
    validate_name,
    validate_score,
)
from src.web.app import create_app


class TestLeaderboardRules(unittest.TestCase):
    def test_name_validation(self) -> None:
        self.assertEqual(validate_name("  미르엔  "), "미르엔")
        self.assertEqual(validate_name("Road_7"), "Road_7")
        with self.assertRaises(ValueError):
            validate_name("")
        with self.assertRaises(ValueError):
            validate_name("this-name-is-way-too-long")
        with self.assertRaises(ValueError):
            validate_name("http://x")
        with self.assertRaises(ValueError):
            validate_name("<script>")

    def test_score_validation(self) -> None:
        self.assertEqual(validate_score("tap_rush", 12), 12)
        self.assertEqual(validate_score("tap_rush", "8"), 8)
        with self.assertRaises(ValueError):
            validate_score("tap_rush", 12.5)
        with self.assertRaises(ValueError):
            validate_score("tap_rush", -1)
        with self.assertRaises(ValueError):
            validate_score("green_catch", 10000)
        with self.assertRaises(ValueError):
            validate_score("nope", 1)

    def test_trim_keeps_top_10(self) -> None:
        rows = [{"name": f"P{i}", "score": i, "ts": i} for i in range(15)]
        top = trim_top("red_dodge", rows)
        self.assertEqual(len(top), 10)
        self.assertEqual([r["score"] for r in top], list(range(14, 4, -1)))

    def test_apply_score_drops_eleventh(self) -> None:
        board = empty_board()
        for i in range(10):
            board, _entry, ranked = apply_score(board, "green_catch", f"N{i}", 10 + i, ts=i)
            self.assertTrue(ranked)
        board, _entry, ranked = apply_score(board, "green_catch", "Low", 1, ts=99)
        self.assertFalse(ranked)
        self.assertEqual(len(board["games"]["green_catch"]), 10)
        names = [row["name"] for row in board["games"]["green_catch"]]
        self.assertNotIn("Low", names)

    def test_invalid_rows_are_stripped_on_trim(self) -> None:
        rows = [
            {"name": "ok", "score": 5, "ts": 1},
            {"name": "", "score": 99, "ts": 2},
            {"name": "bad", "score": "nope", "ts": 3},
            "skip",
        ]
        top = trim_top("tap_rush", rows)
        self.assertEqual(top, [{"name": "ok", "score": 5, "ts": 1}])

    def test_service_submit_and_top(self) -> None:
        svc = LeaderboardService(MemoryScoreStore())
        svc.submit("ash_road", "하렌", 1800)
        svc.submit("ash_road", "실라", 2200)
        top = svc.top("ash_road")
        self.assertEqual(top[0]["name"], "실라")
        self.assertEqual(len(top), 2)


class TestLeaderboardApi(unittest.TestCase):
    def setUp(self) -> None:
        self._store_patch = patch("src.web.app.HybridScoreStore", MemoryScoreStore)
        self._store_patch.start()
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        self._store_patch.stop()

    def test_rejects_bad_name_and_score(self) -> None:
        bad_name = self.client.post(
            "/api/minigames/scores",
            json={"game": "green_catch", "name": "???", "score": 3},
        )
        self.assertEqual(bad_name.status_code, 400)
        bad_score = self.client.post(
            "/api/minigames/scores",
            json={"game": "green_catch", "name": "테스터", "score": 999999},
        )
        self.assertEqual(bad_score.status_code, 400)

    def test_unknown_game(self) -> None:
        resp = self.client.get("/api/minigames/scores/not_real")
        self.assertEqual(resp.status_code, 400)

    def test_submit_validates_and_trims_via_api(self) -> None:
        for i in range(12):
            resp = self.client.post(
                "/api/minigames/scores",
                json={"game": "red_dodge", "name": f"P{i}", "score": i},
            )
            self.assertEqual(resp.status_code, 200, resp.text)
        listed = self.client.get("/api/minigames/scores/red_dodge")
        self.assertEqual(listed.status_code, 200)
        scores = listed.json()["scores"]
        self.assertEqual(len(scores), 10)
        self.assertEqual(scores[0]["score"], 11)
        self.assertEqual(scores[-1]["score"], 2)
