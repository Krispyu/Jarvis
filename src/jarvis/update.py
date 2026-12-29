"""Обновление по кнопке: версия и архив с кодом лежат в репозитории на GitHub.

В version.txt три слова через пробел: версия, SHA-256 файла update.zip и номер основы.
Основа (BASE) это Python, библиотеки и модель: они весят сотни мегабайт и меняются редко.
Поменялась основа: увеличь BASE, и вместо архива программа предложит скачать новый установщик.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile

from .paths import PROJECT_DIR

log = logging.getLogger(__name__)

VERSION = "2.1"
BASE = 1
# Через github.com, а не raw.githubusercontent.com: после смены ника GitHub сам перенаправит.
SOURCE = "https://github.com/Krispyu/Jarvis/raw/main/"
SETUP_PAGE = "https://github.com/Krispyu/Jarvis/releases/latest"

ready: str | None = None        # уже скачанная версия, которая ждёт перезапуска
_busy = threading.Lock()


class NeedsSetup(Exception):
    """Новой версии нужен новый установщик."""


def _get(name: str) -> bytes:
    with urllib.request.urlopen(SOURCE + name, timeout=20) as r:
        return r.read()


def _number(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def fetch() -> str | None:
    """Ставит свежую версию на место старой. Возвращает её номер или None, если новее ничего нет."""
    global ready
    with _busy:
        version, sha, base = _get("version.txt").decode("ascii").split()
        if _number(version) <= _number(ready or VERSION):
            return ready
        if int(base) != BASE:
            raise NeedsSetup(version)
        data = _get("update.zip")
        if hashlib.sha256(data).hexdigest() != sha.lower():
            raise ValueError("архив обновления скачался с ошибкой")
        code, fresh, old = (PROJECT_DIR / name for name in ("jarvis", "jarvis.new", "jarvis.old"))
        for leftover in (fresh, old):
            if leftover.exists():
                shutil.rmtree(leftover)
        zipfile.ZipFile(io.BytesIO(data)).extractall(fresh)
        if not (fresh / "__main__.py").is_file():
            raise ValueError("в архиве обновления нет программы")
        os.rename(code, old)
        try:
            os.rename(fresh, code)
        except OSError:
            os.rename(old, code)
            raise
        ready = version
        log.info("обновление %s на месте, ждёт перезапуска", version)
        return version


def restart() -> None:
    """Новая копия сама дождётся, пока закроется эта."""
    subprocess.Popen([sys.executable, str(PROJECT_DIR / "Jarvis.pyw"), "--after", str(os.getpid())],
                     cwd=PROJECT_DIR)
