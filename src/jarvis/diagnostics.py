"""Проверка дистрибутива без захвата клавиатуры, записи звука и изменения настроек."""
import sys

from .paths import DATA_DIR, PROJECT_DIR


def check() -> None:
    import sounddevice
    from PySide6.QtWidgets import QApplication
    from .__main__ import SettingsDialog, Config
    from .asr import load_transcriber
    from .mascot import MASCOTS

    app = QApplication([])
    dlg = SettingsDialog(Config(), [], "Проверка", True, lambda: 0.0,
                         lambda cb: None, lambda: None, lambda cfg: None)
    for name in MASCOTS:
        dlg.mascot.card(name).click()
        if dlg.mascot.value() != name or dlg.mascot.card(name).grab().isNull():
            raise RuntimeError(f"Ошибка карточки {name}")
    dlg.close()
    _, device = load_transcriber(Config().engine, Config().model)
    app.quit()
    (DATA_DIR / "check.txt").write_text(
        f"OK {device}\n{PROJECT_DIR}\n{sys.executable}\nPortAudio {sounddevice.get_portaudio_version()}\n"
        + "\n".join(sys.path), encoding="utf-8")
