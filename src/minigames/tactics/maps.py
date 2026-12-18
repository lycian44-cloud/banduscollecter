from __future__ import annotations

from src.minigames.tactics.model import BattleMap, Unit

# Terrain: . road, , grass, m mud, f forest, # wall, ~ water, ^ ridge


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
            elif ch in {",", "f", "m"}:
                height_row.append(1)
            else:
                height_row.append(0)
        tiles.append(tile_row)
        heights.append(height_row)
    return BattleMap(name=name, width=width, height=height, tiles=tiles, heights=heights, blocked=blocked)


def _party(spots: list[tuple[int, int]], hp_bonus: int = 0) -> list[Unit]:
    roles = (
        ("miren", "미르엔", "길노래꾼", 26 + hp_bonus, 7, 2, 3, 2, 12, "inspire", "북돋움"),
        ("haren", "하렌", "가도지기", 36 + hp_bonus, 9, 5, 3, 1, 8, "bash", "방패치기"),
        ("sila", "실라", "활잡이", 24 + hp_bonus, 8, 2, 3, 3, 11, "pierce", "꿰뚫기"),
        ("doren", "도렌", "등불지기", 28 + hp_bonus, 7, 3, 3, 2, 9, "lantern", "등불"),
    )
    units: list[Unit] = []
    for (uid, name, role, hp, atk, defense, move, rng, spd, skill, skill_name), (x, y) in zip(roles, spots):
        units.append(
            _ally(uid, name, role, x, y, hp, atk, defense, move, rng, spd, skill, skill_name)
        )
    return units


def gate_road() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "성문 밖 잿길",
        [
            ",,..##..,,",
            ",........,",
            "..^....,,.",
            "..........",
            "..,,..^...",
            "..........",
            ",........,",
            ",,......,,",
            ",,......,,",
            ",,,....,,,",
        ],
    )
    units = _party([(1, 8), (2, 9), (3, 9), (4, 8)])
    units += [
        _enemy("r1", "길목 약탈자", "약탈자", 6, 1, 16, 6, 2, 3, 1, 9),
        _enemy("r2", "길목 약탈자", "약탈자", 7, 2, 16, 6, 2, 3, 1, 8),
        _enemy("r3", "돌팔매꾼", "팔매꾼", 8, 1, 14, 5, 1, 3, 3, 10),
        _enemy("r4", "돌팔매꾼", "팔매꾼", 4, 1, 14, 5, 1, 3, 3, 9),
    ]
    return battle_map, units


def reed_marsh() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "갈대 습지",
        [
            "~~mmmmmm~~",
            "~m,,ff,,m~",
            "m,,....,,m",
            "m,..mm..,m",
            ",,..mm..,,",
            "m,......,m",
            "m,,....,,m",
            "~m,,ff,,m~",
            "~~mmmmmm~~",
            ",,......,,",
        ],
    )
    units = _party([(3, 9), (4, 9), (5, 9), (6, 9)])
    units += [
        _enemy("s1", "습지 창잡이", "창잡이", 2, 2, 18, 7, 3, 3, 1, 8),
        _enemy("s2", "습지 창잡이", "창잡이", 7, 2, 18, 7, 3, 3, 1, 7),
        _enemy("s3", "갈대 팔매꾼", "팔매꾼", 4, 1, 15, 6, 1, 2, 3, 10),
        _enemy("s4", "갈대 팔매꾼", "팔매꾼", 5, 1, 15, 6, 1, 2, 3, 11),
    ]
    return battle_map, units


def milestone_bridge() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "이정표 다리",
        [
            ",,~~~~~~,,",
            ",,......,,",
            "...^^^^...",
            "..##..##..",
            "...^^^^...",
            ",,......,,",
            ",,~~~~~~,,",
            ",,......,,",
            ",,,....,,,",
            ",,......,,",
        ],
    )
    units = _party([(3, 9), (4, 9), (5, 9), (6, 9)])
    units += [
        _enemy("b1", "다리 파수", "파수", 3, 2, 22, 7, 4, 3, 1, 7),
        _enemy("b2", "다리 파수", "파수", 6, 2, 22, 7, 4, 3, 1, 6),
        _enemy("b3", "징수꾼", "징수꾼", 1, 1, 15, 6, 2, 2, 3, 11),
        _enemy("b4", "징수꾼", "징수꾼", 8, 1, 15, 6, 2, 2, 3, 10),
    ]
    return battle_map, units


def wind_pass() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "바람 고개",
        [
            "^^##^^##^^",
            "^,,....,,^",
            "^..^^^^..^",
            ",..^,,^..,",
            "...^^^^...",
            ",..^,,^..,",
            "^..^^^^..^",
            "^,,....,,^",
            "^^......^^",
            ",,......,,",
        ],
    )
    units = _party([(3, 9), (4, 9), (5, 9), (6, 9)], hp_bonus=2)
    units += [
        _enemy("w1", "고개 척후", "척후", 2, 1, 16, 7, 2, 4, 1, 13),
        _enemy("w2", "고개 척후", "척후", 7, 1, 16, 7, 2, 4, 1, 12),
        _enemy("w3", "바위 팔매꾼", "팔매꾼", 4, 0, 15, 6, 1, 3, 3, 10),
        _enemy("w4", "고개 창잡이", "창잡이", 5, 2, 20, 8, 3, 3, 1, 8),
    ]
    return battle_map, units


def ash_forest() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "재의 숲",
        [
            "ffffffffff",
            "ff..ff..ff",
            "f........f",
            "f.ff..ff.f",
            "...f..f...",
            "f.ff..ff.f",
            "f........f",
            "ff..ff..ff",
            "ff......ff",
            ",,......,,",
        ],
    )
    units = _party([(3, 9), (4, 9), (5, 9), (6, 9)], hp_bonus=2)
    units += [
        _enemy("f1", "숲 매복꾼", "매복꾼", 2, 2, 17, 8, 2, 3, 1, 12),
        _enemy("f2", "숲 매복꾼", "매복꾼", 7, 2, 17, 8, 2, 3, 1, 11),
        _enemy("f3", "숲 팔매꾼", "팔매꾼", 4, 1, 15, 6, 1, 2, 3, 10),
        _enemy("f4", "숲 창잡이", "창잡이", 5, 3, 19, 7, 3, 3, 1, 8),
    ]
    return battle_map, units


def keep_seal() -> tuple[BattleMap, list[Unit]]:
    battle_map = _parse(
        "폐성 봉인",
        [
            "##^^^^^^##",
            "#........#",
            "#.^ffff^.#",
            "..........",
            "#........#",
            "#.^ffff^.#",
            "#........#",
            "##......##",
            ",,......,,",
            ",,,....,,,",
        ],
    )
    units = _party([(3, 9), (4, 9), (5, 9), (6, 9)], hp_bonus=4)
    units += [
        _enemy("k1", "폐성 창병", "창병", 2, 4, 18, 7, 3, 3, 1, 8),
        _enemy("k2", "폐성 창병", "창병", 7, 4, 18, 7, 3, 3, 1, 8),
        _enemy("k3", "봉인 파수", "파수", 3, 2, 20, 7, 4, 2, 2, 7),
        _enemy("wyrm", "잠든 비늘", "비늘", 5, 1, 40, 9, 4, 3, 2, 6, skill="breath", skill_name="잿숨결"),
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
    role: str,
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
        role=role,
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


MAP_FACTORIES = (
    gate_road,
    reed_marsh,
    milestone_bridge,
    wind_pass,
    ash_forest,
    keep_seal,
)
