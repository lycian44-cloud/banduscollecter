from __future__ import annotations

import random

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QLabel, QVBoxLayout, QWidget


class _BandCatchCanvas(QWidget):
    """Tiny paddle game: catch falling Band-green orbs."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(420, 320)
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
        self._paddle_x = max(0.0, min(float(event.position().x()) - self._paddle_w / 2, self.width() - self._paddle_w))
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        step = 22
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self._paddle_x = max(0.0, self._paddle_x - step)
        elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self._paddle_x = min(self.width() - self._paddle_w, self._paddle_x + step)
        elif event.key() == Qt.Key.Key_Space and not self._running:
            self._score = 0
            self._lives = 3
            self._running = True
            self._reset_ball()
            self._timer.start(16)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#12161c"))
        # soft grid
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        for x in range(0, self.width(), 28):
            p.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), 28):
            p.drawLine(0, y, self.width(), y)

        green = QColor("#00C73C")
        p.setBrush(green)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(self._ball_x - self._ball_r, self._ball_y - self._ball_r, self._ball_r * 2, self._ball_r * 2))

        paddle_y = self.height() - 28
        p.setBrush(QColor("#e8eef5"))
        p.drawRoundedRect(QRectF(self._paddle_x, paddle_y, self._paddle_w, self._paddle_h), 4, 4)

        p.setPen(QColor("#d7dee8"))
        p.setFont(QFont("Segoe UI", 10))
        p.drawText(12, 22, f"SCORE  {self._score}")
        p.drawText(self.width() - 88, 22, f"♥ {self._lives}")

        if not self._running:
            p.fillRect(self.rect(), QColor(0, 0, 0, 140))
            p.setPen(green)
            p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, f"GAME OVER\n{self._score}\n\nSPACE = retry")


class EasterEggGameDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("…")
        self.setModal(True)
        layout = QVBoxLayout(self)
        hint = QLabel("마우스 / ← →   ·   SPACE 재시작")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #8a93a3; font-size: 11px;")
        canvas = _BandCatchCanvas()
        layout.addWidget(hint)
        layout.addWidget(canvas)
        canvas.setFocus()


def open_easter_egg_game(parent: QWidget | None = None) -> None:
    dialog = EasterEggGameDialog(parent)
    dialog.exec()
