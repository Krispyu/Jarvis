"""Распознавание речи: GigaAM v4 (основная) или Whisper (запасная)."""
from __future__ import annotations

import logging
import os

from .paths import GIGAAM, MODELS, PORTABLE
from .textproc import parse_vocabulary

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
GPU_BEAM = 5   # на видеокарте точнее и всё ещё быстро, процессору оставляем 1

GPU = dict(device="cuda", compute_type="int8_float16")
CPU_FALLBACK = dict(model="small", device="cpu", compute_type="int8")


# Пример смешанной речи: подсказывает Whisper, что английские слова внутри русской
# фразы надо писать латиницей («Deadlock», а не «Дедлок»), и задаёт разговорный стиль.
RU_PROMPT_BASE = "Короче, го в Deadlock, потом созвон в Discord."
SUPPORTED = ("ru", "en")


def build_prompt(language: str, vocabulary: str) -> str | None:
    """Подсказка для Whisper: пример стиля (для русского) + слова из словаря пользователя."""
    words = [written for _heard, written in parse_vocabulary(vocabulary)]
    vocab = ", ".join(words) + "." if words else ""
    if language == "ru":
        return f"{RU_PROMPT_BASE} {vocab}".strip()
    return vocab or None


# Английский — только когда Whisper в нём реально уверен. По замеру (tools/lang_bench.py)
# настоящий английский даёт en ≥ 0.97, а русский сленг, ошибочно принятый за английский
# («окей», «изи»), — en 0.26…0.61. Ошибка «русское → английский» хуже обратной:
# Whisper тогда ПЕРЕВОДИТ фразу, а в русском режиме английские слова и так пишутся латиницей.
EN_MIN_PROB = 0.7
EN_OVER_RU = 5.0


def choose_language(probs: list[tuple[str, float]]) -> str:
    """Из всех языков, которые «услышал» Whisper, выбираем только русский или английский."""
    p = dict(probs)
    en, ru = p.get("en", 0.0), p.get("ru", 0.0)
    return "en" if en >= EN_MIN_PROB and en >= EN_OVER_RU * ru else "ru"


class SinglePassMixin:
    """faster-whisper 1.2: используем один проход энкодера для языка и текста.

    transcribe вызывает detect_language и generate_segments синхронно.
    Буфер принадлежит одному вызову, для следующих 30-секундных окон
    штатный генератор сам вызывает encode.
    """
    _first_window = None

    def detect_language(self, audio=None, *, features=None, **kw):
        if features is None:
            return super().detect_language(audio=audio, **kw)
        from faster_whisper.audio import pad_or_trim
        # То же окно, что в generate_segments (последний кадр служебный).
        if features.shape[-1] <= 1:
            return "ru", 0.0, []
        self._first_window = self.encode(pad_or_trim(features[:, :-1]))
        probs = [(tag[2:-2], prob) for tag, prob in
                 self.model.detect_language(self._first_window)[0]]
        lang = choose_language(probs)
        p = dict(probs)
        log.info("язык: ru=%.2f en=%.2f → %s", p.get("ru", 0.0), p.get("en", 0.0), lang)
        return lang, p.get(lang, 0.0), probs

    def generate_segments(self, features, tokenizer, options, log_progress, encoder_output=None):
        if self._first_window is not None:
            encoder_output = self._first_window
        return super().generate_segments(features, tokenizer, options, log_progress, encoder_output)

    def transcribe(self, *args, **kw):
        try:
            return super().transcribe(*args, **kw)
        finally:
            self._first_window = None


class GigaTranscriber:
    """GigaAM v4 на процессоре: сама ставит пунктуацию и понимает русский вперемешку с английским."""

    def __init__(self) -> None:
        import onnx_asr
        # Windows-сборки могут не понимать кириллицу в абсолютном пути, поэтому путь относительный.
        self._model = onnx_asr.load_model("gigaam-v4-e2e-rnnt", os.path.relpath(GIGAAM), quantization="int8",
                                          providers=["CPUExecutionProvider"])

    def transcribe(self, audio: np.ndarray, language: str = "auto", vocabulary: str = "") -> str:
        return self._model.recognize(audio, sample_rate=SAMPLE_RATE).strip()

    def warmup(self) -> None:
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32))


