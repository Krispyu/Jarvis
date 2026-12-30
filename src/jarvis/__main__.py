"""Точка входа: python -m jarvis"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
from ctypes import wintypes
from logging.handlers import RotatingFileHandler

# pythonw запускает программу без консоли: stdout/stderr = None, и любые print/прогресс-бары
# (например, при скачивании модели) падали бы. Направляем их в «никуда».
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from PySide6.QtCore import QObject, Signal, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from .app import Controller  # noqa: E402
from .audio import Recorder, list_input_devices, refresh_devices  # noqa: E402
from .autostart import ICON_PATH, PNG_PATH, set_autostart  # noqa: E402
from .identity import install_identity, refresh_shell_icons, set_process_app_id  # noqa: E402
from .config import CONFIG_PATH, Config, load_config, save_config  # noqa: E402
from .hotkey import HotkeyHook, vk_name  # noqa: E402
from .overlay import Overlay  # noqa: E402
from .qt_bridge import QtBridge  # noqa: E402
from .settings_ui import SettingsDialog  # noqa: E402
from .tray import Tray, make_icon  # noqa: E402
from .update import restart  # noqa: E402

LOG_PATH = CONFIG_PATH.with_name("jarvis.log")
MUTEX_NAME = "Local\\JarvisVoiceInput"
ERROR_ALREADY_EXISTS = 183

log = logging.getLogger("jarvis")


def setup_logging() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])


class Loader(QObject):
    loaded = Signal(object, str)
    failed = Signal(str)

    def run(self, engine: str, model_name: str) -> None:
        def work() -> None:
            try:
                from .asr import load_transcriber
                t, device = load_transcriber(engine, model_name)
                self.loaded.emit(t, device)
            except Exception as e:  # noqa: BLE001
                log.exception("модель не загрузилась")
                self.failed.emit(str(e))
        threading.Thread(target=work, name="model-loader", daemon=True).start()


class JarvisApp(QObject):
    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.cfg = load_config()
        if not CONFIG_PATH.exists():
            save_config(self.cfg)
        self.recorder: Recorder | None = None
        self.controller: Controller | None = None
        self.hook: HotkeyHook | None = None
        self.paused = False
        self.settings: SettingsDialog | None = None

        self.overlay = Overlay(lambda: self.recorder.level if self.recorder else 0.0, self.cfg)
        self.bridge = QtBridge(self.overlay, self.cfg)
        self.tray = Tray(self.open_settings, self.set_paused, self.quit)
        self.tray.show()
        self.bridge.sig_result.connect(self.tray.add_history)   # «Последние фразы» в меню трея
        self.loaded = False
        self.load_error = False

        # Микрофон, контроллер и хук включаем сразу, не дожидаясь модели (она грузится ~5 с):
        # зажал Shift сразу после запуска — фраза записана и распознается, как только модель готова.
        # Создаём их всегда — даже если микрофон не открылся, чтобы потом можно было
        # выбрать другой в настройках без перезапуска.
        self.recorder = Recorder(self.cfg.mic_device)
        self._retry_delay = 2
        self._next_retry = 0.0
        self._mic_timer = QTimer(self, interval=2000, timeout=self._check_mic)
        self._mic_timer.start()
        self._try_open(self.recorder)
        self.controller = Controller(self.recorder, None, self.bridge.output, self.bridge, self.cfg)
        self.controller.start()
        self.hook = HotkeyHook(self.cfg.hotkey_vk, self.controller.on_press, self.controller.on_release)
        self.hook.start()
        log.info("слушаю с запуска, микрофон: %s, хук: %s (модель ещё грузится)",
                 self.recorder.is_open, self.hook.ok)
        self._update_status()

        if self.cfg.autostart:   # ярлык в «Автозагрузке» мог остаться со старой иконкой
            threading.Thread(target=self._refresh_autostart, name="autostart-refresh", daemon=True).start()

        self.loader = Loader()
        self.loader.loaded.connect(self.on_loaded)
        self.loader.failed.connect(self.on_failed)
        self.loader.run(self.cfg.engine, self.cfg.model)

    # ------------------------------------------------------------------ запуск
    def on_loaded(self, transcriber, device: str) -> None:
        self.controller.set_transcriber(transcriber)
        self.loaded = True
        self.load_error = False
        self.hook.set_enabled(not self.paused)
        mic_ok = self.recorder.is_open
        log.info("готов, устройство: %s, микрофон: %s, хук: %s", device, mic_ok, self.hook.ok)
        if not self.hook.ok:
            self._notify("Jarvis не смог перехватить клавиши. Попробуй запустить его от администратора.")
        elif not mic_ok:
            self._notify("Жду микрофон. Подключусь автоматически.")
        else:
            slow = " Whisper работает на процессоре, поэтому медленнее." if device == "cpu" else ""
            self.tray.showMessage("Jarvis готов", f"Зажми «{vk_name(self.cfg.hotkey_vk)}» и говори.{slow}", self.tray.icon(), 3000)
        self._update_status()

    @staticmethod
    def _refresh_autostart() -> None:
        try:
            set_autostart(True)
            refresh_shell_icons()
        except Exception:  # noqa: BLE001
            log.exception("не удалось обновить ярлык автозапуска")

    def _try_open(self, recorder: Recorder) -> bool:
        try:
            recorder.open()
            return True
        except Exception as exc:
            log.warning("Микрофон недоступен (%s), повторю попытку", exc)
            return False

    def _check_mic(self) -> None:
        if self.recorder.is_open and not self.recorder.stalled(timeout=1.5):
            self._retry_delay = 2
            return
        if time.monotonic() < self._next_retry:
            return
        self._reconnect(self.cfg.mic_device)

    def _reconnect(self, device: str | None) -> None:
        old = self.recorder
        self.recorder = self.controller.recorder = Recorder(device)
        try:
            old.close()
            refresh_devices()
            self.recorder.open()
        except Exception as exc:
            self._next_retry = time.monotonic() + self._retry_delay
            log.warning("Микрофон: %s. Повтор через %d с", exc, self._retry_delay)
            self._retry_delay = min(15, self._retry_delay * 2)
        else:
            self._next_retry = 0.0
            log.info("Микрофон подключён повторно")
        self._update_status()

    def _notify(self, text: str) -> None:
        self.tray.showMessage("Jarvis", text, self.tray.icon())

    def _status(self) -> tuple[str, bool]:
        """Короткий статус для меню и окна настроек: (текст, всё ли хорошо)."""
        if self.load_error:
            return "Ошибка загрузки модели", False
        if self.hook and not self.hook.ok:
            return "Клавиша недоступна", False
        if not self.loaded:
            return "Загружаю модель…", False
        if self.paused:
            return "На паузе", False
        if not (self.recorder and self.recorder.is_open):
            return "Жду микрофон…", False
        return "Готов", True

    def _update_status(self) -> None:
        text, ok = self._status()
        if self.settings is not None and self.settings.isVisible():
            self.settings.set_status(text, ok)
        self.tray.set_status(f"Jarvis: {text.lower()}" + (f", клавиша {vk_name(self.cfg.hotkey_vk)}" if ok else ""))

    def on_failed(self, err: str) -> None:
        self.load_error = True
        self.hook.set_enabled(False)  # распознавать нечем — не перехватываем клавишу зря
        self._update_status()
        self.tray.showMessage("Jarvis", f"Модель не загрузилась: {err[:200]}", self.tray.icon())

    # ------------------------------------------------------------------ меню
    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if self.hook:
            self.hook.set_enabled(not paused and not self.load_error)
        self._update_status()

    def open_settings(self) -> None:
        if self.settings is not None and self.settings.isVisible():
            self.settings.raise_()
            self.settings.activateWindow()
            return
        status_text, status_ok = self._status()
        self.settings = SettingsDialog(
            self.cfg, list_input_devices(), status_text, status_ok,
            lambda: self.recorder.level if self.recorder else 0.0,
            self._capture_key, self._cancel_capture, self.apply_settings, self.restart)
        self.settings.show()
        self.settings.activateWindow()

    def _capture_key(self, cb) -> None:
        if self.hook:
            self.hook.capture_next(cb)
        else:  # модель ещё грузится — оставляем текущую клавишу
            cb(self.cfg.hotkey_vk)

    def _cancel_capture(self) -> None:
        if self.hook:
            self.hook.cancel_capture()

    def apply_settings(self, new: Config) -> None:
        old, self.cfg = self.cfg, new
        try:
            save_config(new)
            log.info("настройки сохранены")
        except OSError:
            log.exception("настройки не записались")
            self._notify(f"Не получилось записать настройки в {CONFIG_PATH}. После перезапуска они сбросятся.")
        self.bridge.cfg = new
        self.overlay.apply_config(new)
        if self.controller:
            self.controller.cfg = new
        if new.engine != old.engine:   # прежняя модель работает, пока новая не загрузится
            self.loaded = False
            self.loader.run(new.engine, new.model)
        if self.hook and new.hotkey_vk != old.hotkey_vk:
            self.hook.set_vk(new.hotkey_vk)
        mic_broken = self.recorder is not None and not self.recorder.is_open
        if self.controller and (new.mic_device != old.mic_device or mic_broken):
            self._retry_delay = 2
            self._reconnect(new.mic_device)
        if new.autostart != old.autostart:
            try:
                set_autostart(new.autostart)
            except Exception:
                log.exception("автозапуск не настроился")
                self.tray.showMessage("Jarvis", "Не удалось настроить автозапуск.", self.tray.icon())
        self._update_status()

    def restart(self) -> None:
        restart()
        self.quit()

    def quit(self) -> None:
        if self.settings is not None and self.settings.isVisible():
            self.settings.close()   # сохраняет то, что в открытом окне
        self._mic_timer.stop()
        if self.hook:
            self.hook.stop()
        if self.controller:
            self.controller.stop()
        if self.recorder:
            self.recorder.close()
        self.tray.hide()
        self.app.quit()


def wait_for_old(kernel32) -> None:
    """После обновления нас запускает старая копия: ждём, пока она закроется."""
    if "--after" not in sys.argv:
        return
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x00100000, False, int(sys.argv[sys.argv.index("--after") + 1]))  # SYNCHRONIZE
    if handle:
        kernel32.WaitForSingleObject(handle, 15000)
        kernel32.CloseHandle(handle)


def main() -> int:
    setup_logging()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    wait_for_old(kernel32)
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    set_process_app_id()  # до первого окна: иначе панель задач считает нас «Python»
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Jarvis")
    if already:
        QMessageBox.information(None, "Jarvis", "Jarvis уже запущен — ищи иконку в трее возле часов.")
        return 0
    install_identity(ICON_PATH, PNG_PATH)
    app.setWindowIcon(make_icon())
    jarvis = JarvisApp(app)  # noqa: F841 — держим ссылку, пока работает приложение
    log.info("Jarvis запущен")
    code = app.exec()
    kernel32.CloseHandle(mutex)
    return code


if __name__ == "__main__":
    sys.exit(main())
