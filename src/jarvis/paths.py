"""Пути вычисляются заново при каждом запуске. Приложение может лежать на диске только для чтения."""
import os
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
PORTABLE = Path(sys.executable).resolve().parent == PROJECT_DIR / "runtime"
DATA_DIR = (Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "JarvisVoiceInput"
            if PORTABLE else PROJECT_DIR)
LAUNCHER = PROJECT_DIR.parent / "Jarvis.exe"
MODELS = PROJECT_DIR / "models"
GIGAAM = MODELS / "gigaam-v4"
