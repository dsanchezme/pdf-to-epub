"""Speech engines. Each one turns a short piece of text into mono float32 audio.

Engines are imported lazily, so the planner and the analysis report work
without any voice installed.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np


class Engine(Protocol):
    sample_rate: int
    name: str

    def synthesize(self, text: str, rate: float = 1.0) -> np.ndarray:
        """Return mono float32 samples in [-1, 1]. ``rate`` > 1 speaks faster."""
        ...


class EngineUnavailable(RuntimeError):
    pass
