"""Transcription thread: takes speech segments from the queue and runs faster-whisper."""

import os
import queue
import re
import threading

from PySide6.QtCore import QThread, Signal


def _enable_cuda_dlls() -> None:
    """Make the CUDA libraries visible to CTranslate2.

    The pip packages nvidia-cublas-cu12 and nvidia-cudnn-cu12 put their DLLs
    in site-packages/nvidia/<pkg>/bin. Windows does not search there, so add
    those folders to the DLL search path.
    """
    import importlib.util
    import sys

    bases: list[str] = []
    try:
        spec = importlib.util.find_spec("nvidia")
        if spec is not None and spec.submodule_search_locations:
            bases.append(list(spec.submodule_search_locations)[0])
    except Exception:  # noqa: BLE001 - keep looking in other places
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bases.append(os.path.join(meipass, "nvidia"))
    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        bases.append(cuda_path)

    add_dll_dir = getattr(os, "add_dll_directory", None)
    for base in bases:
        for sub in (os.path.join("cublas", "bin"), os.path.join("cudnn", "bin"), "bin"):
            folder = os.path.join(base, sub)
            if not os.path.isdir(folder):
                continue
            try:
                if add_dll_dir is not None:
                    add_dll_dir(folder)
            except OSError:
                pass
            path = os.environ.get("PATH", "")
            if folder not in path.split(os.pathsep):
                os.environ["PATH"] = folder + os.pathsep + path

# Whisper sometimes writes sound labels like "[Music]" or "(applause)" instead of speech.
_NON_SPEECH_RE = re.compile(
    r"^[\s\(\[\*♪♫♩\-–—]*"
    r"(music|applause|laughter|silence|blank_?audio|inaudible|background noise|"
    r"noise|cheering|sighs?|coughs?|clears throat)"
    r"[\s\)\]\*♪♫♩\-–—]*$",
    re.IGNORECASE,
)


class TranscribeThread(QThread):
    """Load the Whisper model once, then transcribe queued speech segments."""

    ready = Signal(str)  # model loaded; text describes device and compute type
    status = Signal(str)  # progress text for the control window
    result = Signal(str, bool)  # subtitle text, True when the speech is not finished yet
    error = Signal(str)  # fatal error (model could not be loaded)

    # Partial text: start after 1.0 s of speech, then for each 1.2 s more.
    # On the GPU the model is fast, so the text can update much more often.
    PARTIAL_MIN_SAMPLES = 16000
    PARTIAL_NEW_SAMPLES = 19200
    GPU_PARTIAL_MIN_SAMPLES = 8192  # 0.5 s
    GPU_PARTIAL_NEW_SAMPLES = 5120  # 0.32 s

    def __init__(
        self,
        model_size: str,
        device: str,
        language: str,
        speech_queue: "queue.Queue",
        speech_buffer=None,
        parent=None,
    ):
        super().__init__(parent)
        self.model_size = model_size
        self.device = device or "auto"  # "auto", "cpu" or "cuda"
        self.language = language or ""  # "" or "auto" means auto-detect
        self.speech_queue = speech_queue
        self.speech_buffer = speech_buffer
        self._stop_event = threading.Event()
        self._detected_language: str | None = None
        self._partial_mark: tuple[int, int] | None = None

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self.speech_queue.put_nowait(None)
        except queue.Full:
            pass

    # -------------------------------------------------------------- model
    def _load_model(self):
        from faster_whisper import WhisperModel

        attempts: list[tuple[str, str]] = []
        if self.device in ("auto", "cuda"):
            use_cuda = self.device == "cuda"
            if self.device == "auto":
                try:
                    import ctranslate2

                    use_cuda = ctranslate2.get_cuda_device_count() > 0
                except Exception:  # noqa: BLE001
                    use_cuda = False
            if use_cuda:
                # Only float16 is tried on CUDA: int8_float16 can hang on
                # machines that lack the CUDA libraries.
                _enable_cuda_dlls()
                attempts.append(("cuda", "float16"))
        attempts.append(("cpu", "int8"))

        last_error: Exception | None = None
        for device, compute_type in attempts:
            if self._stop_event.is_set():
                return None, None
            try:
                model = WhisperModel(
                    self.model_size, device=device, compute_type=compute_type
                )
                # CUDA builds can load but fail at inference when cuBLAS/cuDNN
                # DLLs are missing. Run a tiny warm-up to catch that here.
                self._verify_model(model)
                return model, f"{device}, {compute_type}"
            except Exception as exc:  # noqa: BLE001 - try the next option
                last_error = exc
        raise RuntimeError(f"Could not load model '{self.model_size}': {last_error}")

    @staticmethod
    def _verify_model(model) -> None:
        import numpy as np

        segments, _info = model.transcribe(
            np.zeros(8000, dtype=np.float32),
            language="en",
            beam_size=1,
            without_timestamps=True,
        )
        for _ in segments:
            pass

    # ------------------------------------------------------------------ run
    def run(self) -> None:
        try:
            self.status.emit(
                f"Loading model '{self.model_size}' (first run downloads it) …"
            )
            model, info = self._load_model()
            if model is None:
                return
            if info.startswith("cuda"):
                self.PARTIAL_MIN_SAMPLES = self.GPU_PARTIAL_MIN_SAMPLES
                self.PARTIAL_NEW_SAMPLES = self.GPU_PARTIAL_NEW_SAMPLES
            self.ready.emit(f"Model loaded ({info})")

            while not self._stop_event.is_set():
                try:
                    audio = self.speech_queue.get(timeout=0.05)
                except queue.Empty:
                    self._emit_partial(model)
                    continue
                if audio is None:
                    break

                self.status.emit("Transcribing …")
                try:
                    text = self._transcribe(model, audio)
                except Exception as exc:  # noqa: BLE001 - keep listening after a bad segment
                    self.status.emit(f"Transcription error: {exc}")
                    continue

                if self._stop_event.is_set():
                    break
                if text:
                    self.result.emit(text, False)
                self.status.emit("Listening …")
        except Exception as exc:  # noqa: BLE001 - fatal: report to the UI
            self.error.emit(str(exc))

    # ------------------------------------------------------------- partial
    def _emit_partial(self, model) -> None:
        """Transcribe the speech that is still going on and show it early."""
        buf = self.speech_buffer
        if buf is None:
            return
        snap = buf.snapshot(
            self.PARTIAL_MIN_SAMPLES, self.PARTIAL_NEW_SAMPLES, self._partial_mark
        )
        if snap is None:
            return
        audio, mark = snap
        self._partial_mark = mark
        try:
            text = self._transcribe(model, audio)
        except Exception:  # noqa: BLE001 - partial text is optional
            return
        if self._stop_event.is_set() or not text:
            return
        # Skip text for a segment that already ended; the final text follows.
        if buf.is_active(mark[0]):
            self.result.emit(text, True)

    # ---------------------------------------------------------- transcribe
    def _transcribe(self, model, audio) -> str:
        auto = self.language in ("", "auto")
        language = self._detected_language if auto else self.language
        segments, info = model.transcribe(
            audio,
            language=language,
            beam_size=1,
            temperature=0.0,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        parts = [segment.text.strip() for segment in segments]
        if auto and self._detected_language is None:
            # Detect the language once, then keep it to save time.
            try:
                if (
                    info.language
                    and info.language_probability >= 0.6
                    and len(audio) >= 16000
                ):
                    self._detected_language = info.language
            except Exception:  # noqa: BLE001
                pass
        text = re.sub(r"\s+", " ", " ".join(part for part in parts if part)).strip()
        if not text or _NON_SPEECH_RE.match(text):
            return ""
        return text
