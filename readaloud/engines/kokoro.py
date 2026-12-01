"""Kokoro (https://github.com/thewh1teagle/kokoro-onnx): 82M-parameter neural voices.

License: the model is Apache-2.0 and kokoro-onnx is MIT. It is slower than
Piper but often more expressive in English; Spanish has three voices.
"""

from __future__ import annotations

import numpy as np

from . import EngineUnavailable

LANG_CODES = {"es": "es", "en": "en-us", "fr": "fr-fr", "it": "it", "pt": "pt-br"}


class KokoroEngine:
    sample_rate = 24000

    def __init__(self, model_path: str, voices_path: str, voice: str, language: str):
        try:
            from kokoro_onnx import Kokoro
        except ImportError as e:  # pragma: no cover
            raise EngineUnavailable("Kokoro is not installed. Run: pip install 'reading-tools[kokoro]'") from e
        self.k = Kokoro(model_path, voices_path)
        self.voice = voice
        self.lang = LANG_CODES.get(language, language)
        self.name = f"kokoro:{voice}"

    def synthesize(self, text: str, rate: float = 1.0) -> np.ndarray:
        samples, sr = self.k.create(text, voice=self.voice, speed=float(rate), lang=self.lang)
        self.sample_rate = sr
        return np.asarray(samples, dtype=np.float32)
