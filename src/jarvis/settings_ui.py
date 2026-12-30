"""Окно настроек Jarvis: слева живая сцена с героем, справа четыре страницы."""
from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton,
                               QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from . import update
from .config import Config
from .hotkey import vk_name
from .mascot import MASCOT_NAMES
from .paths import GIGAAM
from .scene import Stage
from .theme import pixel_font
from .tray import make_icon
from .widgets import Combo, MascotPicker, Segmented, ToggleRow, VocabEditor, dark_title_bar

log = logging.getLogger(__name__)

STYLE = """
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 14px; }
QDialog { background: #221A42; }
QLabel { color: #F5EFFF; background: transparent; }
QLabel#hint, QLabel#rowHint { color: #B0A5D3; font-size: 13px; }
QLabel#status { color: #FFD9A0; }
QLabel#status[bad="true"] { color: #FF9F43; }
QLabel#stageHint { color: #F5EFFF; }
QPushButton#keycap {
    background: #F5EFFF; color: #17122E; border: none; border-bottom: 5px solid #A594FF;
    border-radius: 8px; padding: 9px 18px 7px 18px; font-size: 17px; font-weight: 600;
}
QPushButton#keycap:hover { background: #FFFFFF; }
QPushButton#keycap:focus { border: 2px solid #FFD9A0; border-bottom: 5px solid #FFD9A0; }
QPushButton#keycap:disabled { background: #FF4D6D; color: #17122E; border-bottom-color: #8E0F2A; }
QFrame#line { background: #3E3270; border: none; }
QPushButton#tab {
    background: transparent; color: #B0A5D3; border: none; border-bottom: 4px solid transparent;
    border-radius: 0; padding: 10px 2px 8px 2px;
}
QPushButton#tab:hover, QPushButton#tab:focus { color: #F5EFFF; }
QPushButton#tab:checked { color: #FFD9A0; border-bottom-color: #FFD9A0; }
QComboBox, QLineEdit {
    background: #17122E; border: 1px solid #4A3D7E; border-radius: 8px; padding: 9px 12px; color: #F5EFFF;
    selection-background-color: #A594FF; selection-color: #17122E;
}
QComboBox:hover, QLineEdit:hover { border-color: #7D6DBB; }
QComboBox:focus, QLineEdit:focus { border-color: #FFD9A0; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox QAbstractItemView {
    background: #17122E; color: #F5EFFF; border: 1px solid #4A3D7E; outline: none; padding: 4px;
    selection-background-color: #33285F; selection-color: #FFD9A0;
}
QFrame#segmented { background: #17122E; border: 1px solid #4A3D7E; border-radius: 9px; }
QPushButton#segment { background: transparent; border: none; border-radius: 6px; padding: 7px 12px; color: #B0A5D3; }
QPushButton#segment:hover, QPushButton#segment:focus { color: #F5EFFF; background: #33285F; }
QPushButton#segment:checked { background: #FFD9A0; color: #17122E; font-weight: 600; }
QPushButton#segment:disabled { color: #6F639A; }
QPushButton#segment:checked:disabled { background: #4A3D7E; color: #F5EFFF; }
QListWidget#chips { background: transparent; border: none; outline: none; }
QListWidget#chips::item { background: #33285F; color: #F5EFFF; border-radius: 6px; padding: 6px 10px; }
QListWidget#chips::item:hover, QListWidget#chips::item:selected { background: #4A3D7E; color: #F5EFFF; }
QPushButton { background: #33285F; color: #F5EFFF; border: 1px solid #33285F; border-radius: 8px; padding: 9px 18px; }
QPushButton:hover { background: #4A3D7E; }
QPushButton:focus { border-color: #FFD9A0; }
QPushButton#primary { background: #FFD9A0; color: #17122E; border-color: #FFD9A0; font-weight: 600; }
QPushButton#primary:hover { background: #FFE8C6; }
QPushButton#primary:focus { border-color: #FFFFFF; }
QScrollArea, QScrollArea > QWidget > QWidget#page { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #4A3D7E; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
"""


def _hint(text: str) -> QLabel:
    return QLabel(text, objectName="hint", wordWrap=True)


def _setting(title: str, control: QWidget, hint: str = "") -> QVBoxLayout:
    """Название, под ним сам переключатель и пояснение."""
    box = QVBoxLayout()
    box.setSpacing(7)
    box.addWidget(QLabel(title))
    box.addWidget(control)
    if hint:
        box.addWidget(_hint(hint))
    return box


