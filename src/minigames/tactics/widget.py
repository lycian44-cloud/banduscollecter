from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.minigames.tactics.campaign import BATTLE_COUNT, Campaign
from src.minigames.tactics.model import Unit

_BG = QColor("#12161c")
_GREEN = QColor("#00C73C")
_LIGHT = QColor("#e8eef5")
_MUTED = QColor("#8a93a3")
_TILE_W = 58
_TILE_H = 30


class AshRoadCanvas(QWidget):
    """Playable isometric tactics campaign."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(980, 620)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.campaign = Campaign()
        self._origin = (360.0, 86.0)
        self._hover: tuple[int, int] | None = None
        self._selected_skill = False
        self._status = "이야기를 읽은 뒤 시작하세요."
        self._enemy_timer = QTimer(self)
        self._enemy_timer.setSingleShot(True)
        self._enemy_timer.timeout.connect(self._run_enemy)
        self._score = 0
        self._running = True

    @property
    def score(self) -> int:
        return int(self._score)

    @property
    def finished(self) -> bool:
        return not self._running

    def _refresh_score(self) -> None:
        self._score = self.campaign.score()
        if self.campaign.finished():
            self._running = False

    def _battle(self):
        return self.campaign.battle

    def _iso(self, x: int, y: int, height: int = 0) -> tuple[float, float]:
        ox, oy = self._origin
        sx = ox + (x - y) * (_TILE_W / 2)
        sy = oy + (x + y) * (_TILE_H / 2) - height * 7
        return sx, sy

    def _pick_tile(self, mx: float, my: float) -> tuple[int, int] | None:
        battle = self._battle()
        if battle is None:
            return None
        best: tuple[int, int] | None = None
        best_d = 1e9
        for y in range(battle.map.height):
            for x in range(battle.map.width):
                h = battle.map.height_at(x, y)
                sx, sy = self._iso(x, y, h)
                d = abs(mx - sx) / (_TILE_W / 2) + abs(my - sy) / (_TILE_H / 2)
                if d < best_d:
                    best_d = d
                    best = (x, y)
        if best is None or best_d > 1.15:
            return None
        return best

    def _after_player_action(self) -> None:
        battle = self._battle()
        if battle is None:
            return
        if battle.winner():
            self.campaign.note_battle_end()
            self._refresh_score()
            if self.campaign.phase == "lost":
                self._status = "원정 실패. 점수를 등록할 수 있습니다."
            elif self.campaign.maps_cleared >= BATTLE_COUNT:
                self._status = "마지막 이야기를 확인하세요."
            else:
                self._status = "전투에서 이겼습니다. 다음 이야기로 넘어갑니다."
            self.update()
            return
        self.update()

    def _run_enemy(self) -> None:
        battle = self._battle()
        if battle is None or self.campaign.phase != "battle":
            return
        guard = 0
        while (
            battle.current() is not None
            and battle.current().team == "enemy"
            and battle.winner() is None
            and guard < 24
        ):
            battle.run_enemy_turn()
            guard += 1
        if battle.winner():
            self.campaign.note_battle_end()
            self._refresh_score()
            if self.campaign.phase == "lost":
                self._status = "원정 실패. 점수를 등록할 수 있습니다."
            else:
                self._status = "전투에서 이겼습니다."
        else:
            cur = battle.current()
            self._status = f"{cur.name}의 차례" if cur else ""
        self.update()

    def _end_player_turn(self) -> None:
        battle = self._battle()
        if battle is None or self.campaign.phase != "battle":
            return
        cur = battle.current()
        if cur is None or cur.team != "ally":
            return
        battle.end_turn()
        self._selected_skill = False
        if battle.winner():
            self.campaign.note_battle_end()
            self._refresh_score()
            self.update()
            return
        nxt = battle.current()
        if nxt is not None and nxt.team == "enemy":
            self._status = "적의 차례…"
            self.update()
            self._enemy_timer.start(280)
        else:
            self._status = f"{nxt.name}의 차례" if nxt else ""
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._hover = self._pick_tile(float(event.position().x()), float(event.position().y()))
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self.campaign.phase == "story":
            self.campaign.continue_story()
            self._refresh_score()
            if self.campaign.phase == "won":
                self._status = "원정이 끝났습니다. 점수를 등록하세요."
            elif self.campaign.phase == "battle" and self._battle() is not None:
                cur = self._battle().current()
                self._status = f"{cur.name}의 차례" if cur else "전투 시작"
                if cur is not None and cur.team == "enemy":
                    self._enemy_timer.start(280)
            self.update()
            return
        if self.campaign.phase != "battle":
            return
        battle = self._battle()
        if battle is None:
            return
        cur = battle.current()
        if cur is None or cur.team != "ally":
            return
        tile = self._pick_tile(float(event.position().x()), float(event.position().y()))
        if tile is None:
            return
        tx, ty = tile
        occupant = battle.unit_at(tx, ty)
        try:
            if self._selected_skill:
                battle.use_skill(cur, occupant)
                self._selected_skill = False
                self._status = battle.log[-1] if battle.log else "기술 사용"
                self._after_player_action()
                return
            if occupant is not None and occupant.team == "enemy":
                battle.attack(cur, occupant)
                self._status = battle.log[-1]
                self._after_player_action()
                return
            if occupant is None and battle.can_move(cur, tx, ty):
                battle.move(cur, tx, ty)
                self._status = f"{cur.name} 이동. 공격하거나 턴을 마치세요."
                self.update()
                return
        except ValueError as exc:
            self._status = str(exc)
            self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.campaign.phase == "story":
                self.campaign.continue_story()
                self._refresh_score()
                if self.campaign.phase == "won":
                    self._status = "원정이 끝났습니다. 점수를 등록하세요."
                elif self.campaign.phase == "battle" and self._battle() is not None:
                    cur = self._battle().current()
                    self._status = f"{cur.name}의 차례" if cur else "전투 시작"
                    if cur is not None and cur.team == "enemy":
                        self._enemy_timer.start(280)
                self.update()
            return
        if event.key() == Qt.Key.Key_E:
            self._end_player_turn()
        elif event.key() == Qt.Key.Key_Q:
            self._selected_skill = True
            self._status = "기술을 쓸 대상을 고르거나, 북돋움은 아무 칸이나 누르세요."
            self.update()
        elif event.key() == Qt.Key.Key_W:
            battle = self._battle()
            if battle is not None and battle.current() is not None and battle.current().team == "ally":
                battle.wait()
                self._end_player_turn()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), _BG)
        if self.campaign.phase == "story" or self.campaign.phase in {"won", "lost"}:
            self._paint_story(p)
            return
        self._paint_battle(p)

    def _paint_story(self, p: QPainter) -> None:
        if self.campaign.phase == "lost":
            title = "원정 실패"
            body = "아군이 모두 쓰러져 잿길 원정이 끊겼습니다. 여기까지의 점수를 순위에 남길 수 있습니다."
        elif self.campaign.phase == "won":
            title = self.campaign.title()
            body = self.campaign.body()
        else:
            title = self.campaign.title()
            body = self.campaign.body()
        p.setPen(_GREEN)
        p.setFont(QFont("Malgun Gothic", 18, QFont.Weight.Bold))
        p.drawText(QRectF(36, 40, 900, 40), Qt.AlignmentFlag.AlignLeft, title)
        p.setPen(_LIGHT)
        p.setFont(QFont("Malgun Gothic", 12))
        p.drawText(
            QRectF(36, 100, 900, 280),
            Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
            body,
        )
        p.setPen(_MUTED)
        p.setFont(QFont("Malgun Gothic", 11))
        if self.campaign.phase == "story" and self.campaign.maps_cleared >= BATTLE_COUNT:
            hint = "클릭 또는 SPACE — 원정을 마칩니다"
        elif self.campaign.phase == "story":
            hint = "클릭 또는 SPACE — 다음으로"
        elif self.campaign.phase == "won":
            hint = f"원정 성공    점수 {self.score}"
        else:
            hint = f"원정 실패    점수 {self.score}"
        p.drawText(QRectF(36, 430, 900, 30), Qt.AlignmentFlag.AlignLeft, hint)
        if self.campaign.last_result:
            p.setPen(_GREEN if self.campaign.last_result == "승리" else QColor("#e74c3c"))
            p.drawText(QRectF(36, 470, 900, 30), Qt.AlignmentFlag.AlignLeft, self.campaign.last_result)
        p.setPen(_MUTED)
        footer = self._status
        if self.campaign.phase == "lost":
            footer = "원정 실패. 점수를 등록할 수 있습니다."
        elif self.campaign.phase == "won":
            footer = "원정이 끝났습니다. 점수를 등록하세요."
        elif self.campaign.phase == "story" and self.campaign.last_result == "승리":
            footer = "전투에서 이겼습니다. 다음 이야기로 넘어갑니다."
        p.drawText(QRectF(36, 540, 900, 24), Qt.AlignmentFlag.AlignLeft, footer)

    def _paint_battle(self, p: QPainter) -> None:
        battle = self._battle()
        if battle is None:
            return
        reachable: set[tuple[int, int]] = set()
        cur = battle.current()
        if cur is not None and cur.team == "ally" and not battle.moved:
            reachable = battle.reachable(cur)
        order = [(x, y) for y in range(battle.map.height) for x in range(battle.map.width)]
        order.sort(key=lambda pos: (pos[0] + pos[1], pos[1]))
        for x, y in order:
            self._draw_tile(p, battle, x, y, (x, y) in reachable)
        for unit in sorted(battle.living(), key=lambda u: u.x + u.y):
            self._draw_unit(p, battle, unit, cur)
        p.setPen(_LIGHT)
        p.setFont(QFont("Malgun Gothic", 10))
        map_name = battle.map.name
        turn = f"{cur.name} ({cur.role})" if cur else "-"
        p.drawText(16, 22, f"{map_name}   차례: {turn}   경과 {battle.turns_used}   전투 {self.campaign.maps_cleared + 1}/{BATTLE_COUNT}")
        p.setPen(_MUTED)
        p.drawText(16, 600, "클릭: 이동/공격   Q 기술   W 대기   E 턴 종료   · 진창은 이동 2, 숲은 방어")
        p.setPen(_GREEN)
        p.drawText(560, 600, self._status[:36])
        self._paint_side(p, battle, cur)

    def _tile_colors(self, tile: str) -> tuple[QColor, QColor, QColor]:
        palette = {
            "#": ("#4a5160", "#2c313a", "#3a404a"),
            "~": ("#2a6f96", "#16384c", "#1e5270"),
            "^": ("#6d7d4c", "#3a4428", "#556338"),
            ",": ("#3d5a3c", "#243528", "#314830"),
            "f": ("#2f6a3a", "#1b3a22", "#275832"),
            "m": ("#6a5438", "#3a2e20", "#53422c"),
            ".": ("#8a7354", "#4a3d2c", "#6b5840"),
        }
        top, left, right = palette.get(tile, palette["."])
        return QColor(top), QColor(left), QColor(right)

    def _draw_tile(self, p: QPainter, battle, x: int, y: int, reachable: bool) -> None:
        h = battle.map.height_at(x, y)
        sx, sy = self._iso(x, y, h)
        tile = battle.map.tiles[y][x]
        top, left, right = self._tile_colors(tile)
        if reachable:
            top = QColor("#2f8a4a")
        if self._hover == (x, y):
            top = top.lighter(120)
        depth = 8 + h * 3
        left_face = QPolygonF(
            [
                QPointF(sx - _TILE_W / 2, sy),
                QPointF(sx, sy + _TILE_H / 2),
                QPointF(sx, sy + _TILE_H / 2 + depth),
                QPointF(sx - _TILE_W / 2, sy + depth),
            ]
        )
        right_face = QPolygonF(
            [
                QPointF(sx + _TILE_W / 2, sy),
                QPointF(sx, sy + _TILE_H / 2),
                QPointF(sx, sy + _TILE_H / 2 + depth),
                QPointF(sx + _TILE_W / 2, sy + depth),
            ]
        )
        top_face = QPolygonF(
            [
                QPointF(sx, sy - _TILE_H / 2),
                QPointF(sx + _TILE_W / 2, sy),
                QPointF(sx, sy + _TILE_H / 2),
                QPointF(sx - _TILE_W / 2, sy),
            ]
        )
        p.setPen(QPen(QColor(0, 0, 0, 70), 1))
        p.setBrush(left)
        p.drawPolygon(left_face)
        p.setBrush(right)
        p.drawPolygon(right_face)
        p.setBrush(top)
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        p.drawPolygon(top_face)
        if tile == "f":
            p.setBrush(QColor("#1d4a28"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(sx - 6, sy - 16, 12, 14))
        elif tile == "~":
            p.setPen(QPen(QColor(180, 220, 240, 90), 1))
            p.drawLine(int(sx - 10), int(sy), int(sx + 8), int(sy - 3))

    def _draw_unit(self, p: QPainter, battle, unit: Unit, current: Unit | None) -> None:
        h = battle.map.height_at(unit.x, unit.y)
        sx, sy = self._iso(unit.x, unit.y, h)
        ally = unit.team == "ally"
        body = QColor("#6eb6f0") if ally else QColor("#d9785a")
        accent = QColor("#dce9f7") if ally else QColor("#f3d2c4")
        if current is not None and current.uid == unit.uid:
            p.setPen(QPen(_GREEN, 2))
            p.setBrush(QColor(0, 199, 60, 50))
            p.drawEllipse(QRectF(sx - 16, sy - 6, 32, 12))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawEllipse(QRectF(sx - 11, sy - 2, 22, 8))
        p.setBrush(body)
        p.setPen(QPen(_LIGHT if current is None or current.uid != unit.uid else _GREEN, 1))
        p.drawRoundedRect(QRectF(sx - 7, sy - 22, 14, 16), 3, 3)
        p.setBrush(accent)
        p.drawEllipse(QRectF(sx - 6, sy - 32, 12, 12))
        p.setPen(QPen(accent, 2))
        if unit.skill == "pierce":
            p.drawLine(int(sx + 8), int(sy - 18), int(sx + 16), int(sy - 28))
        elif unit.skill == "bash":
            p.setBrush(QColor("#c9d3df"))
            p.drawRoundedRect(QRectF(sx - 14, sy - 20, 6, 12), 2, 2)
        elif unit.skill == "lantern":
            p.setBrush(QColor("#f0c14a"))
            p.drawEllipse(QRectF(sx + 8, sy - 18, 7, 7))
        elif unit.skill == "inspire":
            p.drawLine(int(sx - 10), int(sy - 16), int(sx - 16), int(sy - 26))
        elif unit.skill == "breath":
            p.setBrush(QColor("#c45c3e"))
            p.drawEllipse(QRectF(sx - 10, sy - 24, 20, 12))
        p.setPen(_LIGHT)
        p.setFont(QFont("Malgun Gothic", 8, QFont.Weight.Bold))
        p.drawText(QRectF(sx - 34, sy - 46, 68, 14), Qt.AlignmentFlag.AlignCenter, unit.name)
        ratio = 0 if unit.max_hp <= 0 else unit.hp / unit.max_hp
        p.fillRect(QRectF(sx - 14, sy + 4, 28, 4), QColor("#2c3644"))
        p.fillRect(QRectF(sx - 14, sy + 4, 28 * ratio, 4), _GREEN if ally else QColor("#e74c3c"))
        p.setFont(QFont("Malgun Gothic", 7))
        p.drawText(QRectF(sx - 16, sy + 8, 32, 12), Qt.AlignmentFlag.AlignCenter, f"{unit.hp}")

    def _paint_side(self, p: QPainter, battle, cur: Unit | None) -> None:
        p.setPen(_MUTED)
        p.setFont(QFont("Malgun Gothic", 9))
        y = 48
        p.drawText(760, y, "아군")
        y += 16
        for unit in battle.units:
            if unit.team != "ally":
                continue
            mark = "·" if unit.alive else "×"
            p.setPen(_LIGHT if unit.alive else _MUTED)
            p.drawText(760, y, f"{mark} {unit.name} · {unit.role}")
            y += 14
            p.drawText(774, y, f"{unit.hp}/{unit.max_hp}")
            y += 16
        y += 6
        p.setPen(_MUTED)
        p.drawText(760, y, "적")
        y += 16
        for unit in battle.units:
            if unit.team != "enemy":
                continue
            mark = "·" if unit.alive else "×"
            p.setPen(_LIGHT if unit.alive else _MUTED)
            p.drawText(760, y, f"{mark} {unit.name} · {unit.role}")
            y += 14
            p.drawText(774, y, f"{unit.hp}/{unit.max_hp}")
            y += 16
        if cur is not None and cur.team == "ally":
            y += 8
            p.setPen(_GREEN)
            skill = cur.skill_name if cur.skill_ready else f"{cur.skill_name}(사용)"
            p.drawText(760, y, f"기술: {skill}")
            y += 16
            p.setPen(_MUTED)
            tile = battle.map.tile_at(cur.x, cur.y)
            names = {".": "길", ",": "풀", "m": "진창", "f": "숲", "^": "능선", "#": "벽", "~": "물"}
            p.drawText(760, y, f"지형: {names.get(tile, tile)}")


class AshRoadPanel(QWidget):
    """Canvas plus action buttons so the tactics game is playable without memorizing keys."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.canvas = AshRoadCanvas(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.canvas, alignment=Qt.AlignmentFlag.AlignCenter)
        row = QHBoxLayout()
        self.skill_btn = QPushButton("기술 (Q)")
        self.wait_btn = QPushButton("대기 (W)")
        self.end_btn = QPushButton("턴 종료 (E)")
        self.next_btn = QPushButton("이야기 진행")
        for btn in (self.skill_btn, self.wait_btn, self.end_btn, self.next_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton{background:#1b222c;color:#e8eef5;border:1px solid #2c3644;"
                "border-radius:6px;padding:6px 10px;}"
                "QPushButton:hover{border-color:#00C73C;color:#00C73C;}"
            )
            row.addWidget(btn)
        self.skill_btn.clicked.connect(self._skill)
        self.wait_btn.clicked.connect(self._wait)
        self.end_btn.clicked.connect(self.canvas._end_player_turn)
        self.next_btn.clicked.connect(self._next)
        root.addLayout(row)
        self.hint = QLabel("이야기 화면에서는 「이야기 진행」을 누르세요.")
        self.hint.setStyleSheet("color:#8a93a3;font-size:11px;")
        root.addWidget(self.hint)

    @property
    def score(self) -> int:
        self.canvas._refresh_score()
        return self.canvas.score

    @property
    def finished(self) -> bool:
        self.canvas._refresh_score()
        return self.canvas.finished or self.canvas.campaign.phase in {"won", "lost"}

    def setFocus(self, reason=None) -> None:  # noqa: N802
        if reason is None:
            self.canvas.setFocus()
        else:
            self.canvas.setFocus(reason)

    def _skill(self) -> None:
        self.canvas._selected_skill = True
        self.canvas._status = "기술을 쓸 대상을 고르세요. 북돋움은 아무 칸이나 됩니다."
        self.canvas.update()
        self.canvas.setFocus()

    def _wait(self) -> None:
        battle = self.canvas._battle()
        if battle is not None and battle.current() is not None and battle.current().team == "ally":
            battle.wait()
            self.canvas._end_player_turn()
        self.canvas.setFocus()

    def _next(self) -> None:
        if self.canvas.campaign.phase == "story":
            self.canvas.campaign.continue_story()
            self.canvas._refresh_score()
            if self.canvas.campaign.phase == "battle" and self.canvas._battle() is not None:
                cur = self.canvas._battle().current()
                self.canvas._status = f"{cur.name}의 차례" if cur else "전투 시작"
                if cur is not None and cur.team == "enemy":
                    self.canvas._enemy_timer.start(280)
            elif self.canvas.campaign.phase == "won":
                self.canvas._status = "원정이 끝났습니다."
            self.canvas.update()
        self.canvas.setFocus()
