"""Свои виджеты для окна настроек: тумблер, сегментный выбор, словарь, галерея героев."""
from __future__ import annotations

import ctypes
import math
import re
import time
from collections.abc import Callable

from PySide6.QtCore import Property, QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .textproc import parse_vocabulary
from .theme import BLOOD_LIGHT, DUSK, MIST, MOON, NIGHT, ORANGE, RAISED, TEXT, VIOLET

ACCENT = MOON
TRACK_OFF = QColor("#4A3D7E")


class Toggle(QAbstractButton):
    """Тумблер в стиле Windows 11 с плавной анимацией."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 1.0 if checked else 0.0
        # ВАЖНО: не называть свойство "pos" — так называется позиция самого виджета,
        # и анимация двигала бы весь тумблер, а не ползунок
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(42, 22)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def _get_pos(self) -> float:
        return self._pos

    def _set_pos(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, _get_pos, _set_pos)

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        track = QColor(
            int(TRACK_OFF.red() + (ACCENT.red() - TRACK_OFF.red()) * self._pos),
            int(TRACK_OFF.green() + (ACCENT.green() - TRACK_OFF.green()) * self._pos),
            int(TRACK_OFF.blue() + (ACCENT.blue() - TRACK_OFF.blue()) * self._pos),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.x() + 3 + (r.width() - d - 6) * self._pos
        p.setBrush(NIGHT if self.isChecked() else TEXT)
        p.drawEllipse(QRectF(x, r.y() + 3, d, d))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(TEXT, 1.5))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.end()


class ToggleRow(QWidget):
    """Строка «название + пояснение + тумблер». Клик по всей строке переключает."""

    def __init__(self, title: str, hint: str = "", checked: bool = False) -> None:
        super().__init__()
        self.toggle = Toggle(checked)
        self.toggle.setAccessibleName(title)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(QLabel(title, objectName="rowTitle"))
        if hint:
            text.addWidget(QLabel(hint, objectName="rowHint", wordWrap=True))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.addLayout(text, 1)
        row.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.toggle.toggle()

    def isChecked(self) -> bool:  # noqa: N802
        return self.toggle.isChecked()


class Segmented(QFrame):
    """Выбор одного варианта из нескольких — кнопки-сегменты."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[str, object]], value: object) -> None:
        super().__init__(objectName="segmented")
        self._group = QButtonGroup(self)
        self._values: dict[int, object] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        for i, (label, val) in enumerate(options):
            b = QPushButton(label, objectName="segment", checkable=True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(b, i)
            self._values[i] = val
            lay.addWidget(b, 1)
        self._group.idClicked.connect(lambda i: self.changed.emit(self._values[i]))
        self.set_value(value)

    def value(self) -> object:
        return self._values[self._group.checkedId()]

    def set_value(self, value: object) -> None:
        for i, v in self._values.items():
            if v == value:
                self._group.button(i).setChecked(True)
                return
        self._group.button(0).setChecked(True)


class Combo(QComboBox):
    """Список со своей стрелкой: в стилях Qt её можно задать только файлом картинки."""

    def paintEvent(self, e) -> None:  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(MIST, 1.8))
        x, y = self.width() - 20, self.height() / 2 - 2
        p.drawPolyline([QPointF(x, y), QPointF(x + 5, y + 5), QPointF(x + 10, y)])
        p.end()


class VocabEditor(QWidget):
    """Словарь: слова-плашки и два поля, «как слышится» и «как писать»."""

    def __init__(self, vocabulary: str) -> None:
        super().__init__()
        self.words = QListWidget(objectName="chips")
        self.words.setFlow(QListWidget.Flow.LeftToRight)
        self.words.setWrapping(True)
        self.words.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.words.setSpacing(3)
        self.words.setAccessibleName("Слова в словаре")
        self.words.itemClicked.connect(self._take_out)
        self.heard = QLineEdit(placeholderText="Как слышится: дедлок")
        self.written = QLineEdit(placeholderText="Как писать: Deadlock")
        add = QPushButton("Добавить", autoDefault=False)
        add.clicked.connect(self._add)
        for field in (self.heard, self.written):
            field.installEventFilter(self)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.heard, 1)
        row.addWidget(self.written, 1)
        row.addWidget(add)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.words, 1)
        lay.addLayout(row)
        for heard, written in parse_vocabulary(vocabulary):
            self._append(heard, written)

    def eventFilter(self, _obj, e) -> bool:  # noqa: N802
        # Enter в поле добавляет слово, а не закрывает окно кнопкой «Сохранить».
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._add()
            return True
        return False

    def _append(self, heard: str, written: str) -> None:
        item = QListWidgetItem(f"{heard} = {written}  ×" if heard else f"{written}  ×")
        item.setData(Qt.ItemDataRole.UserRole, (heard, written))
        self.words.addItem(item)

    def _add(self) -> None:
        # Запятая и «=» разделяют записи в config.json, внутри слова они сломали бы словарь.
        heard, written = (re.sub(r"[,=\s]+", " ", f.text()).strip() for f in (self.heard, self.written))
        if not written:
            self.written.setFocus()
            return
        self._append(heard, written)
        self.heard.clear()
        self.written.clear()
        self.heard.setFocus()

    def _take_out(self, item: QListWidgetItem) -> None:
        """Слово уходит из списка обратно в поля: можно поправить или просто забыть про него."""
        heard, written = item.data(Qt.ItemDataRole.UserRole)
        self.words.takeItem(self.words.row(item))
        self.heard.setText(heard)
        self.written.setText(written)

    def value(self) -> str:
        pairs = [self.words.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.words.count())]
        return ", ".join(f"{heard} = {written}" if heard else written for heard, written in pairs)


