"""Control window: settings, start/stop, status and wiring of the pipeline."""

import queue

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .audio_capture import AudioCaptureThread, SpeechBuffer
from .moonshine_engine import MoonshineThread
from .overlay import SubtitleOverlay
from .transcriber import TranscribeThread

MODELS = ["tiny", "base", "small", "medium", "large-v3"]

LANGUAGES = [
    ("Auto detect", ""),
    ("English", "en"),
    ("Hindi", "hi"),
    ("Spanish", "es"),
    ("French", "fr"),
    ("German", "de"),
    ("Portuguese", "pt"),
    ("Italian", "it"),
    ("Russian", "ru"),
    ("Arabic", "ar"),
    ("Turkish", "tr"),
    ("Chinese", "zh"),
    ("Japanese", "ja"),
    ("Korean", "ko"),
    ("Bengali", "bn"),
    ("Tamil", "ta"),
    ("Telugu", "te"),
    ("Urdu", "ur"),
]

DEVICE_TYPES = [
    ("Auto (GPU if available)", "auto"),
    ("CPU", "cpu"),
    ("GPU (CUDA)", "cuda"),
]


class ControlWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Screen Subtitles")

        self._overlay = SubtitleOverlay()
        self._capture: AudioCaptureThread | None = None
        self._transcriber: TranscribeThread | None = None
        self._speech_queue: "queue.Queue | None" = None
        self._speech_buffer: SpeechBuffer | None = None
        self._running = False
        self._model_info = ""
        self._lingering: list[TranscribeThread] = []

        self._build_ui()
        self._refresh_devices()
        self._set_status("Stopped")

    # ------------------------------------------------------------------ ui
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        title = QLabel("Screen Subtitles")
        title.setObjectName("title")
        intro = QLabel(
            "Captures the sound your computer plays and shows live subtitles "
            "on top of other windows."
        )
        intro.setObjectName("intro")
        intro.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(10)

        self.device_combo = QComboBox()
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setFixedWidth(80)
        device_row = QHBoxLayout()
        device_row.addWidget(self.device_combo, 1)
        device_row.addWidget(self.refresh_btn)
        form.addRow("Audio source", device_row)

        self.model_combo = QComboBox()
        self.model_combo.addItems(MODELS)
        self.model_combo.setCurrentText("base")
        form.addRow("Model", self.model_combo)

        self.language_combo = QComboBox()
        for label, code in LANGUAGES:
            self.language_combo.addItem(label, code)
        form.addRow("Language", self.language_combo)

        self.device_type_combo = QComboBox()
        for label, code in DEVICE_TYPES:
            self.device_type_combo.addItem(label, code)
        form.addRow("Device", self.device_type_combo)

        self.font_spin = QSpinBox()
        self.font_spin.setRange(12, 96)
        self.font_spin.setValue(30)
        self.font_spin.setSuffix(" px")
        form.addRow("Subtitle size", self.font_spin)

        root.addLayout(form)

        self.toggle_btn = QPushButton("Start subtitles")
        self.toggle_btn.setObjectName("toggle")
        self.toggle_btn.setMinimumHeight(38)
        root.addWidget(self.toggle_btn)

        self.status_label = QLabel()
        self.status_label.setObjectName("status")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.setStyleSheet(
            """
            QMainWindow { background: #17191f; }
            QLabel { color: #d8dbe2; }
            #title { color: #ffffff; font-size: 20px; font-weight: 600; }
            #intro { color: #9aa0ad; }
            #status { color: #9aa0ad; }
            #status[error="true"] { color: #ff7b72; }
            QComboBox, QSpinBox {
                background: #23262e; color: #ffffff;
                border: 1px solid #343843; border-radius: 6px;
                padding: 5px 8px;
            }
            QComboBox:disabled { color: #7c828d; }
            QPushButton {
                background: #2a2e38; color: #ffffff;
                border: 1px solid #3a3f4c; border-radius: 6px;
                padding: 6px 12px;
            }
            QPushButton:hover { background: #333845; }
            QPushButton:disabled { color: #7c828d; }
            #toggle { background: #2f6feb; border-color: #2f6feb; font-weight: 600; }
            #toggle:hover { background: #3b7cf5; }
            """
        )

        self.toggle_btn.clicked.connect(self._toggle)
        self.refresh_btn.clicked.connect(self._refresh_devices)

    # ------------------------------------------------------------- devices
    def _refresh_devices(self) -> None:
        self.device_combo.clear()
        devices = []
        default_id = None
        try:
            import soundcard as sc

            devices = [
                mic
                for mic in sc.all_microphones(include_loopback=True)
                if getattr(mic, "isloopback", False)
            ]
            try:
                default_id = sc.default_speaker().id
            except Exception:  # noqa: BLE001
                default_id = None
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"Could not list audio outputs: {exc}", error=True)

        for dev in devices:
            self.device_combo.addItem(dev.name, dev)
            if default_id is not None and str(dev.id) == str(default_id):
                self.device_combo.setCurrentIndex(self.device_combo.count() - 1)

        if not devices:
            self.device_combo.addItem("No output device found", None)

    # --------------------------------------------------------------- state
    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_label.setText(text)
        self.status_label.setProperty("error", "true" if error else "false")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _set_running_ui(self, running: bool) -> None:
        self.toggle_btn.setText("Stop subtitles" if running else "Start subtitles")
        for widget in (
            self.device_combo,
            self.refresh_btn,
            self.model_combo,
            self.language_combo,
            self.device_type_combo,
        ):
            widget.setEnabled(not running)

    def _toggle(self) -> None:
        if self._running:
            self._stop()
        else:
            self._start()

    # ------------------------------------------------------------ pipeline
    def _start(self) -> None:
        device = self.device_combo.currentData()
        if device is None:
            QMessageBox.warning(
                self, "Screen Subtitles", "Select an audio output device first."
            )
            return

        if self._use_moonshine():
            self._transcriber = MoonshineThread(device)
            self._connect_transcriber()
            self._capture = None  # Moonshine records the audio itself
            self._begin_running()
            self._transcriber.start()
            return

        self._speech_queue = queue.Queue(maxsize=8)
        self._speech_buffer = SpeechBuffer()

        self._transcriber = TranscribeThread(
            model_size=self.model_combo.currentText(),
            device=self.device_type_combo.currentData(),
            language=self.language_combo.currentData(),
            speech_queue=self._speech_queue,
            speech_buffer=self._speech_buffer,
        )
        self._connect_transcriber()

        self._capture = AudioCaptureThread(
            device, self._speech_queue, speech_buffer=self._speech_buffer
        )
        self._capture.speech_started.connect(self._on_speech_started)
        self._capture.error.connect(self._on_error)

        self._begin_running()
        self._transcriber.start()
        self._capture.start()

    def _use_moonshine(self) -> bool:
        """Moonshine is used for English when the app will run on the CPU."""
        if self.language_combo.currentData() != "en":
            return False
        device_type = self.device_type_combo.currentData()
        if device_type != "auto":
            return device_type == "cpu"
        try:
            import ctranslate2

            return ctranslate2.get_cuda_device_count() == 0
        except Exception:  # noqa: BLE001
            return True

    def _connect_transcriber(self) -> None:
        self._transcriber.ready.connect(self._on_ready)
        self._transcriber.status.connect(self._on_status)
        self._transcriber.result.connect(self._on_result)
        self._transcriber.error.connect(self._on_error)

    def _begin_running(self) -> None:
        self._running = True
        self._model_info = ""
        self._set_running_ui(True)
        self._set_status("Starting …")

    def _stop(self, error: str | None = None) -> None:
        capture, transcriber, speech_queue = (
            self._capture,
            self._transcriber,
            self._speech_queue,
        )
        self._capture = None
        self._transcriber = None
        self._speech_queue = None
        self._speech_buffer = None

        if capture is not None:
            capture.speech_started.disconnect(self._on_speech_started)
            capture.error.disconnect(self._on_error)
            capture.stop()
            capture.wait(3000)

        if transcriber is not None:
            for signal, slot in (
                (transcriber.ready, self._on_ready),
                (transcriber.status, self._on_status),
                (transcriber.result, self._on_result),
                (transcriber.error, self._on_error),
            ):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
            transcriber.stop()
            if not transcriber.wait(4000):
                # Still busy with a late segment: let it finish in the background.
                self._lingering.append(transcriber)
                transcriber.finished.connect(lambda t=transcriber: self._forget(t))

        if speech_queue is not None:
            while True:
                try:
                    speech_queue.get_nowait()
                except queue.Empty:
                    break

        self._overlay.hide_now()
        self._running = False
        self._set_running_ui(False)
        self._set_status(error or "Stopped", error=bool(error))

    # -------------------------------------------------------------- signals
    def _on_ready(self, info: str) -> None:
        self._model_info = info
        self._set_status(f"Listening … ({info})")

    def _on_status(self, text: str) -> None:
        if not self._running:
            return
        if text.startswith("Transcription error"):
            self._set_status(text, error=True)
            return
        if text.startswith("Listening") and self._model_info:
            text = f"{text} ({self._model_info})"
        self._set_status(text)

    def _on_speech_started(self) -> None:
        if self._running:
            self._set_status("Speech detected …")

    def _on_result(self, text: str, partial: bool = False) -> None:
        if not self._running:
            return
        if partial:
            hold_ms = 2500
        else:
            hold_ms = int(min(10000, max(2500, 1300 + 45 * len(text))))
        screen = self.screen() or QGuiApplication.primaryScreen()
        self._overlay.show_text(text, self.font_spin.value(), hold_ms, screen)

    def _on_error(self, message: str) -> None:
        self._stop(error=message)

    def _forget(self, thread: TranscribeThread) -> None:
        if thread in self._lingering:
            self._lingering.remove(thread)

    # ---------------------------------------------------------------- close
    def closeEvent(self, event) -> None:
        self._stop()
        for thread in list(self._lingering):
            thread.wait(8000)
        self._lingering.clear()
        self._overlay.close()
        super().closeEvent(event)
