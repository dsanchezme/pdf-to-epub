"""Read the passage with Chatterbox multilingual (MIT), cloning the reference voice."""
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from chatterbox.mtl_tts import ChatterboxMultilingualTTS

here = Path(__file__).parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
torch.set_num_threads(4)
t = time.time()
model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
load = time.time() - t
pieces, stats = [], []
for para in (out.parent / "davefx" / "passage_spoken.txt").read_text(encoding="utf-8").splitlines():
    if not para.strip():
        continue
    t = time.time()
    wav = model.generate(para, language_id="es", audio_prompt_path=str(out.parent / "davefx" / "reference.wav"),
                         exaggeration=0.5, cfg_weight=0.5)
    audio = wav.squeeze().numpy()
    stats.append({"chars": len(para), "seconds": len(audio) / model.sr, "compute": time.time() - t})
    pieces += [audio, np.zeros(int(0.5 * model.sr), dtype=np.float32)]
    print(stats[-1], flush=True)
sf.write(out / "chatterbox.wav", np.concatenate(pieces), model.sr)
(out / "chatterbox.json").write_text(json.dumps({"load": load, "paragraphs": stats}, indent=1))
