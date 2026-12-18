from __future__ import annotations

import unittest

from src.minigames.tactics.campaign import BATTLE_COUNT, Campaign
from src.minigames.tactics.maps import MAP_FACTORIES, gate_road, reed_marsh
from src.minigames.tactics.rules import Battle


def _autoplay_battle(battle: Battle, limit: int = 280) -> str | None:
    steps = 0
    while battle.winner() is None and steps < limit:
        cur = battle.current()
        if cur is None:
            break
        if cur.team == "enemy":
            battle.run_enemy_turn()
        else:
            target = battle._nearest_foe(cur)
            if target is None:
                battle.wait()
                battle.end_turn()
            else:
                if cur.skill_ready and cur.skill == "inspire":
                    battle.use_skill(cur)
                elif (
                    cur.skill_ready
                    and cur.skill in {"pierce", "lantern"}
                    and battle.in_range(cur, target, max(cur.rng, 3) if cur.skill == "lantern" else cur.rng + 1)
                ):
                    battle.use_skill(cur, target)
                else:
                    if not battle.in_range(cur, target):
                        dest = battle._best_step_toward(cur, target)
                        if dest and dest != (cur.x, cur.y) and battle.can_move(cur, dest[0], dest[1]):
                            battle.move(cur, dest[0], dest[1])
                    target = battle._nearest_foe(cur)
                    if target is not None and cur.skill_ready and cur.skill == "bash" and battle.can_attack(cur, target):
                        battle.use_skill(cur, target)
                    elif target is not None and battle.can_attack(cur, target):
                        battle.attack(cur, target)
                    elif not battle.acted:
                        battle.wait()
                battle.end_turn()
        steps += 1
    return battle.winner()


class TestTacticsRules(unittest.TestCase):
    def setUp(self) -> None:
        battle_map, units = gate_road()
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
        self.assertIn((haren.x, haren.y), tiles)
        self.assertNotIn((4, 0), tiles)
        occupied = (1, 8)
        self.assertNotIn(occupied, tiles)

    def test_move_then_attack(self) -> None:
        actor = self.battle.current()
        assert actor is not None
        guard = 0
        while actor.team != "ally" and guard < 8:
            self.battle.run_enemy_turn()
            actor = self.battle.current()
            assert actor is not None
            guard += 1
        start = (actor.x, actor.y)
        dest = next(pos for pos in self.battle.reachable(actor) if pos != start)
        self.battle.move(actor, dest[0], dest[1])
        self.assertEqual((actor.x, actor.y), dest)
        with self.assertRaises(ValueError):
            self.battle.move(actor, start[0], start[1])

    def test_attack_requires_range_and_ends_action(self) -> None:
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

    def test_mud_costs_extra_movement(self) -> None:
        battle_map, units = reed_marsh()
        battle = Battle(battle_map, units)
        sila = battle.unit_by_id("sila")
        assert sila is not None
        # Place the archer on a road tile beside mud and confirm mud is reachable only with enough move.
        sila.x, sila.y = 4, 2
        sila.move = 1
        tiles = battle.reachable(sila)
        mud = (4, 3)
        self.assertEqual(battle.map.tile_at(*mud), "m")
        self.assertNotIn(mud, tiles)
        sila.move = 2
        self.assertIn(mud, battle.reachable(sila))

    def test_forest_adds_defense(self) -> None:
        battle_map, units = reed_marsh()
        battle = Battle(battle_map, units)
        sila = battle.unit_by_id("sila")
        foe = battle.unit_by_id("s1")
        assert sila is not None and foe is not None
        sila.x, sila.y = 3, 2
        foe.x, foe.y = 4, 1
        self.assertEqual(battle.map.tile_at(4, 1), "f")
        open_dmg = battle._damage(sila, foe, sila.atk)
        foe.x, foe.y = 3, 2
        # Recompute against the same unit after moving the target onto forest if possible.
        foe.x, foe.y = 4, 1
        forest_dmg = battle._damage(sila, foe, sila.atk)
        foe.x, foe.y = 4, 2
        plain_dmg = battle._damage(sila, foe, sila.atk)
        self.assertLessEqual(forest_dmg, plain_dmg)
        self.assertGreaterEqual(open_dmg, 1)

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

    def test_campaign_opening_and_progress(self) -> None:
        campaign = Campaign()
        self.assertEqual(campaign.phase, "story")
        self.assertEqual(campaign.title(), "성문을 나서며")
        campaign.continue_story()
        self.assertEqual(campaign.title(), "네 사람의 자리")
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
        campaign.continue_story()
        assert campaign.battle is not None
        for unit in campaign.battle.living("ally"):
            unit.alive = False
            unit.hp = 0
        campaign.note_battle_end()
        self.assertEqual(campaign.phase, "lost")
        self.assertTrue(campaign.finished())
        self.assertGreaterEqual(campaign.score(), 0)

    def test_campaign_can_be_won(self) -> None:
        campaign = Campaign()
        guard = 0
        while not campaign.finished() and guard < 40:
            guard += 1
            if campaign.phase == "story":
                campaign.continue_story()
                continue
            assert campaign.battle is not None
            winner = _autoplay_battle(campaign.battle)
            self.assertEqual(winner, "ally", msg=campaign.battle.map.name)
            campaign.note_battle_end()
        self.assertEqual(campaign.maps_cleared, BATTLE_COUNT)
        if campaign.phase == "story":
            campaign.continue_story()
        self.assertEqual(campaign.phase, "won")
        self.assertGreater(campaign.score(), 3000)

    def test_six_battles_and_party_roles(self) -> None:
        self.assertEqual(len(MAP_FACTORIES), 6)
        self.assertEqual(BATTLE_COUNT, 6)
        _battle_map, units = gate_road()
        roles = {u.role for u in units if u.team == "ally"}
        self.assertEqual(roles, {"길노래꾼", "가도지기", "활잡이", "등불지기"})
        enemy_roles = {u.role for factory in MAP_FACTORIES for u in factory()[1] if u.team == "enemy"}
        self.assertGreaterEqual(len(enemy_roles), 5)

    def test_no_unit_starts_trapped(self) -> None:
        for factory in MAP_FACTORIES:
            battle_map, units = factory()
            battle = Battle(battle_map, units)
            for unit in battle.units:
                self.assertTrue(battle.map.walkable(unit.x, unit.y), msg=f"{factory.__name__}:{unit.uid}")
                self.assertGreater(
                    len(battle.reachable(unit)),
                    1,
                    msg=f"{factory.__name__}:{unit.uid} starts trapped",
                )
