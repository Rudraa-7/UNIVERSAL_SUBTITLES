"""Streaming English subtitles on the CPU with Moonshine."""

import queue
import textwrap
import threading

import numpy as np
from PySide6.QtCore import QThread, Signal

RATE = 16000
BLOCK = 1600  # 0.1 s
PAGE_CHARS = 120  # long sentences are shown one page at a time


def latest_page(text: str) -> str:
    """Return the newest part of a long line.

    Pages fill from the start of the sentence, so the text on screen only
    grows until a new page begins. This keeps the typing effect steady.
    """
    pages = textwrap.wrap(text, PAGE_CHARS)
    return pages[-1] if pages else ""


class MoonshineThread(QThread):
    """Capture system audio and feed it to a Moonshine stream.

    It has the same signals as TranscribeThread. Moonshine finds the speech
    itself, so AudioCaptureThread and Silero VAD are not needed.
    """

    ready = Signal(str)
    status = Signal(str)
    result = Signal(str, bool)  # subtitle text, True when not finished yet
    error = Signal(str)

    def __init__(self, device, parent=None):
        super().__init__(parent)
        self.device = device
        self._stop_event = threading.Event()
        self._audio: queue.Queue = queue.Queue()

    def stop(self) -> None:
        self._stop_event.set()

    def _capture(self) -> None:
        try:
            import soundcard as sc

            mic = sc.get_microphone(id=str(self.device.id), include_loopback=True)
            with mic.recorder(
                samplerate=RATE, channels=1, blocksize=RATE // 2
            ) as recorder:
                while not self._stop_event.is_set():
                    data = recorder.record(numframes=BLOCK)
                    self._audio.put(np.asarray(data, dtype=np.float32).reshape(-1))
        except Exception as exc:  # noqa: BLE001 - report to the worker thread
            self._audio.put(exc)

    def _on_event(self, event) -> None:
        kind = type(event).__name__
        if kind not in ("LineTextChanged", "LineCompleted"):
            return
        text = latest_page(event.line.text)
        if text and not self._stop_event.is_set():
            self.result.emit(text, kind == "LineTextChanged")

    def run(self) -> None:
        transcriber = None
        try:
            from moonshine_voice import (
                ModelArch,
                Transcriber,
                get_model_for_language,
            )

            self.status.emit("Loading Moonshine (first run downloads it) …")
            path, arch = get_model_for_language("en", ModelArch.SMALL_STREAMING)
            if self._stop_event.is_set():
                return
            transcriber = Transcriber(path, arch)
            stream = transcriber.create_stream(update_interval=0.3)
            stream.add_listener(self._on_event)
            stream.start()

            threading.Thread(target=self._capture, daemon=True).start()
            self.ready.emit("Moonshine, cpu")

            while not self._stop_event.is_set():
                try:
                    blocks = [self._audio.get(timeout=0.1)]
                except queue.Empty:
                    continue
                while not self._audio.empty():  # catch up in one pass
                    blocks.append(self._audio.get())
                for block in blocks:
                    if isinstance(block, Exception):
                        raise RuntimeError(f"Audio capture failed: {block}")
                stream.add_audio(np.concatenate(blocks).tolist(), RATE)
        except Exception as exc:  # noqa: BLE001 - report to the UI
            self.error.emit(str(exc))
        finally:
            self._stop_event.set()
            if transcriber is not None:
                transcriber.close()