def _page(*rows: QWidget | QLayout, stretch_last: bool = False) -> QWidget:
    """Страница: настройки сверху вниз через тонкую линию."""
    page = QWidget(objectName="page")
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(16)
    for i, row in enumerate(rows):
        if i:
            line = QFrame(objectName="line")
            line.setFixedHeight(1)
            lay.addWidget(line)
        last = stretch_last and i == len(rows) - 1
        lay.addWidget(row, last) if isinstance(row, QWidget) else lay.addLayout(row, last)
    if not stretch_last:
        lay.addStretch(1)
    return page


class UpdateRow(QWidget):
    """Версия программы и кнопка «Обновить»."""

    finished = Signal(str, str)      # (что написать, что будет на кнопке)

    def __init__(self, on_restart: Callable[[], None]) -> None:
        super().__init__()
        self._on_restart = on_restart
        self._note = _hint("Скачает свежую версию с GitHub. Настройки останутся.")
        self._button = QPushButton("Обновить", autoDefault=False)
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._button.clicked.connect(self._click)
        self.finished.connect(self._show)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(QLabel(f"Версия {update.VERSION}"))
        text.addWidget(self._note)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        row.addLayout(text, 1)
        row.addWidget(self._button, 0, Qt.AlignmentFlag.AlignVCenter)
        if update.ready:
            self._show(f"Версия {update.ready} уже скачана. Осталось перезапустить.", "Перезапустить")

    def _show(self, note: str, button: str) -> None:
        self._note.setText(note)
        self._button.setText(button)
        self._button.setEnabled(True)

    def _click(self) -> None:
        action = self._button.text()
        if action == "Перезапустить":
            self._on_restart()
        elif action == "Скачать установщик":
            QDesktopServices.openUrl(QUrl(update.SETUP_PAGE))
        else:
            self._note.setText("Ищу и скачиваю новую версию…")
            self._button.setEnabled(False)
            threading.Thread(target=self._work, name="update", daemon=True).start()

    def _work(self) -> None:
        try:
            version = update.fetch()
            result = ((f"Версия {version} скачана. Осталось перезапустить.", "Перезапустить") if version
                      else ("У тебя самая свежая версия.", "Обновить"))
        except update.NeedsSetup as e:
            result = (f"Версия {e} ставится новым установщиком. Настройки останутся.", "Скачать установщик")
        except Exception:
            log.exception("обновление не удалось")
            result = ("Не получилось обновить. Проверь интернет и попробуй ещё раз.", "Обновить")
        self.finished.emit(*result)


class WhisperRow(QWidget):
    """Кнопка, которая докачивает Whisper: в установщике для друзей его нет."""

    progress = Signal(int)
    finished = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self._note = _hint(f"Whisper нужно один раз скачать, это {update.WHISPER_MB} МБ. "
                           "Он работает медленнее GigaAM и в русском чаще ошибается.")
        self._button = QPushButton("Скачать", autoDefault=False)
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._button.clicked.connect(self._click)
        self.progress.connect(lambda p: self._note.setText(
            f"Скачиваю Whisper: {p}%. Не закрывай Jarvis." if p < 100 else "Распаковываю…"))
        self.finished.connect(self._done)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        row.addWidget(self._note, 1)
        row.addWidget(self._button, 0, Qt.AlignmentFlag.AlignVCenter)

    def _click(self) -> None:
        self._button.setEnabled(False)
        self._note.setText("Начинаю скачивать…")
        threading.Thread(target=self._work, name="whisper", daemon=True).start()

    def _work(self) -> None:
        try:
            update.fetch_whisper(self.progress.emit)
        except Exception:
            log.exception("Whisper не скачался")
        self.finished.emit(update.has_whisper())

    def _done(self, ok: bool) -> None:
        self._button.setEnabled(True)
        if not ok:
            self._note.setText("Не получилось скачать. Проверь интернет и место на диске и попробуй ещё раз.")


