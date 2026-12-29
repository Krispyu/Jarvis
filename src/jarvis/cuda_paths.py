"""Подключает DLL библиотек CUDA (cuBLAS, cuDNN), установленных pip-пакетами nvidia-*.

faster-whisper (CTranslate2) ищет cublas64_12.dll и cudnn*.dll при первом
обращении к GPU. Pip кладёт их в site-packages/nvidia/<lib>/bin, а Windows
туда сама не смотрит — поэтому добавляем эти папки в путь поиска DLL.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_registered = False


def register_cuda_dlls() -> None:
    global _registered
    if _registered:
        return
    _registered = True
    # CTranslate2 не содержит готового кода под RTX 50xx (Blackwell), и драйвер
    # компилирует его на лету (~45 с при первом запуске). Результат кладётся в
    # кэш %APPDATA%\NVIDIA\ComputeCache, но стандартного лимита кэша не хватает,
    # и тогда каждый старт тратит ~10 с. Поднимаем лимит до 4 ГБ (только для нашего процесса).
    os.environ.setdefault("CUDA_CACHE_MAXSIZE", str(4 * 1024**3))
    for base in map(Path, sys.path):
        nvidia = base / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in nvidia.glob("*/bin"):
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
