from __future__ import annotations

from src.minigames.scoring import tactics_campaign_score
from src.minigames.tactics.maps import MAP_FACTORIES
from src.minigames.tactics.rules import Battle

# Story scenes alternate with battles. The first two scenes are the opening.
SCENES: tuple[dict[str, object], ...] = (
    {
        "kind": "story",
        "title": "성문을 나서며",
        "body": (
            "에르단 왕국의 잿길은 오래전 용의 숨결이 지나간 뒤에 다시 깔렸습니다. "
            "길을 지키는 노래꾼은 성문에서 짧은 노래를 고르고, 이정표가 끊긴 북쪽을 살핍니다. "
            "미르엔은 이번 원정에서 하렌, 실라, 도렌과 함께 길을 열기로 합니다."
        ),
    },
    {
        "kind": "story",
        "title": "네 사람의 자리",
        "body": (
            "하렌은 방패로 앞을 막고, 실라는 멀리서 길을 엽니다. "
            "도렌의 등불은 숲과 습지에서 대열을 붙들고, 미르엔의 노래는 쓰러진 자리를 다시 세웁니다. "
            "성문 밖 잿길에 낯선 발소리가 먼저 닿습니다."
        ),
    },
    {"kind": "battle", "factory": 0},
    {
        "kind": "story",
        "title": "끊긴 짐수레",
        "body": (
            "약탈자들이 물러난 자리에 빈 수레와 꺼진 등불이 남았습니다. "
            "북쪽 마을로 가려면 갈대 습지를 지나야 합니다. "
            "진창은 발을 붙잡고, 갈대 뒤에 창끝이 숨어 있습니다."
        ),
    },
    {"kind": "battle", "factory": 1},
    {
        "kind": "story",
        "title": "이정표의 경고",
        "body": (
            "습지를 건너자 부러진 이정표가 다리를 가리킵니다. "
            "물길은 건널 수 없고, 다리 위에서는 대열이 좁아집니다. "
            "통행세를 걷는 자들이 북쪽 소식을 막고 있습니다."
        ),
    },
    {"kind": "battle", "factory": 2},
    {
        "kind": "story",
        "title": "고개 바람",
        "body": (
            "다리를 지나 바람 고개에 오르면 능선이 전장을 가릅니다. "
            "높은 자리에 선 이는 아래를 내려다보고, 척후는 빠르게 옆을 찌릅니다. "
            "고개를 넘지 못하면 폐성까지 닿을 수 없습니다."
        ),
    },
    {"kind": "battle", "factory": 3},
    {
        "kind": "story",
        "title": "재의 숲",
        "body": (
            "고개 아래 숲은 아직 재 냄새가 남아 있습니다. "
            "나무 그늘은 몸을 숨겨 주고, 매복꾼은 그 그늘에서 먼저 움직입니다. "
            "도렌의 등불이 꺼지지 않게 대열을 붙여 지나가야 합니다."
        ),
    },
    {"kind": "battle", "factory": 4},
    {
        "kind": "story",
        "title": "봉인이 흔들리다",
        "body": (
            "숲 끝에 버려진 성채가 있고, 안뜰 아래에서 잠든 비늘이 뒤척입니다. "
            "누군가 봉인을 흔들어 길을 다시 불태우려 합니다. "
            "노래가 끝나기 전에 안뜰을 지켜야 합니다."
        ),
    },
    {"kind": "battle", "factory": 5},
    {
        "kind": "story",
        "title": "다시 열린 길",
        "body": (
            "잠든 비늘이 다시 잠들고, 잿길이 고요해집니다. "
            "미르엔은 마지막 소절을 남기고, 하렌과 실라와 도렌은 이정표를 바로 세웁니다. "
            "왕국의 이름은 지도에 남고, 길을 걷는 이들은 다시 노래를 듣습니다."
        ),
    },
)

BATTLE_COUNT = sum(1 for scene in SCENES if scene["kind"] == "battle")


class Campaign:
    def __init__(self) -> None:
        self.scene_index = 0
        self.maps_cleared = 0
        self.turns_used = 0
        self.phase = "story"  # story | battle | won | lost
        self.battle: Battle | None = None
        self.last_result = ""

    def title(self) -> str:
        scene = SCENES[min(self.scene_index, len(SCENES) - 1)]
        if scene["kind"] == "story":
            return str(scene["title"])
        return "전투"

    def body(self) -> str:
        scene = SCENES[min(self.scene_index, len(SCENES) - 1)]
        if scene["kind"] == "story":
            return str(scene["body"])
        return ""

    def continue_story(self) -> None:
        if self.phase != "story":
            return
        if self.scene_index >= len(SCENES) - 1 and self.maps_cleared >= BATTLE_COUNT:
            self.phase = "won"
            return
        nxt = self.scene_index + 1
        if self.scene_index == 0:
            self.scene_index = 1
            return
        if nxt < len(SCENES) and SCENES[nxt]["kind"] == "battle":
            self._start_battle(int(SCENES[nxt]["factory"]))
            self.scene_index = nxt
            return
        if self.maps_cleared >= BATTLE_COUNT:
            self.phase = "won"
            return
        self.scene_index = min(nxt, len(SCENES) - 1)

    def note_battle_end(self) -> None:
        if self.phase != "battle" or self.battle is None:
            return
        winner = self.battle.winner()
        if winner is None:
            return
        self.turns_used += self.battle.turns_used
        if winner == "ally":
            self.maps_cleared += 1
            self.last_result = "승리"
            self.scene_index += 1
            if self.scene_index >= len(SCENES):
                self.phase = "won"
            else:
                self.phase = "story"
        else:
            self.phase = "lost"
            self.last_result = "패배"

    def surviving_hp(self) -> int:
        if self.battle is None:
            return 0
        return self.battle.surviving_ally_hp()

    def score(self) -> int:
        ending = self.phase == "won" or (
            self.phase == "story" and self.maps_cleared >= BATTLE_COUNT
        )
        return tactics_campaign_score(
            maps_cleared=self.maps_cleared,
            surviving_hp=self.surviving_hp() if self.phase != "lost" else 0,
            turns_used=self.turns_used,
            campaign_won=ending,
        )

    def finished(self) -> bool:
        return self.phase in {"won", "lost"}

    def _start_battle(self, factory_index: int) -> None:
        factory = MAP_FACTORIES[factory_index]
        battle_map, units = factory()
        self.battle = Battle(battle_map, units)
        self.phase = "battle"
        self.last_result = ""
