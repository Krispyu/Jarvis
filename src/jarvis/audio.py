"""Запись с микрофона: поток открыт всегда, но звук копится только пока зажата клавиша."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BLOCK = 480  # 30 мс
MIN_SECONDS = 0.3
# Тишина у шумодава Windows — около -90 дБ, голос издалека — около -50…-65 дБ.
# Смотрим на самый громкий кусочек записи, а не на среднюю громкость:
# иначе паузы «размывают» тихую фразу, и её выкидывало как тишину.
MIN_SPEECH_RMS = 0.0003        # -70 дБ
WINDOW = SAMPLE_RATE // 10     # 100 мс
TARGET_RMS = 0.1               # до какой громкости подтягиваем тихую речь (-20 дБ)
MAX_GAIN = 40.0                # не больше чем в 40 раз (+32 дБ) — чтобы не раздувать шум


def loudest_rms(audio: np.ndarray) -> float:
    """Громкость самого громкого кусочка в 100 мс (с перекрытием в половину)."""
    if len(audio) == 0:
        return 0.0
    step = WINDOW // 2
    best = 0.0
    for i in range(0, max(1, len(audio) - WINDOW + 1), step):
        seg = audio[i:i + WINDOW]
        best = max(best, float(np.sqrt(np.mean(np.square(seg, dtype=np.float64)))))
    return best


def is_too_quiet_or_short(audio: np.ndarray) -> bool:
    if len(audio) < MIN_SECONDS * SAMPLE_RATE:
        return True
    return loudest_rms(audio) < MIN_SPEECH_RMS


def boost(audio: np.ndarray) -> tuple[np.ndarray, float]:
    """Автоусиление: тихую (далёкую) речь подтягиваем до нормальной громкости.

    Громкую не трогаем. Возвращает (звук, усиление в дБ).
    """
    peak = loudest_rms(audio)
    if peak <= 0:
        return audio, 0.0
    gain = min(MAX_GAIN, TARGET_RMS / peak)
    if gain <= 1.0:
        return audio, 0.0
    return np.clip(audio * gain, -1.0, 1.0).astype(np.float32), 20 * float(np.log10(gain))


def onset_profile(audio: np.ndarray, step_s: float = 0.25, span_s: float = 2.5) -> str:
    """Громкость начала записи в дБ по кусочкам: «-99 -99 -24 -18 …».

    Для диагностики «съеденного начала фразы»: видно, с какого момента после нажатия
    микрофон реально отдаёт звук. Только громкость — ни текста, ни самого звука.
    """
    step = int(step_s * SAMPLE_RATE)
    out = []
    for i in range(0, min(len(audio), int(span_s * SAMPLE_RATE)), step):
        rms = float(np.sqrt(np.mean(np.square(audio[i:i + step], dtype=np.float64))))
        out.append(str(max(-99, round(20 * np.log10(rms))) if rms > 0 else -99))
    return " ".join(out)


def _default_hostapi_inputs() -> list[dict]:
    import sounddevice as sd

    host = sd.default.hostapi
    return [d for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == host]


def list_input_devices() -> list[str]:
    try:
        return [d["name"] for d in _default_hostapi_inputs()]
    except Exception:
        log.warning("Список микрофонов пока недоступен")
        return []


def refresh_devices() -> None:
    # PortAudio кэширует устройства. Вызывать только после закрытия всех потоков.
    import sounddevice as sd
    if sd._initialized:
        sd._terminate()
    sd._initialize()


def _resolve_device(name: str | None) -> int | None:
    if not name:
        return None
    for d in _default_hostapi_inputs():
        if d["name"] == name:
            return d["index"]
    raise RuntimeError(f"Жду микрофон {name!r}")


class Recorder:
    def __init__(self, device: str | None, preroll_s: float = 0.2, max_s: float = 60.0) -> None:
        self._device = device
        self._preroll_n = int(preroll_s * SAMPLE_RATE)
        self._max_n = int(max_s * SAMPLE_RATE)
        self._lock = threading.Lock()
        # кольцевой буфер «до нажатия» — с запасом, лишнее обрежем в begin()
        self._ring: deque[np.ndarray] = deque(maxlen=self._preroll_n // BLOCK + 2)
        self._chunks: list[np.ndarray] | None = None
        self._recorded_n = 0
        self._held_n = 0
        self._last_block = 0.0
        self._stream = None
        self.level = 0.0

    def open(self) -> None:
        import sounddevice as sd

        stream = sd.InputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK,
            device=_resolve_device(self._device), latency="low",
            callback=lambda data, frames, t, status: self._on_audio(data[:, 0]),
        )
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self._stream = stream

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def close(self) -> None:
        if self._stream is not None:
            stream, self._stream = self._stream, None
            try:
                stream.stop()
            finally:
                stream.close()
        self.level = 0.0
        self._last_block = 0.0
        with self._lock:
            self._ring.clear()
            self._chunks = None

    def begin(self) -> None:
        with self._lock:
            pre = np.concatenate(self._ring) if self._ring else np.zeros(0, np.float32)
            pre = pre[len(pre) - self._preroll_n:] if self._preroll_n else pre[:0]
            self._chunks = [pre]
            self._recorded_n = len(pre)
            self._held_n = 0

    def end(self) -> np.ndarray:
        with self._lock:
            chunks, self._chunks = self._chunks, None
            self._ring.clear()
        # короткий тап (меньше MIN_SECONDS удержания, преролл не считается) — ничего не отдаём
        if not chunks or self._held_n < MIN_SECONDS * SAMPLE_RATE:
            return np.zeros(0, np.float32)
        return np.concatenate(chunks)[: self._max_n]

    def stalled(self, timeout: float = 0.5) -> bool:
        """True, если от микрофона давно не приходило звука (отключён или не открылся)."""
        return time.monotonic() - self._last_block > timeout

    def _on_audio(self, block: np.ndarray) -> None:
        self._last_block = time.monotonic()
        block = np.array(block, dtype=np.float32, copy=True)
        self.level = min(1.0, float(np.sqrt(np.mean(np.square(block)))) * 10)
        with self._lock:
            if self._chunks is None:
                self._ring.append(block)
            elif self._recorded_n < self._max_n:
                self._chunks.append(block)
                self._recorded_n += len(block)
                self._held_n += len(block)
