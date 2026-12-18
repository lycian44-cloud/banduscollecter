from __future__ import annotations

from src.minigames.scoring import tactics_campaign_score
from src.minigames.tactics.maps import MAP_FACTORIES
from src.minigames.tactics.rules import Battle

STORY_BEATS: tuple[tuple[str, str], ...] = (
    (
        "잿길이 다시 열린 해",
        "에르단 왕국의 옛길은 용의 숨결이 지나간 뒤에 깔렸습니다. "
        "길을 지키는 노래꾼은 성문을 나서며 짧은 노래를 고릅니다. "
        "미르엔은 하렌, 실라와 함께 이정표가 끊긴 북쪽 구간으로 향합니다.",
    ),
    (
        "길목의 연기",
        "약탈자들이 짐을 노리고 잿길 옆에 숨었습니다. "
        "하렌이 방패를 앞으로 세우고, 실라는 활시위를 당깁니다. "
        "미르엔의 노래가 대열을 붙듭니다.",
    ),
    (
        "이정표 다리",
        "끊긴 이정표 너머 다리에서 통행세를 걷는 자들이 길을 막습니다. "
        "물길은 건널 수 없고, 다리는 좁습니다. "
        "여기서 밀리면 북쪽 마을까지 소식이 닿지 않습니다.",
    ),
    (
        "폐성의 숨",
        "버려진 성채 아래에서 잠든 비늘이 뒤척입니다. "
        "누군가 봉인을 흔들어 길을 다시 불태우려 합니다. "
        "노래가 끝나기 전에 안뜰을 지켜야 합니다.",
    ),
    (
        "다시 이어진 노래",
        "잿길이 고요해지고, 미르엔은 마지막 소절을 남깁니다. "
        "왕국의 이름은 지도에 남고, 길을 걷는 이들은 다시 노래를 듣습니다.",
    ),
)


class Campaign:
    def __init__(self) -> None:
        self.beat_index = 0
        self.battle_index = 0
        self.maps_cleared = 0
        self.turns_used = 0
        self.phase = "story"  # story | battle | won | lost
        self.battle: Battle | None = None
        self.last_result = ""

    def title(self) -> str:
        return STORY_BEATS[min(self.beat_index, len(STORY_BEATS) - 1)][0]

    def body(self) -> str:
        return STORY_BEATS[min(self.beat_index, len(STORY_BEATS) - 1)][1]

    def continue_story(self) -> None:
        if self.phase != "story":
            return
        if self.maps_cleared >= 3:
            self.phase = "won"
            self.beat_index = 4
            return
        factory = MAP_FACTORIES[self.battle_index]
        battle_map, units = factory()
        self.battle = Battle(battle_map, units)
        self.phase = "battle"
        self.last_result = ""

    def note_battle_end(self) -> None:
        if self.phase != "battle" or self.battle is None:
            return
        winner = self.battle.winner()
        if winner is None:
            return
        self.turns_used += self.battle.turns_used
        if winner == "ally":
            self.maps_cleared += 1
            self.battle_index += 1
            self.last_result = "승리"
            if self.maps_cleared >= 3:
                self.phase = "story"
                self.beat_index = 4
            else:
                self.phase = "story"
                self.beat_index = self.maps_cleared + 1
        else:
            self.phase = "lost"
            self.last_result = "패배"
            self.beat_index = 0

    def surviving_hp(self) -> int:
        if self.battle is None:
            return 0
        return self.battle.surviving_ally_hp()

    def score(self) -> int:
        return tactics_campaign_score(
            maps_cleared=self.maps_cleared,
            surviving_hp=self.surviving_hp() if self.phase != "lost" else 0,
            turns_used=self.turns_used,
            campaign_won=self.phase == "won" or (self.phase == "story" and self.maps_cleared >= 3),
        )

    def finished(self) -> bool:
        return self.phase in {"won", "lost"}
