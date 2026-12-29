"""Тема «Эхо»: ночное небо, луна и летучая мышь, которая видит голосом.

У цветов есть роли: красный значит «живой голос», лунный значит «выбрано» или «готово».
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPen

BLOOD_LIGHT = QColor("#FF4D6D")  # голос
BLOOD_DARK = QColor("#8E0F2A")
MOON = QColor("#FFD9A0")         # выбрано, готово
VIOLET = QColor("#A594FF")       # думаю
ORANGE = QColor("#FF9F43")       # ошибка
NIGHT = QColor("#17122E")
DUSK = QColor("#221A42")
RAISED = QColor("#33285F")
TEXT = QColor("#F5EFFF")
MIST = QColor("#B0A5D3")

_pixel_family: str | None = None


def pixel_font(px: int) -> QFont:
    """Пиксельный шрифт для заголовков и таймера. Если файла нет, берём обычный."""
    global _pixel_family
    if _pixel_family is None:
        font_id = QFontDatabase.addApplicationFont(str(Path(__file__).with_name("pixel.ttf")))
        _pixel_family = (QFontDatabase.applicationFontFamilies(font_id) or ["Segoe UI"])[0]
    font = QFont(_pixel_family)
    font.setPixelSize(px)
    font.setStyleStrategy(QFont.StyleStrategy.NoAntialias)
    return font


# Правая половина силуэта (x от 0 до 1, y примерно от -0.45 до 0.45), левую получаем зеркалом.
# Идём от макушки между ушами по часовой: ухо → верх крыла → кончик → «зубцы» снизу → хвостик.
_BAT_RIGHT = [(0.00, -0.18), (0.07, -0.44), (0.14, -0.17), (0.32, -0.24), (0.58, -0.40), (0.84, -0.44),
              (1.00, -0.22), (0.90, 0.03), (0.80, -0.01), (0.70, 0.18), (0.58, 0.05), (0.46, 0.26),
              (0.34, 0.09), (0.21, 0.30), (0.08, 0.28), (0.00, 0.44)]


def bat_path(cx: float, cy: float, width: float) -> QPainterPath:
    """Силуэт летучей мыши шириной width с центром в (cx, cy)."""
    half = width / 2
    pts = _BAT_RIGHT + [(-x, y) for x, y in reversed(_BAT_RIGHT[1:-1])]
    path = QPainterPath(QPointF(cx + pts[0][0] * half, cy + pts[0][1] * half))
    for x, y in pts[1:]:
        path.lineTo(cx + x * half, cy + y * half)
    path.closeSubpath()
    return path


def paint_bat(p: QPainter, cx: float, cy: float, width: float, active: bool = True, eyes: bool = True,
              outline: bool = False) -> None:
    """Красная мышь с градиентом (или серая — для паузы) и светящимися глазками."""
    half = width / 2
    grad = QLinearGradient(cx, cy - half * 0.45, cx, cy + half * 0.45)
    if active:
        grad.setColorAt(0, BLOOD_LIGHT)
        grad.setColorAt(1, BLOOD_DARK)
    else:
        grad.setColorAt(0, QColor("#8A8590"))
        grad.setColorAt(1, QColor("#55515A"))
    # тонкая тёмная обводка — чтобы мышь читалась и на светлой панели задач
    p.setPen(QPen(QColor(20, 4, 9, 220), max(1.0, width * 0.025)) if outline else Qt.PenStyle.NoPen)
    p.setBrush(grad)
    p.drawPath(bat_path(cx, cy, width))
    p.setPen(Qt.PenStyle.NoPen)
    if eyes and width >= 28:
        p.setBrush(QColor("#FFE3E9") if active else QColor("#C9C5CC"))
        r = max(1.0, width * 0.025)
        for sx in (-1, 1):
            p.drawEllipse(QPointF(cx + sx * half * 0.06, cy - half * 0.08), r, r)