class SettingsDialog(QDialog):
    captured = Signal(int)

    def __init__(self, cfg: Config, mics: list[str], status_text: str, status_ok: bool,
                 level_provider: Callable[[], float],
                 capture_key: Callable[[Callable[[int], None]], None],
                 cancel_capture: Callable[[], None],
                 on_save: Callable[[Config], None],
                 on_restart: Callable[[], None] = lambda: None) -> None:
        super().__init__(None, Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("Jarvis")
        self.setWindowIcon(make_icon())
        self.setStyleSheet(STYLE)
        # На ноутбуках с масштабом 125–150% места мало: окно ужимается, страницы прокручиваются, кнопки видны всегда.
        screen = self.screen().availableGeometry()
        self.setMinimumSize(min(900, screen.width()), min(480, screen.height() - 40))
        self.resize(min(960, screen.width()), min(800, screen.height() - 40))
        self._cfg = cfg
        self._vk = cfg.hotkey_vk
        self._capture_key = capture_key
        self._cancel_capture = cancel_capture
        self._on_save = on_save
        self.captured.connect(self._got_key)
        mascot = cfg.mascot if cfg.mascot in MASCOT_NAMES else "robot"

        # ---------------------------------------------------------- сцена слева
        self.stage = Stage(level_provider, mascot)
        self.stage.setFixedWidth(320)
        self.status_label = QLabel(objectName="status", wordWrap=True)
        self.set_status(status_text, status_ok)
        self.key_btn = QPushButton(vk_name(self._vk), objectName="keycap", autoDefault=False)
        self.key_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.key_btn.setToolTip("Поменять клавишу")
        self.key_btn.setAccessibleName("Клавиша записи. Нажми, чтобы поменять")
        self.key_btn.clicked.connect(self._start_capture)
        self.key_hint = QLabel(objectName="stageHint", wordWrap=True, alignment=Qt.AlignmentFlag.AlignHCenter)
        self._show_key()
        left = QVBoxLayout(self.stage)
        left.setContentsMargins(24, 52, 24, 22)   # сверху логотип, он часть сцены
        left.setSpacing(10)
        left.addWidget(self.status_label)
        left.addStretch(1)
        left.addWidget(self.key_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        left.addWidget(self.key_hint)

        # ---------------------------------------------------------- голос
        self.mic = Combo()
        self.mic.addItem("Как в Windows", None)
        for mic in mics:
            self.mic.addItem(mic, mic)
        if cfg.mic_device and cfg.mic_device not in mics:
            self.mic.addItem(cfg.mic_device, cfg.mic_device)
        self.mic.setCurrentIndex(max(0, self.mic.findData(cfg.mic_device)))
        whisper = not GIGAAM.is_dir()
        self._both = not whisper
        self.engine = Segmented([("GigaAM, лучше для русского", "gigaam"), ("Whisper", "whisper")],
                                "whisper" if whisper else cfg.engine if update.has_whisper() else "gigaam")
        self.language = Segmented([("Сам поймёт", "auto"), ("Русский", "ru"), ("Английский", "en")], cfg.language)
        language_box = QWidget()
        language_row = _setting("Язык для Whisper", self.language)
        language_row.setContentsMargins(0, 0, 0, 0)
        language_box.setLayout(language_row)
        download = WhisperRow()

        def show_whisper(*_) -> None:
            chosen = self.engine.value() == "whisper"
            language_box.setVisible(chosen and update.has_whisper())
            download.setVisible(chosen and not update.has_whisper())

        show_whisper()
        self.engine.changed.connect(show_whisper)
        download.finished.connect(show_whisper)
        engine_row = _setting("Кто распознаёт речь", self.engine,
                              "GigaAM сама ставит знаки препинания, понимает русский вместе с английским "
                              "и не занимает видеокарту.")
        engine_box = QWidget()
        engine_row.setContentsMargins(0, 0, 0, 0)
        engine_box.setLayout(engine_row)
        rows = [_setting("Микрофон", self.mic, "Скажи что-нибудь. Если герой слева заговорил, микрофон работает.")]
        if self._both:
            engine_row.addSpacing(8)
            engine_row.addWidget(language_box)
            engine_row.addWidget(download)
            rows.append(engine_box)
        elif whisper:
            rows.append(language_box)
        voice = _page(*rows)

        # ---------------------------------------------------------- текст
        self.mode = Segmented([("Печатать по буквам", "type"), ("Вставлять через Ctrl+V", "paste")], cfg.input_mode)
        self.strip_dot = ToggleRow("Убирать точку в конце", "Как обычно пишут в чатах", cfg.strip_trailing_period)
        self.add_space = ToggleRow("Ставить пробел после фразы", "Чтобы следующая фраза не слиплась с этой",
                                   cfg.add_trailing_space)
        self.keep = ToggleRow("Оставлять сказанное в буфере обмена", "Чтобы вставить последнюю фразу ещё раз через Ctrl+V",
                              cfg.keep_in_clipboard)
        self.vocabulary = VocabEditor(cfg.vocabulary)
        vocab = QVBoxLayout()
        vocab.setSpacing(7)
        vocab.addWidget(QLabel("Словарь"))
        vocab.addWidget(_hint("Ники, герои и названия, которые Jarvis пишет не так. "
                              "Нажми на слово, чтобы поправить или убрать его."))
        vocab.addWidget(self.vocabulary, 1)
        toggles = QVBoxLayout()
        toggles.addWidget(self.strip_dot)
        toggles.addWidget(self.add_space)
        toggles.addWidget(self.keep)
        text = _page(
            _setting("Как вводить текст", self.mode, "Если игра не принимает буквы, выбери Ctrl+V."),
            toggles, vocab, stretch_last=True)

        # ---------------------------------------------------------- герой
        self.mascot = MascotPicker(MASCOT_NAMES, mascot)
        self.mascot.changed.connect(lambda key: setattr(self.stage, "mascot", key))
        self.overlay_on = ToggleRow("Показывать героя поверх окон", "Пока говоришь и когда текст готов",
                                    cfg.overlay_enabled)
        self.position = Segmented([("Внизу экрана", "bottom"), ("Вверху экрана", "top")], cfg.overlay_position)
        self.position.setEnabled(cfg.overlay_enabled)
        self.overlay_on.toggle.toggled.connect(self.position.setEnabled)
        place = QVBoxLayout()
        place.setSpacing(10)
        place.addWidget(self.overlay_on)
        place.addWidget(self.position)
        hero = _page(self.mascot, place)

        # ---------------------------------------------------------- система
        self.autostart = ToggleRow("Запускать вместе с Windows", "Jarvis тихо появится возле часов", cfg.autostart)
        system = _page(self.autostart, UpdateRow(on_restart),
                       _hint("Если игра запущена от имени администратора, запусти так же и Jarvis. "
                             "Иначе Windows не даст ему печатать в игру."))

        # ---------------------------------------------------------- вкладки и кнопки
        pages = QStackedWidget()
        tabs = QHBoxLayout()
        tabs.setSpacing(26)
        self._tabs = QButtonGroup(self)
        family = pixel_font(20).family()
        for i, (title, page) in enumerate((("Голос", voice), ("Текст", text), ("Герой", hero), ("Система", system))):
            tab = QPushButton(title, objectName="tab", checkable=True, autoDefault=False)
            tab.setStyleSheet(f"font-family: '{family}'; font-size: 20px;")
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            self._tabs.addButton(tab, i)
            tabs.addWidget(tab)
            scroll = QScrollArea(widgetResizable=True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            pages.addWidget(scroll)
        tabs.addStretch(1)
        self._tabs.idClicked.connect(pages.setCurrentIndex)
        self._tabs.button(0).setChecked(True)

        save = QPushButton("Сохранить", objectName="primary")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setDefault(True)
        save.clicked.connect(self._save)
        cancel = QPushButton("Отмена", autoDefault=False)
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)

        right = QVBoxLayout()
        right.setContentsMargins(32, 14, 32, 22)
        right.setSpacing(20)
        right.addLayout(tabs)
        right.addWidget(pages, 1)
        right.addLayout(buttons)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.stage)
        root.addLayout(right, 1)

    def set_status(self, text: str, ok: bool) -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("bad", not ok)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def showEvent(self, e) -> None:  # noqa: N802
        super().showEvent(e)
        dark_title_bar(self)

    def closeEvent(self, e) -> None:  # noqa: N802
        """Крестик тоже сохраняет: раньше изменения молча пропадали. Отменяет только «Отмена»."""
        if self.isVisible():
            self._save()
        super().closeEvent(e)

    def done(self, result: int) -> None:  # вызывается и при «Сохранить», и при «Отмена»/крестике
        self._cancel_capture()  # иначе следующая клавиша где угодно была бы съедена
        super().done(result)

    def _show_key(self) -> None:
        self.key_btn.setText(vk_name(self._vk))
        self.key_btn.setEnabled(True)
        self.key_hint.setText("Зажми, говори, отпусти.\nНажми на клавишу, чтобы поменять её.")

    def _start_capture(self) -> None:
        self.key_btn.setText("Жду клавишу…")
        self.key_btn.setEnabled(False)
        self.key_hint.setText("Нажми любую клавишу\nили боковую кнопку мыши.")
        self._capture_key(self.captured.emit)  # колбэк придёт из потока хука → сигнал вернёт его сюда

    def _got_key(self, vk: int) -> None:
        self._vk = vk
        self._show_key()

    def _engine(self) -> str:
        if not self._both:
            return self._cfg.engine
        return self.engine.value() if update.has_whisper() else "gigaam"   # выбран, но ещё не скачан

    def _save(self) -> None:
        new = dataclasses.replace(
            self._cfg,
            hotkey_vk=self._vk,
            mic_device=self.mic.currentData(),
            engine=self._engine(),
            language=self.language.value(),
            vocabulary=self.vocabulary.value(),
            input_mode=self.mode.value(),
            overlay_position=self.position.value(),
            mascot=self.mascot.value(),
            overlay_enabled=self.overlay_on.isChecked(),
            strip_trailing_period=self.strip_dot.isChecked(),
            add_trailing_space=self.add_space.isChecked(),
            keep_in_clipboard=self.keep.isChecked(),
            autostart=self.autostart.isChecked(),
        )
        self._on_save(new)
        self.accept()
