"""Чистка распознанного текста перед печатью."""
from __future__ import annotations

import re

# В начале фразы может быть только буква или цифра. Всё остальное срезаем:
# пробелы (и невидимые тоже), точки, многоточие, тире, кавычки, скобки, ♪, * и т.п.
_LEADING_JUNK = re.compile(r"^[\W_]+")
_MULTI_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]")

# Фразы, которые Whisper «придумывает» на тишине (выучил их по субтитрам с YouTube).
_HALLUCINATION_PATTERNS = re.compile(
    r"dimatorzok|субтитры (сделал|создавал|делал|подготовил|подогнал)|редактор субтитров|корректор"
)
_HALLUCINATION_EXACT = {
    "короче го в deadlock потом созвон в discord",  # эхо подсказки asr.RU_PROMPT_BASE
    "продолжение следует",
    "спасибо за просмотр",
    "подписывайтесь на канал",
}


def clean_text(raw: str, strip_trailing_period: bool, add_trailing_space: bool) -> str:
    text = _MULTI_SPACE.sub(" ", raw).strip()
    text = _LEADING_JUNK.sub("", text)
    if strip_trailing_period and text.endswith(".") and not text.endswith("..."):
        text = text[:-1].rstrip()
    if not text:
        return ""
    return text + " " if add_trailing_space else text


def is_hallucination(text: str) -> bool:
    norm = _MULTI_SPACE.sub(" ", _PUNCT.sub(" ", text.lower())).strip()
    if _HALLUCINATION_PATTERNS.search(norm):
        return True
    return norm in _HALLUCINATION_EXACT


# Как звучат частые английские слова: их писать в словаре вручную не нужно.
SOUNDS = {"deadlock": "дедлок", "dota": "дота", "dota 2": "дота", "discord": "дискорд", "steam": "стим",
          "youtube": "ютуб", "twitch": "твич"}
_ENDINGS = "(?:а|у|е|ы|и|ом|ой|ов|ам|ами|ах)"


def parse_vocabulary(vocabulary: str) -> list[tuple[str, str]]:
    """«Steam, дедлок = Deadlock» → [("", "Steam"), ("дедлок", "Deadlock")]."""
    out = []
    for entry in vocabulary.split(","):
        heard, _, written = entry.rpartition("=")
        if written.strip():
            out.append((heard.strip(), written.strip()))
    return out


def _sound_pattern(heard: str) -> str:
    """Русское слово ловим и в падежах: «в дискорде», «в доту»."""
    words = r"\s+".join(map(re.escape, heard.split()))
    if re.search(r"[аяуеыи]$", heard, re.I):
        return words[:-1] + _ENDINGS
    return words + _ENDINGS + "?" if re.search(r"[а-я]$", heard, re.I) else words


def apply_vocabulary(text: str, vocabulary: str) -> str:
    for heard, written in parse_vocabulary(vocabulary):
        heard = heard or SOUNDS.get(written.lower(), "")
        options = [re.escape(written)] + ([_sound_pattern(heard)] if heard else [])
        # «дота 2» не должна превратиться в «Dota 2 2»
        tail = written.split()[-1]
        extra = rf"(?:\s+{tail}\b)?" if tail.isdigit() and tail != written else ""
        text = re.sub(rf"\b(?:{'|'.join(options)})(?!\w){extra}", lambda _m, w=written: w, text, flags=re.I)
    return text
