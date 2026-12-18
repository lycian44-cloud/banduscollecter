from __future__ import annotations

import unittest

from src.minigames.tactics.campaign import Campaign
from src.minigames.tactics.maps import MAP_FACTORIES, road_ambush
from src.minigames.tactics.rules import Battle


class TestTacticsRules(unittest.TestCase):
    def setUp(self) -> None:
        battle_map, units = road_ambush()
        self.battle = Battle(battle_map, units)

    def test_turn_order_prefers_speed_then_allies(self) -> None:
        first = self.battle.current()
        self.assertIsNotNone(first)
        assert first is not None
        speeds = [self.battle.unit_by_id(uid).spd for uid in self.battle.turn_queue]
        self.assertEqual(speeds, sorted(speeds, reverse=True))
        self.assertEqual(first.spd, max(u.spd for u in self.battle.living()))

    def test_cannot_walk_through_walls_or_units(self) -> None:
        haren = self.battle.unit_by_id("haren")
        assert haren is not None
        tiles = self.battle.reachable(haren)
        self.assertIn((0, 7), tiles)
        self.assertNotIn((4, 0), tiles)  # wall on first map
        occupied = (1, 6)  # miren start
        self.assertNotIn(occupied, tiles)

    def test_move_then_attack(self) -> None:
        actor = self.battle.current()
        assert actor is not None
        if actor.team != "ally":
            self.battle.run_enemy_turn()
            actor = self.battle.current()
        assert actor is not None
        start = (actor.x, actor.y)
        dest = next(pos for pos in self.battle.reachable(actor) if pos != start)
        self.battle.move(actor, dest[0], dest[1])
        self.assertEqual((actor.x, actor.y), dest)
        with self.assertRaises(ValueError):
            self.battle.move(actor, start[0], start[1])

    def test_attack_requires_range_and_ends_action(self) -> None:
        # Force an ally next to an enemy for a deterministic strike.
        sila = self.battle.unit_by_id("sila")
        foe = self.battle.unit_by_id("r1")
        assert sila is not None and foe is not None
        sila.x, sila.y = 5, 2
        foe.x, foe.y = 5, 1
        self.battle.turn_queue = ["sila"]
        self.battle.queue_index = 0
        self.battle.moved = False
        self.battle.acted = False
        hp = foe.hp
        dmg = self.battle.attack(sila, foe)
        self.assertGreaterEqual(dmg, 1)
        self.assertEqual(foe.hp, hp - dmg)
        self.assertTrue(self.battle.acted)
        with self.assertRaises(ValueError):
            self.battle.attack(sila, foe)

    def test_inspire_heals_nearby_allies(self) -> None:
        miren = self.battle.unit_by_id("miren")
        haren = self.battle.unit_by_id("haren")
        assert miren is not None and haren is not None
        haren.hp = 10
        self.battle.turn_queue = ["miren"]
        self.battle.queue_index = 0
        self.battle.acted = False
        self.battle.use_skill(miren)
        self.assertGreater(haren.hp, 10)
        self.assertFalse(miren.skill_ready)

    def test_winner_when_enemies_fall(self) -> None:
        for unit in self.battle.living("enemy"):
            unit.hp = 0
            unit.alive = False
        self.assertEqual(self.battle.winner(), "ally")

    def test_lose_when_allies_fall(self) -> None:
        for unit in self.battle.living("ally"):
            unit.hp = 0
            unit.alive = False
        self.assertEqual(self.battle.winner(), "enemy")

    def test_campaign_progress_and_score(self) -> None:
        campaign = Campaign()
        self.assertEqual(campaign.phase, "story")
        campaign.continue_story()
        self.assertEqual(campaign.phase, "battle")
        assert campaign.battle is not None
        for unit in campaign.battle.living("enemy"):
            unit.alive = False
            unit.hp = 0
        campaign.note_battle_end()
        self.assertEqual(campaign.maps_cleared, 1)
        self.assertEqual(campaign.phase, "story")
        self.assertGreater(campaign.score(), 0)

    def test_campaign_loss(self) -> None:
        campaign = Campaign()
        campaign.continue_story()
        assert campaign.battle is not None
        for unit in campaign.battle.living("ally"):
            unit.alive = False
            unit.hp = 0
        campaign.note_battle_end()
        self.assertEqual(campaign.phase, "lost")
        self.assertTrue(campaign.finished())
        self.assertGreaterEqual(campaign.score(), 0)

    def test_no_unit_starts_trapped(self) -> None:
        for factory in MAP_FACTORIES:
            battle_map, units = factory()
            battle = Battle(battle_map, units)
            for unit in battle.units:
                self.assertGreater(
                    len(battle.reachable(unit)),
                    1,
                    msg=f"{factory.__name__}:{unit.uid} starts trapped",
                )
