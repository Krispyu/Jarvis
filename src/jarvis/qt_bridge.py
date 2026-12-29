"""Мост между рабочими потоками и главным (Qt) потоком.

Окна Qt можно трогать только из главного потока, а распознавание и хук клавиш
живут в других. Сигналы Qt сами доставляют вызов в нужный поток.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QMimeData, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from .config import Config
from .overlay import Overlay
from .typer import choose_mode, send_ctrl_v, type_unicode

log = logging.getLogger(__name__)

# Через сколько вернуть буфер обмена. SendInput асинхронный, а игра может подвиснуть —
# поэтому с запасом. Каждая новая вставка откладывает возврат заново.
RESTORE_CLIPBOARD_MS = 1000


class QtBridge(QObject):
    sig_listening = Signal()
    sig_processing = Signal()
    sig_result = Signal(str)
    sig_error = Signal(str)
    sig_hide = Signal()
    sig_output = Signal(str)

    def __init__(self, overlay: Overlay, cfg: Config) -> None:
        super().__init__()
        self.cfg = cfg
        self.sig_listening.connect(overlay.show_listening)
        self.sig_processing.connect(overlay.show_processing)
        self.sig_result.connect(overlay.show_result)
        self.sig_error.connect(overlay.show_error)
        self.sig_hide.connect(overlay.hide)
        self.sig_output.connect(self._do_output)
        self._saved_clipboard: QMimeData | None = None  # оригинал, пока ждём возврата
        self._restore_timer = QTimer(self, singleShot=True, timeout=self._restore_clipboard)

    # UiSink + output для Controller (можно вызывать из любого потока)
    def show_listening(self) -> None: self.sig_listening.emit()
    def show_processing(self) -> None: self.sig_processing.emit()
    def show_result(self, text: str) -> None: self.sig_result.emit(text)
    def show_error(self, msg: str) -> None: self.sig_error.emit(msg)
    def hide(self) -> None: self.sig_hide.emit()
    def output(self, text: str) -> None: self.sig_output.emit(text)

    @Slot(str)
    def _do_output(self, text: str) -> None:
        try:
            if choose_mode(text, self.cfg.input_mode) == "paste":
                self._paste(text)
            else:
                if self.cfg.keep_in_clipboard:   # до печати: не напечаталось, так хоть вставить можно
                    self._keep(text.strip())
                type_unicode(text)
        except Exception:
            log.exception("не удалось напечатать текст")
            self.show_error("Не удалось напечатать текст")

    def _paste(self, text: str) -> None:
        if self.cfg.keep_in_clipboard:
            self._keep(text)
            send_ctrl_v()
            return
        cb = QGuiApplication.clipboard()
        if self._saved_clipboard is None:  # оригинал сохраняем только один раз на серию вставок
            saved = QMimeData()
            old = cb.mimeData()
            if old is not None:
                for fmt in old.formats():
                    saved.setData(fmt, old.data(fmt))
            self._saved_clipboard = saved
        cb.setText(text)
        send_ctrl_v()
        self._restore_timer.start(RESTORE_CLIPBOARD_MS)

    def _keep(self, text: str) -> None:
        self._restore_timer.stop()       # иначе отложенный возврат затёр бы фразу
        self._saved_clipboard = None
        QGuiApplication.clipboard().setText(text)

    def _restore_clipboard(self) -> None:
        saved, self._saved_clipboard = self._saved_clipboard, None
        if saved is not None:
            QGuiApplication.clipboard().setMimeData(saved)
