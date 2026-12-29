"""«Паспорт» Jarvis в Windows: своё имя и иконка на панели задач и в уведомлениях.

Jarvis запускается через pythonw.exe, и без этого Windows считает его просто «Python»:
на панели задач и в уведомлениях торчит логотип Python. Явный AppUserModelID говорит Windows
«это отдельное приложение Jarvis», а запись в реестре даёт ему имя и иконку (летучую мышь).
"""
from __future__ import annotations

import ctypes
import logging
import struct
import winreg
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter

from .theme import paint_bat
from .paths import PORTABLE

log = logging.getLogger(__name__)

APP_ID = "Jarvis.VoiceInput"
APP_NAME = "Jarvis"
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
AUMID_KEY = r"Software\Classes\AppUserModelId"


def render_icon_images(active: bool = True) -> list[QImage]:
    """Летучая мышь, нарисованная отдельно под каждый размер (а не уменьшенная с большой)."""
    out = []
    for size in ICON_SIZES:
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_bat(p, size * 0.5, size * 0.5, size * 0.98, active=active, outline=size >= 24)
        p.end()
        out.append(img)
    return out


def _png(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba)


def save_ico(path: Path, images: list[QImage]) -> None:
    """.ico со всеми размерами сразу (Qt умеет записать только один)."""
    blobs = [_png(img) for img in images]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = b""
    for img, blob in zip(images, blobs):
        w = img.width() if img.width() < 256 else 0       # 0 в формате ICO означает 256
        h = img.height() if img.height() < 256 else 0
        entries += struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    path.write_bytes(header + entries + b"".join(blobs))


def register_app_id(app_id: str, name: str, icon: Path, base: str = AUMID_KEY) -> None:
    """Имя и иконка для уведомлений Windows (HKCU, права администратора не нужны)."""
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + "\\" + app_id) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, name)
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(icon))


def set_process_app_id(app_id: str = APP_ID) -> None:
    """Вызывать до создания окон: тогда панель задач группирует их как «Jarvis»."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except Exception:  # noqa: BLE001 — косметика
        log.exception("не удалось задать AppUserModelID")


def refresh_shell_icons() -> None:
    """Просим проводник перечитать иконки (иначе ярлык ещё долго показывает старую из кэша)."""
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:  # noqa: BLE001
        pass


def install_identity(ico: Path, png: Path) -> None:
    """Иконки на диск + имя в реестре. Дёшево, поэтому делаем при каждом запуске."""
    try:
        if not PORTABLE:
            images = render_icon_images()
            save_ico(ico, images)
            images[-1].save(str(png), "PNG")
        register_app_id(APP_ID, APP_NAME, png)
    except Exception:  # noqa: BLE001 — без этого Jarvis всё равно работает
        log.exception("не удалось обновить иконку/имя приложения")
