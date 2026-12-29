"""Иконка в трее и её меню."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .identity import render_icon_images

HISTORY_SIZE = 8      # сколько последних фраз помнить (только в памяти, на диск не пишем)
HISTORY_LABEL = 48    # длина строки в меню


def make_icon(active: bool = True) -> QIcon:
    """Иконка — красная летучая мышь без фона (на паузе — серая), отдельно под каждый размер."""
    icon = QIcon()
    for img in render_icon_images(active):
        icon.addPixmap(QPixmap.fromImage(img))
    return icon


MENU_STYLE = """
QMenu {
    background: #221A42;
    border: 1px solid #4A3D7E; border-radius: 10px;
    padding: 6px; color: #F5EFFF; font: 10pt "Segoe UI";
}
QMenu::item { padding: 8px 28px 8px 14px; border-radius: 6px; margin: 1px 0; }
QMenu::item:selected { background: #33285F; }
QMenu::item:disabled { color: #B0A5D3; font-size: 9pt; }
QMenu::separator { height: 1px; background: #3E3270; margin: 5px 8px; }
QMenu::indicator { width: 14px; height: 14px; left: 6px; }
QMenu::indicator:checked { image: none; background: #FFD9A0; border-radius: 7px; }
"""


class Tray(QSystemTrayIcon):
    def __init__(self, on_settings: Callable[[], None], on_pause: Callable[[bool], None],
                 on_quit: Callable[[], None]) -> None:
        super().__init__(make_icon())
        menu = QMenu()
        # без системной рамки и тени, иначе скруглённые углы рисуются поверх квадратного фона
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setStyleSheet(MENU_STYLE)
        self._status = QAction("Jarvis: загружаю модель…", menu, enabled=False)
        menu.addAction(self._status)
        menu.addSeparator()
        menu.addAction("Настройки", on_settings)
        # если текст улетел не в то окно — его можно забрать отсюда
        self._history_menu = QMenu("Последние фразы", menu)
        self._history_menu.setWindowFlags(menu.windowFlags())
        self._history_menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._history_menu.setStyleSheet(MENU_STYLE)
        self._history_menu.setEnabled(False)
        menu.addMenu(self._history_menu)
        self._pause = QAction("Пауза", menu, checkable=True)
        self._pause.toggled.connect(lambda on: (self.setIcon(make_icon(not on)), on_pause(on)))
        menu.addAction(self._pause)
        menu.addSeparator()
        menu.addAction("Выход", on_quit)
        self._menu = menu
        self.setContextMenu(menu)
        self.activated.connect(
            lambda reason: on_settings() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        self.set_status("Jarvis: загружаю модель…")

    def add_history(self, text: str) -> None:
        """Запомнить распознанную фразу; клик по ней в меню копирует её в буфер обмена."""
        label = text if len(text) <= HISTORY_LABEL else text[: HISTORY_LABEL - 1].rstrip() + "…"
        action = QAction(label, self._history_menu)
        action.setData(text)
        action.setToolTip("Скопировать в буфер обмена")
        action.triggered.connect(lambda _checked=False, t=text: QGuiApplication.clipboard().setText(t))
        actions = self._history_menu.actions()
        self._history_menu.insertAction(actions[0] if actions else None, action)
        for old in self._history_menu.actions()[HISTORY_SIZE:]:
            self._history_menu.removeAction(old)
            old.deleteLater()
        self._history_menu.setEnabled(True)

    def set_status(self, text: str) -> None:
        self._status.setText(text)
        self.setToolTip(text)
