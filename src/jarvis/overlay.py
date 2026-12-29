"""Плашка поверх всех окон. Никогда не забирает фокус и пропускает клики насквозь.

Пока говоришь, за героем тянется волна твоего голоса. Отпустил клавишу: волна замирает,
по ней бежит огонёк, а потом на её месте появляется текст.
"""
from __future__ import annotations

import ctypes
import math
import time
from collections import deque
from collections.abc import Callable
from ctypes import wintypes

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .config import Config
from .mascot import SIZE as SPRITE_PIXELS
from .mascot import render as render_mascot
from .theme import BLOOD_LIGHT, MIST, MOON, NIGHT, ORANGE, TEXT, VIOLET

EDGE = 80                    # отступ от края экрана
SPRITE = SPRITE_PIXELS * 4   # герой крупный: стоит внутри плашки, а голова торчит наружу
HEAD = 30                    # место над плашкой для головы и прыжка
PLATE = 56                   # высота плашки с одной или двумя строками
PAD_X, PAD_Y = 18, 10
TEXT_X = SPRITE + 16         # где начинаются волна и текст
BARS = 44                    # столбиков в волне
BAR_STEP = 5
WAVE_W = BARS * BAR_STEP
SIDE_W = 92                  # место справа от волны: таймер или «Думаю»
FPS_MS = 33                  # ~30 кадров в секунду
TYPE_S = 0.35                # за сколько «машинка» допечатывает любую фразу на плашке


def typed(text: str, elapsed: float) -> str:
    """Эффект печатной машинки для текста на плашке (в окно сам текст вставляется сразу)."""
    if elapsed <= 0:
        return ""
    return text[: int(len(text) * min(1.0, elapsed / TYPE_S))]


_user32 = ctypes.WinDLL("user32")
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x20, 0x80, 0x08000000
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40


