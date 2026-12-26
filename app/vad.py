"""Streaming speech detection with the Silero VAD model.

The model file ships with faster-whisper. Each call to ``prob`` takes one
32 ms frame (512 samples at 16 kHz) and returns a speech probability.
"""

import os

import numpy as np

SAMPLE_RATE = 16000
WINDOW = 512
CONTEXT = 64


def silero_model_path() -> str:
    """Return the path to the Silero VAD ONNX file bundled with faster-whisper."""
    import faster_whisper

    return os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")


class StreamingVad:
    """Stateful Silero VAD wrapper for a live audio stream."""

    def __init__(self, model_path: str | None = None, threshold: float = 0.5):
        import onnxruntime as ort

        path = model_path or silero_model_path()
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Silero VAD model not found: {path}")

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.log_severity_level = 4

        self.session = ort.InferenceSession(
            path, sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self.threshold = threshold
        self._last_prob = 0.0
        self.reset()

    def reset(self) -> None:
        """Clear the model state. Call this between unrelated audio segments."""
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)
        self._last_prob = 0.0

    def prob(self, frame: np.ndarray) -> float:
        """Return the speech probability for one frame of exactly 512 samples."""
        samples = np.asarray(frame, dtype=np.float32).reshape(-1)
        if samples.shape[0] != WINDOW:
            raise ValueError(f"VAD frame must have {WINDOW} samples, got {samples.shape[0]}")

        x = np.concatenate([self._context, samples.reshape(1, WINDOW)], axis=1)
        out, self._h, self._c = self.session.run(
            None, {"input": x, "h": self._h, "c": self._c}
        )
        self._context = samples[-CONTEXT:].reshape(1, CONTEXT).copy()
        self._last_prob = float(out.reshape(-1)[0])
        return self._last_prob

    @property
    def last_prob(self) -> float:
        return self._last_prob
