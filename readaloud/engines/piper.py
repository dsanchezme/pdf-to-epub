"""Piper (https://github.com/OHF-Voice/piper1-gpl): fast, local neural voices (VITS).

License: piper-tts is GPL-3.0-or-later; each voice has its own license, listed
in the voice catalog (all of the recommended ones allow free use).
"""

from __future__ import annotations

import numpy as np

from . import EngineUnavailable


class PiperEngine:
    def __init__(self, model_path: str, speaker: int | None = None, noise_scale: float | None = None,
                 noise_w: float | None = None):
        try:
            from piper import PiperVoice, SynthesisConfig
        except ImportError as e:  # pragma: no cover - depends on the environment
            raise EngineUnavailable("Piper is not installed. Run: pip install 'reading-tools[piper]'") from e
        self._cfg_cls = SynthesisConfig
        self.voice = PiperVoice.load(model_path)
        self.sample_rate = self.voice.config.sample_rate
        self.base_length = getattr(self.voice.config, "length_scale", 1.0) or 1.0
        self.speaker = speaker
        self.noise_scale = noise_scale
        self.noise_w = noise_w
        self.name = f"piper:{model_path}"

    def synthesize(self, text: str, rate: float = 1.0) -> np.ndarray:
        cfg = self._cfg_cls(speaker_id=self.speaker, length_scale=self.base_length / max(rate, 0.1),
                            noise_scale=self.noise_scale, noise_w_scale=self.noise_w, normalize_audio=False)
        chunks = [c.audio_float_array for c in self.voice.synthesize(text, syn_config=cfg)]
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32)
