"""Настройки Jarvis: для переносимой сборки у каждого пользователя свой config.json."""
from __future__ import annotations

import dataclasses
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from .paths import DATA_DIR

log = logging.getLogger(__name__)
CONFIG_PATH = DATA_DIR / "config.json"

VK_RSHIFT = 0xA1  # правый Shift


@dataclass
class Config:
    hotkey_vk: int = VK_RSHIFT
    input_mode: str = "type"          # "type" — печатать как клавиатура, "paste" — через Ctrl+V
    mic_device: str | None = None     # None — микрофон Windows по умолчанию
    overlay_enabled: bool = True
    overlay_position: str = "bottom"  # "bottom" | "top"
    strip_trailing_period: bool = True
    add_trailing_space: bool = True
    keep_in_clipboard: bool = False   # оставлять сказанное в буфере обмена
    autostart: bool = False
    engine: str = "gigaam"            # "gigaam" — GigaAM v4, "whisper" — прежняя модель из поля model
    model: str = "large-v3-turbo"
    language: str = "auto"            # "auto" (русский/английский по фразе) | "ru" | "en"
    vocabulary: str = "Deadlock, Dota 2, Discord, Steam, YouTube, Twitch"  # «Слово» или «как слышится = как писать»
    mascot: str = "robot"             # ключ из mascot.MASCOTS
    result_seconds: float = 3.0


def load_config(path: Path = CONFIG_PATH) -> Config:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("config is not an object")
    except FileNotFoundError:
        return Config()
    except (ValueError, OSError) as e:
        log.warning("config.json повреждён (%s), беру настройки по умолчанию", e)
        return Config()
    known = {f.name for f in dataclasses.fields(Config)}
    return Config(**{k: v for k, v in data.items() if k in known})


def save_config(cfg: Config, path: Path = CONFIG_PATH) -> None:
    fresh = path.with_suffix(".new")   # подменяем целиком: если комп выключится посреди записи, старые настройки целы
    fresh.write_text(json.dumps(dataclasses.asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(fresh, path)
