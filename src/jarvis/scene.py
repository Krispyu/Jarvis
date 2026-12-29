"""Ночная сцена в настройках: луна, крыши и выбранный герой, который слышит твой микрофон.

Всё рисуется на маленьком холсте и растягивается в PIX раз без сглаживания,
поэтому фон и герои сделаны из пикселей одного стиля.
"""
from __future__ import annotations

import math
import random
import time
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QWidget

from .mascot import render
from .theme import BLOOD_LIGHT, MOON

PIX = 4              # сколько экранных точек в одном «пикселе» сцены
HERO = 200           # размер героя на экране
LEDGE = 0.70         # на какой доле высоты карниз, где стоит герой
RING_SPEED = 34      # пикселей сцены в секунду
RING_LIFE = 2.2
VOICE = 0.03         # с какой громкости голос пускает эхо
SKY = ((23, 18, 46), (43, 30, 88), (98, 50, 116), (196, 92, 118))   # от зенита к горизонту
BAYER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16 - 0.5
BAT = (("X.....X", "XX.X.XX", ".XXXXX.", "...X..."),      # крылья вверх
       (".......", "..X.X..", "XXXXXXX", "X..X..X"))      # крылья вниз
LOGO = ("..##..##..###..#...#.###..####",
        "...#.#..#.#..#.#...#..#..#....",
        "...#.####.###...#.#...#...###.",
        "#..#.#..#.#..#..#.#...#......#",
        ".##..#..#.#..#...#...###.####.")


def build_scene(w: int, h: int) -> tuple[QImage, list[tuple[int, int]]]:
    """Неподвижная часть сцены и места звёзд. Один размер всегда даёт одну картинку."""
    rnd = random.Random(7)
    ledge = int(h * LEDGE)
    yy, xx = np.mgrid[0:h, 0:w]
    # Небо из десяти ступеней, границы между ними размыты узором Байера, как в старых играх.
    f = np.clip(yy / ledge, 0, 1) * 9 + np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w]
    f = np.clip(np.round(f), 0, 9) / 9
    img = np.stack([np.interp(f, np.linspace(0, 1, len(SKY)), [c[i] for c in SKY]) for i in range(3)], -1)

    cx, cy, r = w // 2, int(h * 0.40), int(w * 0.36)
    d = np.hypot(xx - cx, yy - cy)
    for halo, a in ((r + 10, 0.10), (r + 5, 0.16)):
        img[d < halo] = img[d < halo] * (1 - a) + np.array([255, 217, 160]) * a
    img[d < r] = (255, 217, 160)
    img[(d < r) & (np.hypot(xx - cx + 5, yy - cy + 5) > r - 1)] = (236, 178, 138)
    for x, y, cr in ((-15, -11, 4), (13, -16, 3), (17, 6, 5), (-18, 9, 3)):
        img[(np.hypot(xx - cx - x, yy - cy - y) < cr) & (d < r)] = (236, 178, 138)
    stars = [(x, y) for x, y in ((rnd.randrange(w), rnd.randrange(int(h * 0.5))) for _ in range(46))
             if math.hypot(x - cx, y - cy) > r + 8 and not (x < 40 and y < 24)]

    for color, low, high in (((58, 36, 92), 10, 30), ((36, 25, 66), 3, 17)):   # дальние и ближние дома
        x = -2
        while x < w:
            width, top = rnd.randrange(7, 15), ledge - rnd.randrange(low, high)
            x0, x1 = max(0, x), min(w, x + width)
            img[top:ledge, x0:x1] = color
            if rnd.random() < 0.45:                                        # острая крыша
                for k in range(width // 2):
                    img[max(0, top - k - 1), max(0, x + k):max(0, min(w, x + width - k))] = color
            for wy in range(top + 3, ledge - 2, 5):
                for wx in range(x0 + 2, x1 - 2, 4):
                    if rnd.random() < 0.28:
                        img[wy:wy + 2, wx] = (255, 196, 120)
            x += width + rnd.randrange(0, 3)

    img[ledge:] = (23, 18, 46)                                            # стена под карнизом
    img[ledge:ledge + 1] = (124, 98, 176)
    img[ledge + 1:ledge + 3] = (62, 50, 112)
    for row, y in enumerate(range(ledge + 6, h, 6)):                      # редкие кирпичи
        for x in range((row % 2) * 6, w, 12):
            if rnd.random() < 0.22:
                img[y:y + 2, x:x + 5] = (32, 25, 60)
    for y, row in enumerate(LOGO):
        for x, ch in enumerate(row):
            if ch == "#":
                img[6 + y, 6 + x] = (245, 239, 255)
    data = img.astype(np.uint8).copy()
    return QImage(data.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy(), stars


class Stage(QWidget):
    """Живая сцена: герой открывает рот от голоса, а от него к луне расходится эхо."""

    def __init__(self, level_provider: Callable[[], float], mascot: str) -> None:
        super().__init__()
        self._provider = level_provider
        self.mascot = mascot
        self._level = 0.0
        self._rings: list[tuple[float, float]] = []      # (когда появилось, сила)
        self._scene: QImage | None = None
        self._stars: list[tuple[int, int]] = []
        self._timer = QTimer(self, interval=33, timeout=self._tick)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        self._timer.start()

    def hideEvent(self, e) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(e)

    def resizeEvent(self, _e) -> None:  # noqa: N802
        self._scene, self._stars = build_scene(self.width() // PIX + 1, self.height() // PIX + 1)

    def _tick(self) -> None:
        now = time.monotonic()
        self._level = max(self._provider(), self._level * 0.8)
        self._rings = [r for r in self._rings if now - r[0] < RING_LIFE]
        if self._level > VOICE and (not self._rings or now - self._rings[-1][0] > 0.28):
            self._rings.append((now, min(1.0, self._level * 6)))
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        if self._scene is None:
            return
        now = time.monotonic()
        w, h = self._scene.width(), self._scene.height()
        ledge = int(h * LEDGE)
        frame = self._scene.copy()
        p = QPainter(frame)
        for i, (x, y) in enumerate(self._stars):
            p.fillRect(x, y, 1, 1, QColor(255, 240, 220, int(90 + 110 * (0.5 + 0.5 * math.sin(now * 1.3 + i * 2.1)))))
        # Мышь облетает луну раз в 26 секунд.
        bx, by = int((now / 26 % 1) * (w + 30)) - 15, int(h * 0.17 + 4 * math.sin(now * 1.1))
        for y, row in enumerate(BAT[int(now * 7) % 2]):
            for x, ch in enumerate(row):
                if ch == "X":
                    p.fillRect(bx + x, by + y, 1, 1, QColor("#17122E"))
        p.setClipRect(0, 0, w, ledge)
        for born, power in self._rings:
            age = now - born
            ring = QColor(BLOOD_LIGHT)
            ring.setAlphaF(power * (1 - age / RING_LIFE))
            p.setPen(ring)
            p.setBrush(Qt.BrushStyle.NoBrush)
            radius = round(16 + age * RING_SPEED)
            p.drawEllipse(w // 2 - radius, ledge - 20 - radius, radius * 2, radius * 2)
        p.end()

        p = QPainter(self)
        p.drawImage(QRectF(0, 0, w * PIX, h * PIX), frame)
        hero = render(self.mascot, "listening", self._level, now, MOON if self._level < VOICE else BLOOD_LIGHT)
        # Нижние два ряда холста героя пустые: ставим ногами ровно на карниз.
        p.drawImage(QRectF((self.width() - HERO) // 2, ledge * PIX - HERO * 0.9, HERO, HERO), hero)
        p.end()
