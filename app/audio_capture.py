"""Capture thread: system audio loopback -> Silero VAD -> speech segment queue."""

import math
import queue
import threading
from collections import deque

import numpy as np
from PySide6.QtCore import QThread, Signal


class SpeechBuffer:
    """Thread-safe copy of the speech segment that is being recorded now.

    The capture thread writes frames. The transcription thread reads
    snapshots from it, so it can show text before the speaker stops.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frames: list[np.ndarray] = []
        self._active = False
        self._version = 0
        self._generation = 0

    def begin(self, frames: list[np.ndarray]) -> None:
        with self._lock:
            self._frames = list(frames)
            self._active = True
            self._version += 1
            self._generation += 1

    def add(self, frame: np.ndarray) -> None:
        with self._lock:
            if self._active:
                self._frames.append(frame)
                self._version += 1

    def end(self) -> None:
        with self._lock:
            self._active = False
            self._frames = []

    def is_active(self, generation: int) -> bool:
        with self._lock:
            return self._active and self._generation == generation

    def snapshot(
        self,
        min_samples: int,
        min_new_samples: int,
        last: tuple[int, int] | None,
    ) -> tuple[np.ndarray, tuple[int, int]] | None:
        """Return (audio, (generation, version)), or None if no new text is needed."""
        with self._lock:
            if not self._active:
                return None
            frame = AudioCaptureThread.FRAME
            if len(self._frames) * frame < min_samples:
                return None
            if last is not None and last[0] == self._generation:
                grown = (self._version - last[1]) * frame
                if grown < min_new_samples:
                    return None
            audio = np.concatenate(self._frames).astype(np.float32)
            return audio, (self._generation, self._version)


class AudioCaptureThread(QThread):
    """Record the selected output device and push speech segments to a queue.

    Audio goes through Silero VAD in small windows. When speech starts, the
    thread keeps collecting frames until a short silence (or the max segment
    length) and then puts the segment (16 kHz mono float32) into the queue.
    """

    speech_started = Signal()
    error = Signal(str)

    FRAME = 1024  # samples per capture block (64 ms at 16 kHz)
    WINDOW = 512  # Silero VAD window
    SAMPLE_RATE = 16000

    def __init__(
        self,
        device,
        speech_queue: "queue.Queue[np.ndarray | None]",
        threshold: float = 0.5,
        min_silence_ms: int = 320,
        pre_roll_ms: int = 320,
        max_segment_s: float = 7.0,
        min_speech_ms: int = 250,
        speech_buffer: SpeechBuffer | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.device = device
        self.speech_queue = speech_queue
        self.speech_buffer = speech_buffer
        self.threshold = threshold
        self.neg_threshold = max(threshold - 0.15, 0.01)

        frame_ms = 1000.0 * self.FRAME / self.SAMPLE_RATE
        self._min_silence_frames = max(1, math.ceil(min_silence_ms / frame_ms))
        self._pre_roll_frames = max(1, math.ceil(pre_roll_ms / frame_ms))
        self._max_segment_frames = max(1, int(max_segment_s * 1000 / frame_ms))
        self._min_speech_samples = int(min_speech_ms * self.SAMPLE_RATE / 1000)

        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    # ------------------------------------------------------------------ run
    def run(self) -> None:
        try:
            import soundcard as sc

            from .vad import StreamingVad

            mic = sc.get_microphone(id=str(self.device.id), include_loopback=True)
            vad = StreamingVad(threshold=self.threshold)

            pre_roll: deque[np.ndarray] = deque(maxlen=self._pre_roll_frames)
            speech_frames: list[np.ndarray] = []
            triggered = False
            silence_frames = 0
            buf = self.speech_buffer

            with mic.recorder(
                samplerate=self.SAMPLE_RATE, channels=1, blocksize=self.FRAME
            ) as recorder:
                while not self._stop_event.is_set():
                    data = recorder.record(numframes=self.FRAME)
                    frame = np.asarray(data, dtype=np.float32).reshape(-1)
                    if frame.shape[0] < self.FRAME:
                        frame = np.pad(frame, (0, self.FRAME - frame.shape[0]))
                    elif frame.shape[0] > self.FRAME:
                        frame = frame[: self.FRAME]
                    frame = np.ascontiguousarray(frame)

                    prob = 0.0
                    for start in range(0, self.FRAME - self.WINDOW + 1, self.WINDOW):
                        prob = max(prob, vad.prob(frame[start : start + self.WINDOW]))

                    if not triggered:
                        if prob >= self.threshold:
                            triggered = True
                            silence_frames = 0
                            speech_frames = list(pre_roll)
                            speech_frames.append(frame)
                            pre_roll.clear()
                            if buf is not None:
                                buf.begin(speech_frames)
                            self.speech_started.emit()
                        else:
                            pre_roll.append(frame)
                        continue

                    speech_frames.append(frame)
                    if buf is not None:
                        buf.add(frame)
                    if prob < self.neg_threshold:
                        silence_frames += 1
                    else:
                        silence_frames = 0

                    too_long = len(speech_frames) >= self._max_segment_frames
                    if silence_frames >= self._min_silence_frames or too_long:
                        if buf is not None:
                            buf.end()
                        if too_long:
                            kept = speech_frames
                        else:
                            # Drop most of the trailing silence, keep ~128 ms as padding.
                            trim = max(0, silence_frames - 2)
                            kept = speech_frames[: max(1, len(speech_frames) - trim)]
                        audio = np.concatenate(kept).astype(np.float32)
                        if audio.shape[0] >= self._min_speech_samples:
                            self._enqueue(audio)
                        triggered = False
                        silence_frames = 0
                        speech_frames = []
                        pre_roll.clear()
                        vad.reset()

                # End of stream with an unfinished segment: keep what we have.
                if buf is not None:
                    buf.end()
                if triggered and speech_frames:
                    audio = np.concatenate(speech_frames).astype(np.float32)
                    if audio.shape[0] >= self._min_speech_samples:
                        self._enqueue(audio)
        except Exception as exc:  # noqa: BLE001 - report any capture failure to the UI
            self.error.emit(f"Audio capture failed: {exc}")

    def _enqueue(self, audio: np.ndarray) -> None:
        """Put a segment into the queue. If it is full, drop the oldest one."""
        try:
            self.speech_queue.put_nowait(audio)
            return
        except queue.Full:
            pass
        try:
            self.speech_queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self.speech_queue.put_nowait(audio)
        except queue.Full:
            pass
