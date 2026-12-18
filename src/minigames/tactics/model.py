from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Unit:
    uid: str
    name: str
    role: str
    team: str
    x: int
    y: int
    hp: int
    max_hp: int
    atk: int
    defense: int
    move: int
    rng: int
    spd: int
    skill: str
    skill_name: str
    alive: bool = True
    skill_ready: bool = True
    guarding: bool = False

    def clone(self) -> "Unit":
        return Unit(**self.__dict__)


@dataclass
class BattleMap:
    name: str
    width: int
    height: int
    tiles: list[list[str]]
    heights: list[list[int]]
    blocked: set[tuple[int, int]] = field(default_factory=set)

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def walkable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and (x, y) not in self.blocked

    def height_at(self, x: int, y: int) -> int:
        if not self.in_bounds(x, y):
            return 0
        return int(self.heights[y][x])

    def tile_at(self, x: int, y: int) -> str:
        if not self.in_bounds(x, y):
            return "#"
        return self.tiles[y][x]

    def move_cost(self, x: int, y: int) -> int:
        tile = self.tile_at(x, y)
        if tile == "m":
            return 2
        return 1

    def defense_bonus(self, x: int, y: int) -> int:
        return 1 if self.tile_at(x, y) == "f" else 0


def manhattan(ax: int, ay: int, bx: int, by: int) -> int:
    return abs(ax - bx) + abs(ay - by)
