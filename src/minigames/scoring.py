from __future__ import annotations

from src.minigames.catalog import GAMES


def clamp_score(game_id: str, score: int) -> int:
    spec = GAMES.get(game_id)
    if spec is None:
        raise ValueError(f"unknown game: {game_id}")
    max_score = int(spec["max_score"])
    if score < 0:
        return 0
    if score > max_score:
        return max_score
    return int(score)


def tactics_campaign_score(
    *,
    maps_cleared: int,
    surviving_hp: int,
    turns_used: int,
    campaign_won: bool,
) -> int:
    """Higher is better. Partial progress still yields a rankable score."""
    maps_cleared = max(0, min(3, int(maps_cleared)))
    surviving_hp = max(0, int(surviving_hp))
    turns_used = max(0, int(turns_used))
    score = maps_cleared * 1200
    score += surviving_hp * 8
    score += max(0, 80 - turns_used) * 6
    if campaign_won:
        score += 2500
    return clamp_score("ash_road", score)
