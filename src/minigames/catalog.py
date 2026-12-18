from __future__ import annotations

TOP_N = 10

GAMES: dict[str, dict[str, object]] = {
    "green_catch": {"title": "Green Catch", "max_score": 9999},
    "red_dodge": {"title": "Red Dodge", "max_score": 99999},
    "tap_rush": {"title": "Tap Rush", "max_score": 9999},
    "ash_road": {"title": "잿길의 노래", "max_score": 20000},
}

GAME_IDS: tuple[str, ...] = tuple(GAMES.keys())
