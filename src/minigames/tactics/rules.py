from __future__ import annotations

import heapq

from src.minigames.tactics.model import BattleMap, Unit, manhattan

_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class Battle:
    def __init__(self, battle_map: BattleMap, units: list[Unit]) -> None:
        self.map = battle_map
        self.units = [u.clone() for u in units]
        self.turn_queue: list[str] = []
        self.queue_index = 0
        self.moved = False
        self.acted = False
        self.turns_used = 0
        self.log: list[str] = []
        self.inspired: set[str] = set()
        self._rebuild_queue()

    def unit_by_id(self, uid: str) -> Unit | None:
        for unit in self.units:
            if unit.uid == uid:
                return unit
        return None

    def unit_at(self, x: int, y: int) -> Unit | None:
        for unit in self.units:
            if unit.alive and unit.x == x and unit.y == y:
                return unit
        return None

    def living(self, team: str | None = None) -> list[Unit]:
        out = [u for u in self.units if u.alive]
        if team is None:
            return out
        return [u for u in out if u.team == team]

    def current(self) -> Unit | None:
        if not self.turn_queue:
            return None
        uid = self.turn_queue[self.queue_index % len(self.turn_queue)]
        unit = self.unit_by_id(uid)
        if unit is None or not unit.alive:
            return None
        return unit

    def winner(self) -> str | None:
        if not self.living("enemy"):
            return "ally"
        if not self.living("ally"):
            return "enemy"
        return None

    def reachable(self, unit: Unit) -> set[tuple[int, int]]:
        if not unit.alive:
            return set()
        best = {(unit.x, unit.y): 0}
        heap: list[tuple[int, int, int]] = [(0, unit.x, unit.y)]
        while heap:
            dist, x, y = heapq.heappop(heap)
            if dist != best.get((x, y)):
                continue
            for dx, dy in _DIRS:
                nx, ny = x + dx, y + dy
                if not self.map.walkable(nx, ny):
                    continue
                occupant = self.unit_at(nx, ny)
                if occupant is not None and occupant.uid != unit.uid:
                    continue
                step = self.map.move_cost(nx, ny)
                nd = dist + step
                if nd > unit.move:
                    continue
                if nd < best.get((nx, ny), 10**9):
                    best[(nx, ny)] = nd
                    heapq.heappush(heap, (nd, nx, ny))
        return set(best.keys())

    def can_move(self, unit: Unit, x: int, y: int) -> bool:
        if self.moved or not unit.alive:
            return False
        if self.current() is None or self.current().uid != unit.uid:
            return False
        return (x, y) in self.reachable(unit)

    def move(self, unit: Unit, x: int, y: int) -> None:
        if not self.can_move(unit, x, y):
            raise ValueError("이동할 수 없는 칸입니다.")
        unit.x, unit.y = x, y
        self.moved = True
        self.log.append(f"{unit.name} 이동 ({x},{y})")

    def in_range(self, actor: Unit, target: Unit, rng: int | None = None) -> bool:
        reach = actor.rng if rng is None else rng
        return manhattan(actor.x, actor.y, target.x, target.y) <= reach

    def can_attack(self, actor: Unit, target: Unit) -> bool:
        if self.acted or not actor.alive or not target.alive:
            return False
        if actor.team == target.team:
            return False
        if self.current() is None or self.current().uid != actor.uid:
            return False
        return self.in_range(actor, target)

    def attack(self, actor: Unit, target: Unit, power: int | None = None) -> int:
        if not self.can_attack(actor, target) and power is None:
            raise ValueError("공격할 수 없습니다.")
        dmg = self._damage(actor, target, actor.atk if power is None else power)
        self._apply_damage(target, dmg)
        self.acted = True
        self.log.append(f"{actor.name} → {target.name} {dmg} 피해")
        return dmg

    def can_skill(self, actor: Unit) -> bool:
        if self.acted or not actor.alive or not actor.skill_ready:
            return False
        current = self.current()
        return current is not None and current.uid == actor.uid

    def use_skill(self, actor: Unit, target: Unit | None = None) -> str:
        if not self.can_skill(actor):
            raise ValueError("지금은 기술을 쓸 수 없습니다.")
        skill = actor.skill
        if skill == "inspire":
            healed = 0
            for ally in self.living("ally"):
                if manhattan(actor.x, actor.y, ally.x, ally.y) <= 2:
                    before = ally.hp
                    ally.hp = min(ally.max_hp, ally.hp + 5)
                    healed += ally.hp - before
                    self.inspired.add(ally.uid)
            actor.skill_ready = False
            self.acted = True
            msg = f"{actor.name}의 북돋움, 회복 {healed}"
            self.log.append(msg)
            return msg
        if skill == "bash":
            if target is None or not self.can_attack(actor, target):
                raise ValueError("방패치기 대상이 없습니다.")
            dmg = self._damage(actor, target, actor.atk + 2)
            self._apply_damage(target, dmg)
            if target.alive:
                self._knockback(actor, target)
            actor.skill_ready = False
            self.acted = True
            msg = f"{actor.name}의 방패치기 {dmg}"
            self.log.append(msg)
            return msg
        if skill == "pierce":
            if target is None or target.team == actor.team or not target.alive:
                raise ValueError("꿰뚫기 대상이 없습니다.")
            if not self.in_range(actor, target, actor.rng + 1):
                raise ValueError("사거리 밖입니다.")
            dmg = self._damage(actor, target, actor.atk + 3)
            self._apply_damage(target, dmg)
            actor.skill_ready = False
            self.acted = True
            msg = f"{actor.name}의 꿰뚫기 {dmg}"
            self.log.append(msg)
            return msg
        if skill == "lantern":
            if target is None or target.team == actor.team or not target.alive:
                raise ValueError("등불 대상이 없습니다.")
            if not self.in_range(actor, target, max(actor.rng, 3)):
                raise ValueError("사거리 밖입니다.")
            bonus = 2 if self.map.tile_at(target.x, target.y) == "f" else 1
            dmg = self._damage(actor, target, actor.atk + bonus)
            self._apply_damage(target, dmg)
            actor.skill_ready = False
            self.acted = True
            msg = f"{actor.name}의 등불 {dmg}"
            self.log.append(msg)
            return msg
        if skill == "breath":
            hits = 0
            for foe in list(self.living("ally" if actor.team == "enemy" else "enemy")):
                if self.in_range(actor, foe, 2):
                    dmg = self._damage(actor, foe, actor.atk + 1)
                    self._apply_damage(foe, dmg)
                    hits += 1
            actor.skill_ready = False
            self.acted = True
            msg = f"{actor.name}의 잿숨결, {hits}명 피격"
            self.log.append(msg)
            return msg
        if target is None or not self.can_attack(actor, target):
            raise ValueError("스킬 대상이 없습니다.")
        dmg = self._damage(actor, target, actor.atk + 1)
        self._apply_damage(target, dmg)
        actor.skill_ready = False
        self.acted = True
        msg = f"{actor.name}의 {actor.skill_name} {dmg}"
        self.log.append(msg)
        return msg

    def wait(self) -> None:
        current = self.current()
        if current is None:
            return
        current.guarding = True
        self.acted = True
        self.moved = True
        self.log.append(f"{current.name} 대기")

    def end_turn(self) -> None:
        if self.winner():
            return
        current = self.current()
        if current is not None:
            current.guarding = False if current.team == "enemy" else current.guarding
        self.turns_used += 1
        self.moved = False
        self.acted = False
        self._advance_queue()

    def run_enemy_turn(self) -> None:
        actor = self.current()
        if actor is None or actor.team != "enemy" or self.winner():
            return
        target = self._nearest_foe(actor)
        if target is None:
            self.wait()
            self.end_turn()
            return
        if actor.skill == "breath" and actor.skill_ready:
            nearby = [u for u in self.living("ally") if self.in_range(actor, u, 2)]
            if len(nearby) >= 1 and manhattan(actor.x, actor.y, target.x, target.y) <= 2:
                self.use_skill(actor)
                self.end_turn()
                return
        if not self.in_range(actor, target):
            dest = self._best_step_toward(actor, target)
            if dest is not None and dest != (actor.x, actor.y):
                self.move(actor, dest[0], dest[1])
        target = self._nearest_foe(actor)
        if target is not None and self.can_attack(actor, target):
            self.attack(actor, target)
        elif not self.acted:
            self.wait()
        self.end_turn()

    def surviving_ally_hp(self) -> int:
        return sum(u.hp for u in self.living("ally"))

    def _rebuild_queue(self) -> None:
        living = [u for u in self.units if u.alive]
        living.sort(key=lambda u: (-u.spd, 0 if u.team == "ally" else 1, u.uid))
        self.turn_queue = [u.uid for u in living]
        if self.queue_index >= len(self.turn_queue):
            self.queue_index = 0
        self._skip_dead()

    def _advance_queue(self) -> None:
        if not self.living():
            return
        self._rebuild_queue()
        if not self.turn_queue:
            return
        self.queue_index = (self.queue_index + 1) % len(self.turn_queue)
        self._skip_dead()

    def _skip_dead(self) -> None:
        if not self.turn_queue:
            return
        for _ in range(len(self.turn_queue)):
            unit = self.unit_by_id(self.turn_queue[self.queue_index])
            if unit is not None and unit.alive:
                unit.guarding = False
                return
            self.queue_index = (self.queue_index + 1) % len(self.turn_queue)

    def _damage(self, actor: Unit, target: Unit, power: int) -> int:
        high = 1 if self.map.height_at(actor.x, actor.y) > self.map.height_at(target.x, target.y) else 0
        inspire = 2 if actor.uid in self.inspired else 0
        guard = 2 if target.guarding else 0
        cover = self.map.defense_bonus(target.x, target.y)
        raw = power + high + inspire - (target.defense // 2) - guard - cover
        return max(1, raw)

    def _apply_damage(self, target: Unit, dmg: int) -> None:
        target.hp -= dmg
        if target.hp <= 0:
            target.hp = 0
            target.alive = False
            self.log.append(f"{target.name} 쓰러짐")

    def _knockback(self, actor: Unit, target: Unit) -> None:
        dx = 0 if target.x == actor.x else (1 if target.x > actor.x else -1)
        dy = 0 if target.y == actor.y else (1 if target.y > actor.y else -1)
        nx, ny = target.x + dx, target.y + dy
        if self.map.walkable(nx, ny) and self.unit_at(nx, ny) is None:
            target.x, target.y = nx, ny

    def _nearest_foe(self, actor: Unit) -> Unit | None:
        foes = self.living("ally" if actor.team == "enemy" else "enemy")
        if not foes:
            return None
        foes.sort(key=lambda u: (manhattan(actor.x, actor.y, u.x, u.y), u.hp, u.uid))
        return foes[0]

    def _best_step_toward(self, actor: Unit, target: Unit) -> tuple[int, int] | None:
        options = self.reachable(actor)
        if not options:
            return None
        ranked = sorted(
            options,
            key=lambda pos: (manhattan(pos[0], pos[1], target.x, target.y), pos[0], pos[1]),
        )
        return ranked[0]