class Overlay(QWidget):
    def __init__(self, level_provider: Callable[[], float], cfg: Config) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._level_provider = level_provider
        self._cfg = cfg
        self._font = QFont(["Segoe UI Variable Text", "Segoe UI"])
        self._font.setPixelSize(17)
        self._color = BLOOD_LIGHT
        self._text = ""
        self._started = 0.0
        self._mode = "hidden"
        self._mode_since = 0.0
        self._level = 0.0
        self._wave: deque[float] = deque([0.0] * BARS, maxlen=BARS)

        self._pop = 1.0
        self._tick = QTimer(self, interval=FPS_MS, timeout=self._on_tick)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self.hide)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(140)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        # «выпрыгивание» при появлении: чуть меньше → чуть больше → на место
        # (свойство не называем "pos"/"scale" — это занятые имена у QWidget)
        self._pop_anim = QPropertyAnimation(self, b"pop", self)
        self._pop_anim.setDuration(260)
        self._pop_anim.setStartValue(0.0)
        self._pop_anim.setEndValue(1.0)
        self._pop_anim.setEasingCurve(QEasingCurve.Type.OutBack)

    def _get_pop(self) -> float:
        return self._pop

    def _set_pop(self, v: float) -> None:
        self._pop = v
        self.update()

    pop = Property(float, _get_pop, _set_pop)

    # ------------------------------------------------------------- UiSink
    def show_listening(self) -> None:
        self._started = time.monotonic()
        self._level = 0.0
        self._wave.extend([0.0] * BARS)
        self._set("listening", BLOOD_LIGHT, "")

    def show_processing(self) -> None:
        self._set("processing", VIOLET, "")

    def show_result(self, text: str) -> None:
        self._set("result", MOON, text)
        self._hide_timer.start(int(self._cfg.result_seconds * 1000))

    def show_error(self, msg: str) -> None:
        self._set("error", ORANGE, msg)
        self._hide_timer.start(3000)

    def hide(self) -> None:  # noqa: D102 — переопределяет QWidget.hide
        self._tick.stop()
        self._hide_timer.stop()
        self._mode = "hidden"
        super().hide()

    def apply_config(self, cfg: Config) -> None:
        self._cfg = cfg
        if not cfg.overlay_enabled:
            self.hide()
        elif self.isVisible():
            self._place()

    # ------------------------------------------------------------- внутреннее
    def _set(self, mode: str, color: QColor, text: str) -> None:
        if mode != self._mode:
            self._mode_since = time.monotonic()   # для разовых анимаций: прыжок, тряска
        if not self._cfg.overlay_enabled:
            return
        self._hide_timer.stop()
        appearing = not self.isVisible()
        self._mode, self._color, self._text = mode, color, text
        self._tick.start()
        self._place()
        if appearing:
            self.setWindowOpacity(0.0)
            super().show()
            self._make_click_through()
            self._fade.stop()
            self._fade.setStartValue(0.0)
            self._fade.setEndValue(1.0)
            self._fade.start()
            self._pop_anim.stop()
            self._pop_anim.start()
        self._raise_topmost()
        self.update()

    def _place(self) -> None:
        screen = QGuiApplication.primaryScreen().availableGeometry()
        w, plate = TEXT_X + WAVE_W + SIDE_W + PAD_X, PLATE
        if self._text:
            fm = QFontMetrics(self._font)
            limit = int(screen.width() * 0.5) - TEXT_X - PAD_X
            br = fm.boundingRect(0, 0, limit, 10_000, int(Qt.TextFlag.TextWordWrap), self._text)
            w = max(260, br.width() + TEXT_X + PAD_X + 6)              # +6: запас от лишнего переноса
            plate = max(PLATE, min(br.height(), fm.lineSpacing() * 4) + 2 * PAD_Y)   # не больше четырёх строк
        h = plate + HEAD
        x = screen.x() + (screen.width() - w) // 2
        if self._cfg.overlay_position == "top":
            y = screen.y() + EDGE - HEAD
        else:
            y = screen.y() + screen.height() - h - EDGE
        self.setGeometry(x, y, w, h)

    def _make_click_through(self) -> None:
        hwnd = int(self.winId())
        ex = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                                  ex | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)

    def _raise_topmost(self) -> None:
        # игры в режиме «окно без рамки» тоже бывают topmost — поднимаемся над ними, не трогая фокус
        _user32.SetWindowPos(int(self.winId()), HWND_TOPMOST, 0, 0, 0, 0,
                             SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def _on_tick(self) -> None:
        if self._mode == "listening":
            level = self._level_provider()
            self._level = max(level, self._level * 0.8)  # рот и рамка гаснут плавно
            self._wave.append(min(1.0, level * 6) ** 0.7)  # обычная речь даёт всего 0.04–0.10
        self.update()

    def _paint_wave(self, p: QPainter, middle: float) -> None:
        now = time.monotonic()
        light = (now * 1.1 % 1.3 - 0.15) * BARS              # огонёк, который бежит по волне
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(self._wave):
            if self._mode == "listening":
                color = QColor(BLOOD_LIGHT)
                color.setAlphaF(0.25 + 0.75 * i / BARS)       # старые звуки тают слева
                height = 4 + 30 * v
            else:
                near = max(0.0, 1 - abs(i - light) / 6)
                color = QColor(VIOLET)
                color.setAlphaF(0.35 + 0.65 * near)
                height = 4 + 18 * v + 8 * near
            p.setBrush(color)
            p.drawRoundedRect(QRectF(TEXT_X + i * BAR_STEP, middle - height / 2, 3, height), 1.5, 1.5)
        side = QRectF(TEXT_X + WAVE_W, middle - 14, SIDE_W, 28)
        s = int(now - self._started)
        p.setFont(self._font)
        p.setPen(TEXT if self._mode == "listening" else MIST)
        p.drawText(side, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                   f"{s // 60}:{s % 60:02d}" if self._mode == "listening" else "Думаю")

    def paintEvent(self, _event) -> None:  # noqa: N802
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._pop != 1.0:   # анимация появления: масштаб от центра
            k = 0.86 + 0.14 * self._pop
            c = QRectF(self.rect()).center()
            p.translate(c)
            p.scale(k, k)
            p.translate(-c)
        plate = QRectF(1, HEAD, self.width() - 2, self.height() - HEAD - 1)
        voice = min(1.0, self._level * 6) if self._mode == "listening" else 0.0
        border = QColor(self._color)
        border.setAlphaF(0.35 + 0.65 * voice if self._mode == "listening" else 0.7)
        background = QColor(NIGHT)
        background.setAlpha(244)
        p.setBrush(background)
        p.setPen(QPen(border, 2))
        p.drawRoundedRect(plate, 12, 12)

        middle = plate.center().y()
        if self._mode in ("listening", "processing"):
            self._paint_wave(p, middle)
        else:
            p.setFont(self._font)
            p.setPen(ORANGE if self._mode == "error" else TEXT)
            shown = self._text if self._mode == "error" else typed(self._text, now - self._mode_since)
            box = QRectF(TEXT_X, plate.y() + PAD_Y, self.width() - TEXT_X - PAD_X + 4, plate.height() - 2 * PAD_Y)
            p.drawText(box, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                                | Qt.TextFlag.TextWordWrap), shown)

        # Герой поверх всего: ноги на нижнем краю плашки, голова выше её верхнего края.
        sprite = render_mascot(self._cfg.mascot, self._mode, self._level, now, self._color,
                               since=now - self._mode_since)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)  # пиксели должны быть чёткими
        p.drawImage(QRectF(8, plate.bottom() - SPRITE + 2, SPRITE, SPRITE), sprite)
        p.end()
