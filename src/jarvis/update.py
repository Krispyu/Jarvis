"""Обновление по кнопке: версия и архив с кодом лежат в репозитории на GitHub.

В version.txt три слова через пробел: версия, SHA-256 файла update.zip и номер основы.
Основа (BASE) это Python, библиотеки и модель: они весят сотни мегабайт и меняются редко.
Поменялась основа: увеличь BASE, и вместо архива программа предложит скачать новый установщик.
"""
from __future__ import annotations

import hashlib
import importlib
import io
import logging
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import zipfile
from collections.abc import Callable

from .paths import MODELS, PROJECT_DIR

log = logging.getLogger(__name__)

VERSION = "2.2"
BASE = 1
# Через github.com, а не raw.githubusercontent.com: после смены ника GitHub сам перенаправит.
SOURCE = "https://github.com/Krispyu/Jarvis/raw/main/"
SETUP_PAGE = "https://github.com/Krispyu/Jarvis/releases/latest"
# Whisper друзьям в установщик не кладём, он скачивается из настроек. Архив собирает installer/whisper.py.
WHISPER_URL = "https://github.com/Krispyu/Jarvis/releases/download/whisper-1/whisper.zip"
WHISPER_SHA = "6a48d9f6da6dd56c6b2a180b74b59dd72b468d93110909d03d25c5d9f9e0f14e"
WHISPER_MB = 510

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


def has_whisper() -> bool:
    return (MODELS / "small").is_dir()


def fetch_whisper(progress: Callable[[int], None]) -> None:
    """Скачивает Whisper и раскладывает по папкам программы. progress получает проценты."""
    with _busy:
        if has_whisper():
            return
        fresh = PROJECT_DIR / "whisper.new"
        shutil.rmtree(fresh, ignore_errors=True)
        fresh.mkdir()
        try:
            archive, sha, got = fresh / "whisper.zip", hashlib.sha256(), 0
            with urllib.request.urlopen(WHISPER_URL, timeout=30) as r, open(archive, "wb") as f:
                total = int(r.headers["Content-Length"])
                while block := r.read(1 << 20):
                    f.write(block)
                    sha.update(block)
                    got += len(block)
                    progress(got * 100 // total)
            if sha.hexdigest() != WHISPER_SHA:
                raise ValueError("архив Whisper скачался с ошибкой")
            with zipfile.ZipFile(archive) as z:
                z.extractall(fresh)
            packages = PROJECT_DIR / "runtime/Lib/site-packages"
            for item in (fresh / "packages").iterdir():
                if not (packages / item.name).exists():
                    os.rename(item, packages / item.name)
            os.rename(fresh / "small", MODELS / "small")   # последней: по этой папке видно, что всё на месте
            importlib.invalidate_caches()
            log.info("Whisper установлен")
        finally:
            shutil.rmtree(fresh, ignore_errors=True)


def restart() -> None:
    """Новая копия сама дождётся, пока закроется эта."""
    subprocess.Popen([sys.executable, str(PROJECT_DIR / "Jarvis.pyw"), "--after", str(os.getpid())],
                     cwd=PROJECT_DIR)
