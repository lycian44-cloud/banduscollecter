from __future__ import annotations

from src.minigames.tactics.model import BattleMap, Unit

# Terrain: . road, , grass, # wall, ~ water, ^ ridge


def _parse(name: str, rows: list[str]) -> BattleMap:
    height = len(rows)
    width = len(rows[0])
    tiles: list[list[str]] = []
    heights: list[list[int]] = []
    blocked: set[tuple[int, int]] = set()
    for y, row in enumerate(rows):
        if len(row) != width:
            raise ValueError(f"ragged map {name}")
        tile_row: list[str] = []
        height_row: list[int] = []
        for x, ch in enumerate(row):
            tile_row.append(ch)
            if ch == "#":
                blocked.add((x, y))
                height_row.append(1)
            elif ch == "~":
                blocked.add((x, y))
                height_row.append(0)
            elif ch == "^":
                height_row.append(2)
            elif ch == ",":
                height_row.append(1)
            else:
                height_row.append(0)
        tiles.append(tile_row)
        heights.append(height_row)
    return BattleMap(name=name, width=width, height=height, tiles=tiles, heights=heights, blocked=blocked)


def road_ambush() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "잿길 매복",
        [
            ",,..##..",
            ",......,",
            "..^..,,.",
            "........",
            "..,,^...",
            "........",
            ",......,",
            ",,....,,",
        ],
    )
    units = [
        _ally("miren", "미르엔", "길노래꾼", 1, 6, 24, 6, 2, 3, 2, 11, "inspire", "북돋움"),
        _ally("haren", "하렌", "가도지기", 0, 7, 32, 8, 4, 3, 1, 8, "bash", "방패치기"),
        _ally("sila", "실라", "활잡이", 2, 7, 22, 7, 2, 3, 3, 10, "pierce", "꿰뚫기"),
        _enemy("r1", "길목 약탈자", 5, 1, 16, 6, 2, 3, 1, 9),
        _enemy("r2", "길목 약탈자", 6, 0, 16, 6, 2, 3, 1, 8),
        _enemy("r3", "돌팔매꾼", 7, 2, 14, 5, 1, 3, 2, 10),
    ]
    return battle_map, units


def milestone_bridge() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "이정표 다리",
        [
            ",,~~~~,,",
            ",,....,,",
            "...^^...",
            "..#..#..",
            "...^^...",
            ",,....,,",
            ",,~~~~,,",
            ",,....,,",
        ],
    )
    units = [
        _ally("miren", "미르엔", "길노래꾼", 2, 7, 24, 6, 2, 3, 2, 11, "inspire", "북돋움"),
        _ally("haren", "하렌", "가도지기", 4, 7, 32, 8, 4, 3, 1, 8, "bash", "방패치기"),
        _ally("sila", "실라", "활잡이", 0, 7, 22, 7, 2, 3, 3, 10, "pierce", "꿰뚫기"),
        _enemy("b1", "다리 파수", 2, 1, 18, 6, 3, 3, 1, 8),
        _enemy("b2", "다리 파수", 5, 1, 18, 6, 3, 3, 1, 7),
        _enemy("b3", "징수꾼", 0, 0, 14, 5, 2, 2, 2, 11),
        _enemy("b4", "징수꾼", 7, 0, 14, 5, 2, 2, 2, 10),
    ]
    return battle_map, units


def keep_courtyard() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "폐성 안뜰",
        [
            "##^^^^##",
            "#......#",
            "#.^,,^.#",
            "........",
            "#......#",
            "#.^,,^.#",
            "#......#",
            "##....##",
        ],
    )
    units = [
        _ally("miren", "미르엔", "길노래꾼", 3, 7, 26, 7, 2, 3, 2, 11, "inspire", "북돋움"),
        _ally("haren", "하렌", "가도지기", 4, 7, 34, 9, 4, 3, 1, 8, "bash", "방패치기"),
        _ally("sila", "실라", "활잡이", 2, 7, 24, 8, 2, 3, 3, 10, "pierce", "꿰뚫기"),
        _enemy("k1", "폐성 창병", 1, 4, 16, 6, 3, 3, 1, 8),
        _enemy("k2", "폐성 창병", 6, 4, 16, 6, 3, 3, 1, 8),
        _enemy("wyrm", "잠든 비늘", 3, 1, 34, 8, 4, 3, 2, 6, skill="breath", skill_name="잿숨결"),
    ]
    return battle_map, units


def _ally(
    uid: str,
    name: str,
    role: str,
    x: int,
    y: int,
    hp: int,
    atk: int,
    defense: int,
    move: int,
    rng: int,
    spd: int,
    skill: str,
    skill_name: str,
) -> Unit:
    return Unit(
        uid=uid,
        name=name,
        role=role,
        team="ally",
        x=x,
        y=y,
        hp=hp,
        max_hp=hp,
        atk=atk,
        defense=defense,
        move=move,
        rng=rng,
        spd=spd,
        skill=skill,
        skill_name=skill_name,
    )


def _enemy(
    uid: str,
    name: str,
    x: int,
    y: int,
    hp: int,
    atk: int,
    defense: int,
    move: int,
    rng: int,
    spd: int,
    skill: str = "strike",
    skill_name: str = "강타",
) -> Unit:
    return Unit(
        uid=uid,
        name=name,
        role="적",
        team="enemy",
        x=x,
        y=y,
        hp=hp,
        max_hp=hp,
        atk=atk,
        defense=defense,
        move=move,
        rng=rng,
        spd=spd,
        skill=skill,
        skill_name=skill_name,
    )


MAP_FACTORIES = (road_ambush, milestone_bridge, keep_courtyard)
