"""Read the passage with each of Supertonic-3's ten built-in voices (ONNX, CPU)."""
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from supertonic import TTS

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
paras = [p for p in (out.parent / "davefx" / "passage_spoken.txt").read_text(encoding="utf-8").splitlines() if p.strip()]
t = time.time()
tts = TTS(auto_download=True)
load = time.time() - t
for steps in (8,):
    for name in ["M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5"]:
        style = tts.get_voice_style(voice_name=name)
        pieces, stats = [], []
        for para in paras:
            t = time.time()
            wav, _ = tts.synthesize(para, voice_style=style, total_steps=steps, speed=1.0, lang="es")
            audio = np.asarray(wav, dtype=np.float32).squeeze()
            sr = tts.sample_rate
            stats.append({"chars": len(para), "seconds": len(audio) / sr, "compute": time.time() - t})
            pieces += [audio, np.zeros(int(0.5 * sr), dtype=np.float32)]
        tag = f"supertonic-{name}"
        sf.write(out / f"{tag}.wav", np.concatenate(pieces), sr)
        (out / f"{tag}.json").write_text(json.dumps({"load": load, "paragraphs": stats}, indent=1))
        print(tag, sum(s["compute"] for s in stats), sum(s["seconds"] for s in stats), flush=True)