class Transcriber:
    def __init__(self, model, beam: int = 1) -> None:
        self._model = model
        self._beam = beam

    def transcribe(self, audio: np.ndarray, language: str = "ru", vocabulary: str = "",
                   vad: bool = True) -> str:
        if language not in SUPPORTED and isinstance(self._model, SinglePassMixin):
            language = None
        elif language not in SUPPORTED:  # "auto": определяем язык этой фразы
            _lang, _prob, probs = self._model.detect_language(audio, vad_filter=vad)
            language = choose_language(probs)
            p = dict(probs)  # в лог — только вероятности, текст фразы никогда не пишем
            log.info("язык: ru=%.2f en=%.2f → %s", p.get("ru", 0.0), p.get("en", 0.0), language)
        segments, _info = self._model.transcribe(
            audio,
            language=language,
            beam_size=self._beam,
            temperature=(0.0, 0.2),  # максимум одна повторная попытка вместо пяти
            best_of=2,
            vad_parameters={"threshold": 0.42, "min_silence_duration_ms": 650,
                            "speech_pad_ms": 320},
            vad_filter=vad,  # отрезает не-речь: шум и тишина не превращаются в «Спасибо.»
            condition_on_previous_text=False,
            without_timestamps=True,
            initial_prompt=build_prompt(language or "auto", vocabulary),
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def warmup(self) -> None:
        # Первый прогон на GPU самый медленный — делаем его заранее, на тишине.
        # VAD тут выключен: иначе он выкинет тишину целиком и модель не запустится.
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32), language="auto", vad=False)
        # А это прогрев самого VAD: его модель грузится при первом вызове (~0.8 с).
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32), vad=True)


def _create(model_cls, name: str, **kw):
    """Сначала берём модель из локального кэша (без интернета), и только если её нет — качаем."""
    if PORTABLE:
        if name not in ("small", "large-v3-turbo"):
            raise ValueError(f"В сборке нет модели {name}")
        model = MODELS / name
        for file in ("model.bin", "config.json", "tokenizer.json"):
            if not (model / file).is_file():
                raise FileNotFoundError(f"Распакуй архив целиком. Отсутствует models/{name}/{file}")
        # Windows-сборки CTranslate2 могут не понимать кириллицу в абсолютном пути.
        return model_cls(os.path.relpath(model), local_files_only=True, **kw)
    try:
        return model_cls(name, local_files_only=True, **kw)
    except Exception as e:  # noqa: BLE001 — если это ошибка видеокарты, она повторится ниже
        log.info("модель %s из кэша не загрузилась (%s), пробую скачать", name, e)
    return model_cls(name, **kw)


def load_transcriber(engine: str, model_name: str, model_cls=None) -> tuple[GigaTranscriber | Transcriber, str]:
    """Пробует GigaAM, потом Whisper на видеокарте, потом маленькую Whisper на процессоре."""
    if GIGAAM.is_dir() and (engine == "gigaam" or not (MODELS / CPU_FALLBACK["model"]).is_dir()):
        try:
            t = GigaTranscriber()
            t.warmup()
            return t, "gigaam"
        except Exception:
            log.exception("GigaAM не запустилась, перехожу на Whisper")
    if model_cls is None:
        from .cuda_paths import register_cuda_dlls

        register_cuda_dlls()
        from faster_whisper import WhisperModel

        class DictationModel(SinglePassMixin, WhisperModel):
            pass

        model_cls = DictationModel

    try:
        if not PORTABLE or _gpu_available(model_name):
            t = Transcriber(_create(model_cls, model_name, **GPU), beam=GPU_BEAM)
            t.warmup()
            return t, "cuda"
    except Exception:
        log.exception("Не удалось запустить модель на GPU, перехожу на CPU")
    t = Transcriber(_create(model_cls, CPU_FALLBACK["model"], device="cpu", compute_type="int8"))
    t.warmup()
    return t, "cpu"


def _gpu_available(model_name: str) -> bool:
    if model_name != "large-v3-turbo" or not (MODELS / model_name / "model.bin").is_file():
        return False
    import ctranslate2
    return ctranslate2.get_cuda_device_count() > 0
