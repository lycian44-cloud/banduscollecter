from __future__ import annotations

import unittest

from src.minigames.scoring import clamp_score, tactics_campaign_score


class TestMinigameScoring(unittest.TestCase):
    def test_clamp_score_bounds(self) -> None:
        self.assertEqual(clamp_score("green_catch", -3), 0)
        self.assertEqual(clamp_score("green_catch", 12), 12)
        self.assertEqual(clamp_score("green_catch", 50_000), 9999)

    def test_unknown_game_rejected(self) -> None:
        with self.assertRaises(ValueError):
            clamp_score("not_a_game", 1)

    def test_tactics_score_rewards_clear_and_survival(self) -> None:
        low = tactics_campaign_score(maps_cleared=1, surviving_hp=10, turns_used=40, campaign_won=False)
        high = tactics_campaign_score(maps_cleared=6, surviving_hp=80, turns_used=40, campaign_won=True)
        self.assertGreater(high, low)
        self.assertGreaterEqual(high, 3000)
        self.assertLessEqual(high, 20000)

    def test_tactics_partial_progress_still_scores(self) -> None:
        score = tactics_campaign_score(maps_cleared=2, surviving_hp=0, turns_used=180, campaign_won=False)
        self.assertEqual(score, 1600)
