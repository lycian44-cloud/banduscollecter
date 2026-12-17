from __future__ import annotations

import math
import random

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

_GREEN = QColor("#00C73C")
_BG = QColor("#12161c")
_MUTED = QColor("#8a93a3")
_LIGHT = QColor("#e8eef5")
_W, _H = 420, 320


def _draw_grid(p: QPainter, w: int, h: int) -> None:
    p.setPen(QPen(QColor(255, 255, 255, 18), 1))
    for x in range(0, w, 28):
        p.drawLine(x, 0, x, h)
    for y in range(0, h, 28):
        p.drawLine(0, y, w, y)


def _overlay_game_over(p: QPainter, rect, score: int) -> None:
    p.fillRect(rect, QColor(0, 0, 0, 140))
    p.setPen(_GREEN)
    p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, f"GAME OVER\n{score}\n\nSPACE = retry")


class _BandCatchCanvas(QWidget):
    """Catch falling Band-green orbs with a paddle."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_W, _H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self._paddle_w = 72
        self._paddle_h = 12
        self._paddle_x = 174.0
        self._ball_r = 10.0
        self._ball_x = 210.0
        self._ball_y = 24.0
        self._ball_vy = 2.6
        self._score = 0
        self._lives = 3
        self._running = True
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _reset_ball(self) -> None:
        self._ball_x = float(random.randint(20, self.width() - 20))
        self._ball_y = 18.0
        self._ball_vy = 2.4 + min(self._score * 0.12, 4.5)

    def _restart(self) -> None:
        self._score = 0
        self._lives = 3
        self._running = True
        self._reset_ball()
        self._timer.start(16)

    def _tick(self) -> None:
        if not self._running:
            return
        self._ball_y += self._ball_vy
        paddle_y = self.height() - 28
        if (
            self._ball_y + self._ball_r >= paddle_y
            and self._paddle_x <= self._ball_x <= self._paddle_x + self._paddle_w
            and self._ball_y < paddle_y + self._paddle_h
        ):
            self._score += 1
            self._reset_ball()
        elif self._ball_y - self._ball_r > self.height():
            self._lives -= 1
            if self._lives <= 0:
                self._running = False
                self._timer.stop()
            else:
                self._reset_ball()
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._paddle_x = max(
            0.0,
            min(float(event.position().x()) - self._paddle_w / 2, self.width() - self._paddle_w),
        )
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = 22
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self._paddle_x = max(0.0, self._paddle_x - step)
        elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self._paddle_x = min(self.width() - self._paddle_w, self._paddle_x + step)
        elif event.key() == Qt.Key.Key_Space and not self._running:
            self._restart()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), _BG)
        _draw_grid(p, self.width(), self.height())
        p.setBrush(_GREEN)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(
            QRectF(
                self._ball_x - self._ball_r,
                self._ball_y - self._ball_r,
                self._ball_r * 2,
                self._ball_r * 2,
            )
        )
        paddle_y = self.height() - 28
        p.setBrush(_LIGHT)
        p.drawRoundedRect(QRectF(self._paddle_x, paddle_y, self._paddle_w, self._paddle_h), 4, 4)
        p.setPen(_LIGHT)
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(12, 22, f"SCORE  {self._score}")
        p.drawText(self.width() - 88, 22, f"♥ {self._lives}")
        if not self._running:
            _overlay_game_over(p, self.rect(), self._score)


class _DodgeCanvas(QWidget):
    """Move left/right and dodge falling red hazards; grab green bonuses."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_W, _H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self._player_x = _W / 2
        self._player_r = 12.0
        self._hazards: list[tuple[float, float, float, bool]] = []  # x,y,r,bonus?
        self._spawn = 0
        self._score = 0
        self._lives = 3
        self._running = True
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _restart(self) -> None:
        self._player_x = _W / 2
        self._hazards.clear()
        self._spawn = 0
        self._score = 0
        self._lives = 3
        self._running = True
        self._timer.start(16)

    def _tick(self) -> None:
        if not self._running:
            return
        self._spawn += 1
        if self._spawn % max(18, 42 - self._score // 3) == 0:
            bonus = random.random() < 0.22
            self._hazards.append(
                (
                    float(random.randint(16, self.width() - 16)),
                    -12.0,
                    9.0 if bonus else 11.0,
                    bonus,
                )
            )
        speed = 2.8 + min(self._score * 0.05, 3.0)
        next_h: list[tuple[float, float, float, bool]] = []
        py = self.height() - 36
        for x, y, r, bonus in self._hazards:
            y += speed
            dx = x - self._player_x
            dy = y - py
            if math.hypot(dx, dy) < r + self._player_r:
                if bonus:
                    self._score += 2
                    continue
                self._lives -= 1
                if self._lives <= 0:
                    self._running = False
                    self._timer.stop()
                    self.update()
                    return
                continue
            if y - r < self.height() + 20:
                next_h.append((x, y, r, bonus))
            elif bonus is False:
                self._score += 1
        self._hazards = next_h
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._player_x = max(self._player_r, min(float(event.position().x()), self.width() - self._player_r))
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = 20
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self._player_x = max(self._player_r, self._player_x - step)
        elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self._player_x = min(self.width() - self._player_r, self._player_x + step)
        elif event.key() == Qt.Key.Key_Space and not self._running:
            self._restart()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), _BG)
        _draw_grid(p, self.width(), self.height())
        for x, y, r, bonus in self._hazards:
            p.setBrush(_GREEN if bonus else QColor("#e74c3c"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(x - r, y - r, r * 2, r * 2))
        py = self.height() - 36
        p.setBrush(_LIGHT)
        p.drawEllipse(
            QRectF(
                self._player_x - self._player_r,
                py - self._player_r,
                self._player_r * 2,
                self._player_r * 2,
            )
        )
        p.setPen(_LIGHT)
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(12, 22, f"SCORE  {self._score}")
        p.drawText(self.width() - 88, 22, f"♥ {self._lives}")
        if not self._running:
            _overlay_game_over(p, self.rect(), self._score)


class _TapRushCanvas(QWidget):
    """Click green targets before they expire; miss 3 times and it's over."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(_W, _H)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._targets: list[tuple[float, float, float, int]] = []  # x,y,r,life_frames
        self._spawn = 0
        self._score = 0
        self._miss = 0
        self._running = True
        self._flash: tuple[float, float, int] | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)
        self._spawn_one()

    def _spawn_one(self) -> None:
        life = max(45, 90 - self._score * 2)
        self._targets.append(
            (
                float(random.randint(30, self.width() - 30)),
                float(random.randint(40, self.height() - 30)),
                float(random.randint(16, 26)),
                life,
            )
        )

    def _restart(self) -> None:
        self._targets.clear()
        self._spawn = 0
        self._score = 0
        self._miss = 0
        self._running = True
        self._flash = None
        self._spawn_one()
        self._timer.start(16)

    def _tick(self) -> None:
        if not self._running:
            return
        self._spawn += 1
        if self._spawn % 55 == 0 and len(self._targets) < 4:
            self._spawn_one()
        kept: list[tuple[float, float, float, int]] = []
        for x, y, r, life in self._targets:
            life -= 1
            if life <= 0:
                self._miss += 1
                if self._miss >= 3:
                    self._running = False
                    self._timer.stop()
                continue
            kept.append((x, y, r, life))
        self._targets = kept
        if self._flash is not None:
            fx, fy, frames = self._flash
            frames -= 1
            self._flash = (fx, fy, frames) if frames > 0 else None
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._running:
            return
        mx = float(event.position().x())
        my = float(event.position().y())
        hit_i = None
        for i, (x, y, r, life) in enumerate(self._targets):
            if math.hypot(mx - x, my - y) <= r + 2:
                hit_i = i
                break
        if hit_i is None:
            self._miss += 1
            if self._miss >= 3:
                self._running = False
                self._timer.stop()
        else:
            x, y, r, _life = self._targets.pop(hit_i)
            self._score += 1
            self._flash = (x, y, 10)
            if not self._targets:
                self._spawn_one()
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not self._running:
            self._restart()
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), _BG)
        _draw_grid(p, self.width(), self.height())
        for x, y, r, life in self._targets:
            alpha = max(80, min(255, int(255 * life / 90)))
            c = QColor(_GREEN)
            c.setAlpha(alpha)
            p.setBrush(c)
            p.setPen(QPen(_LIGHT, 1))
            p.drawEllipse(QRectF(x - r, y - r, r * 2, r * 2))
        if self._flash is not None:
            fx, fy, _f = self._flash
            p.setBrush(QColor(255, 255, 255, 120))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(fx - 8, fy - 8, 16, 16))
        p.setPen(_LIGHT)
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(12, 22, f"SCORE  {self._score}")
        p.drawText(self.width() - 88, 22, f"MISS {self._miss}/3")
        if not self._running:
            _overlay_game_over(p, self.rect(), self._score)


class EasterEggGameDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("…")
        self.setModal(True)
        self._stack = QStackedWidget(self)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.addWidget(self._stack)

        menu = QWidget()
        menu_layout = QVBoxLayout(menu)
        title = QLabel("mini games")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("color: #00C73C; font-size: 18px; font-weight: 700;")
        sub = QLabel("하나를 고르세요")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet("color: #8a93a3; font-size: 12px;")
        menu_layout.addWidget(title)
        menu_layout.addWidget(sub)
        menu_layout.addSpacing(8)

        games = [
            ("1  Green Catch", "떨어지는 구슬 받기  ·  마우스/←→", 1),
            ("2  Red Dodge", "빨간 장애물 피하기  ·  초록은 보너스", 2),
            ("3  Tap Rush", "초록 타겟 클릭  ·  놓치면 미스", 3),
        ]
        for label, tip, gid in games:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setStyleSheet(
                "QPushButton{background:#1b222c;color:#e8eef5;border:1px solid #2c3644;"
                "border-radius:8px;padding:12px 14px;text-align:left;font-size:14px;}"
                "QPushButton:hover{border-color:#00C73C;color:#00C73C;}"
            )
            btn.clicked.connect(lambda _=False, g=gid: self._start_game(g))
            menu_layout.addWidget(btn)
            tip_lab = QLabel(tip)
            tip_lab.setStyleSheet("color:#6b7380;font-size:11px;padding-left:4px;padding-bottom:6px;")
            menu_layout.addWidget(tip_lab)

        menu_layout.addStretch(1)
        self._stack.addWidget(menu)  # index 0

        self._game_page = QWidget()
        self._game_layout = QVBoxLayout(self._game_page)
        self._game_layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self._back_btn = QPushButton("← 선택")
        self._back_btn.setFixedWidth(72)
        self._back_btn.setStyleSheet(
            "QPushButton{background:transparent;color:#8a93a3;border:none;}"
            "QPushButton:hover{color:#00C73C;}"
        )
        self._back_btn.clicked.connect(self._back_to_menu)
        self._hint = QLabel("")
        self._hint.setStyleSheet("color:#8a93a3;font-size:11px;")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self._back_btn)
        top.addWidget(self._hint, 1)
        self._game_layout.addLayout(top)
        self._canvas_host = QVBoxLayout()
        self._game_layout.addLayout(self._canvas_host)
        self._stack.addWidget(self._game_page)  # index 1
        self._canvas: QWidget | None = None
        self._stack.setCurrentIndex(0)

    def _clear_canvas(self) -> None:
        if self._canvas is not None:
            self._canvas_host.removeWidget(self._canvas)
            self._canvas.deleteLater()
            self._canvas = None

    def _back_to_menu(self) -> None:
        self._clear_canvas()
        self._stack.setCurrentIndex(0)

    def _start_game(self, game_id: int) -> None:
        self._clear_canvas()
        hints = {
            1: "마우스 / ← →   ·   SPACE 재시작",
            2: "마우스 / ← →   ·   초록=+2  ·   SPACE 재시작",
            3: "클릭으로 타겟 제거  ·   SPACE 재시작",
        }
        factories = {
            1: _BandCatchCanvas,
            2: _DodgeCanvas,
            3: _TapRushCanvas,
        }
        self._hint.setText(hints[game_id])
        canvas = factories[game_id]()
        self._canvas = canvas
        self._canvas_host.addWidget(canvas, alignment=Qt.AlignmentFlag.AlignCenter)
        self._stack.setCurrentIndex(1)
        canvas.setFocus()


def open_easter_egg_game(parent: QWidget | None = None) -> None:
    dialog = EasterEggGameDialog(parent)
    dialog.exec()
