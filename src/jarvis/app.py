"""«Мозг» Jarvis: связывает клавишу, запись, распознавание и печать."""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Protocol

import numpy as np

from .audio import boost, is_too_quiet_or_short, onset_profile
from .config import Config
from .textproc import apply_vocabulary, clean_text, is_hallucination

log = logging.getLogger(__name__)


class UiSink(Protocol):
    def show_listening(self) -> None: ...
    def show_processing(self) -> None: ...
    def show_result(self, text: str) -> None: ...
    def show_error(self, msg: str) -> None: ...
    def hide(self) -> None: ...


class Controller:
    def __init__(self, recorder, transcriber, output: Callable[[str], None], ui: UiSink, cfg: Config) -> None:
        self.recorder = recorder
        self.transcriber = transcriber
        self.output = output
        self.ui = ui
        self.cfg = cfg
        self._queue: queue.Queue[np.ndarray | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        # Модель грузится несколько секунд после запуска, а слушать надо сразу:
        # фразы, сказанные за это время, ждут в очереди, пока не появится transcriber.
        self._ready = threading.Event()
        if transcriber is not None:
            self._ready.set()

    def set_transcriber(self, transcriber) -> None:
        self.transcriber = transcriber
        self._ready.set()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._worker, name="asr-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._queue.put(None)

    def on_press(self) -> None:
        self.recorder.begin()
        self.ui.show_listening()

    def on_release(self) -> None:
        audio = self.recorder.end()
        if self.recorder.stalled():
            self.ui.show_error("Жду микрофон… Подключусь автоматически")
            return
        if not self._ready.is_set() and not is_too_quiet_or_short(audio):
            self.ui.show_processing()  # модель ещё грузится: фраза сохранена, распознаем чуть позже
        self._queue.put(audio)

    def wait_idle(self, timeout: float) -> bool:
        q = self._queue
        with q.all_tasks_done:
            return q.all_tasks_done.wait_for(lambda: q.unfinished_tasks == 0, timeout)

    def _worker(self) -> None:
        while True:
            audio = self._queue.get()
            try:
                if audio is None:
                    return
                self._ready.wait()
                self._process(audio)
            except Exception:
                log.exception("Ошибка обработки фразы")
                self.ui.show_error("Не удалось обработать фразу")
            finally:
                self._queue.task_done()

    def _process(self, audio: np.ndarray) -> None:
        if is_too_quiet_or_short(audio):
            if len(audio):
                log.info("фраза слишком тихая/короткая, %.1f с, начало (дБ/0.25с): %s",
                         len(audio) / 16000, onset_profile(audio))
            self.ui.hide()
            return
        self.ui.show_processing()
        profile = onset_profile(audio)          # громкость «как с микрофона», до усиления
        audio, gain_db = boost(audio)           # говорил далеко от микрофона — подтягиваем громкость
        t0 = time.perf_counter()
        try:
            raw = self.transcriber.transcribe(
                audio, language=self.cfg.language, vocabulary=self.cfg.vocabulary)
        except Exception:
            log.exception("ошибка распознавания")
            self.ui.show_error("Ошибка распознавания")
            return
        ms = (time.perf_counter() - t0) * 1000
        if is_hallucination(raw):
            log.info("фраза отброшена как галлюцинация (%.0f мс), усиление +%.0f дБ, начало (дБ/0.25с): %s",
                     ms, gain_db, profile)
            self.ui.hide()
            return
        text = clean_text(apply_vocabulary(raw, self.cfg.vocabulary), self.cfg.strip_trailing_period,
                          self.cfg.add_trailing_space)
        if not text:
            self.ui.hide()
            return
        log.info("распознано за %.0f мс, аудио %.1f с, %d символов, усиление +%.0f дБ, начало (дБ/0.25с): %s",
                 ms, len(audio) / 16000, len(text), gain_db, profile)
        self.output(text)
        self.ui.show_result(text.strip())
