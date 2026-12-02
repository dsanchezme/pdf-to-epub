"""Read the passage with NeuTTS-Nano Spanish (Q4 GGUF on CPU), cloning the davefx reference clip."""
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from neutts import NeuTTS

here = Path(__file__).parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
paras = [p for p in (out.parent / "davefx" / "passage_spoken.txt").read_text(encoding="utf-8").splitlines() if p.strip()]
t = time.time()
tts = NeuTTS(backbone_repo="neuphonic/neutts-nano-spanish-q4-gguf", backbone_device="cpu",
             codec_repo="neuphonic/neucodec", codec_device="cpu")
ref_codes = tts.encode_reference(str(out.parent / "davefx" / "reference.wav"))
ref_text = (here / "reference.txt").read_text(encoding="utf-8").strip()
load = time.time() - t
sr = 24000
pieces, stats = [], []
for para in paras:
    t = time.time()
    audio = np.asarray(tts.infer(para, ref_codes, ref_text), dtype=np.float32).squeeze()
    stats.append({"chars": len(para), "seconds": len(audio) / sr, "compute": time.time() - t})
    pieces += [audio, np.zeros(int(0.5 * sr), dtype=np.float32)]
    print(stats[-1], flush=True)
sf.write(out / "neutts-nano-es.wav", np.concatenate(pieces), sr)
(out / "neutts-nano-es.json").write_text(json.dumps({"load": load, "paragraphs": stats}, indent=1))