def dark_title_bar(widget: QWidget) -> None:
    """Тёмный заголовок окна Windows 11 в цвет неба (на старых Windows просто ничего не делает)."""
    try:
        hwnd = int(widget.winId())
        dwm = ctypes.WinDLL("dwmapi")
        on = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), 4)  # DWMWA_USE_IMMERSIVE_DARK_MODE
        colorref = ctypes.c_int(NIGHT.red() | (NIGHT.green() << 8) | (NIGHT.blue() << 16))
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colorref), 4)  # DWMWA_CAPTION_COLOR
    except Exception:  # noqa: BLE001 — косметика, не критично
        pass


PREVIEW_CYCLE = (("listening", BLOOD_LIGHT, 2.4), ("processing", VIOLET, 1.2),
                 ("result", MOON, 1.8), ("error", ORANGE, 1.2))


def preview_frame(t: float) -> tuple[str, QColor, float, float]:
    """Какое состояние показывать в превью в момент t: (состояние, цвет, громкость, since)."""
    total = sum(d for *_x, d in PREVIEW_CYCLE)
    pos = t % total
    for state, color, dur in PREVIEW_CYCLE:
        if pos < dur:
            break
        pos -= dur
    level = 0.08 + 0.08 * math.sin(t * 9) if state == "listening" else 0.0
    return state, color, level, pos


class MascotCard(QAbstractButton):
    """Карточка персонажа: живое превью + имя. У выбранной лунная рамка."""

    def __init__(self, key: str, title: str, scale: int = 4) -> None:
        super().__init__()
        from .mascot import SIZE
        self.key = key
        self.setText(title)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._px = SIZE * scale
        self._offset = (hash(key) % 7) * 0.37     # чтобы герои не двигались строго синхронно
        self.setMinimumWidth(self._px + 22)
        self.setFixedHeight(self._px + 40)
        self.setAccessibleName(title)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _e) -> None:  # noqa: N802
        from .mascot import render
        t = time.monotonic() + self._offset
        state, color, level, since = preview_frame(t)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on, hover = self.isChecked(), self.underMouse()
        p.setBrush(RAISED if on or hover else DUSK)
        p.setPen(QPen(MOON, 2) if on else QPen(TEXT, 1.5) if self.hasFocus() else QPen(RAISED, 1))
        p.drawRoundedRect(r, 8, 8)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        img = render(self.key, state, level, t, color, since=since)
        p.drawImage(QRectF((self.width() - self._px) / 2, 8, self._px, self._px), img)
        p.setPen(MOON if on else MIST)
        f = QFont("Segoe UI", 9)
        f.setBold(on)
        p.setFont(f)
        p.drawText(QRectF(0, self._px + 10, self.width(), 24), int(Qt.AlignmentFlag.AlignCenter), self.text())
        p.end()


class MascotPicker(QWidget):
    """Галерея персонажей: все анимируются, клик выбирает."""

    changed = Signal(object)

    def __init__(self, names: dict[str, str], value: str) -> None:
        super().__init__()
        self._group = QButtonGroup(self)
        self._cards: dict[str, MascotCard] = {}
        lay = QGridLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        # Четыре столбца помещаются при минимальной ширине окна. Последний ряд по центру.
        cols = min(4, len(names))
        for i, (key, title) in enumerate(names.items()):
            c = MascotCard(key, title)
            self._group.addButton(c)
            self._cards[key] = c
            row, col = divmod(i, cols)
            offset = max(0, (row + 1) * cols - len(names))
            lay.addWidget(c, row, 2 * col + offset, 1, 2)
        for col in range(2 * cols):
            lay.setColumnStretch(col, 1)
        self._group.buttonClicked.connect(lambda b: self.changed.emit(b.key))
        (self._cards.get(value) or next(iter(self._cards.values()))).setChecked(True)
        self._timer = QTimer(self, interval=40, timeout=self._tick)
        self._timer.start()

    def _tick(self) -> None:
        for c in self._cards.values():
            c.update()

    def card(self, key: str) -> MascotCard:
        return self._cards[key]

    def value(self) -> str:
        return self._group.checkedButton().key
