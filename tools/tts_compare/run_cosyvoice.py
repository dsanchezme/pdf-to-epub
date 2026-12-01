"""Read the passage with Fun-CosyVoice3-0.5B (Apache-2.0), cloning the reference voice."""
import json
import sys
import time
from pathlib import Path

sys.path += [sys.argv[2], sys.argv[2] + "/third_party/Matcha-TTS"]
import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402
from cosyvoice.cli.cosyvoice import AutoModel  # noqa: E402

here = Path(__file__).parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
torch.set_num_threads(4)
ref_wav = str(out.parent / "davefx" / "reference.wav")
ref_text = "You are a helpful assistant.<|endofprompt|>" + (here / "reference.txt").read_text(encoding="utf-8").strip()
t = time.time()
model = AutoModel(model_dir=sys.argv[3])
load = time.time() - t
pieces, stats = [], []
for para in (out.parent / "davefx" / "passage_spoken.txt").read_text(encoding="utf-8").splitlines():
    if not para.strip():
        continue
    t = time.time()
    parts = [j["tts_speech"].squeeze().numpy() for j in model.inference_zero_shot(para, ref_text, ref_wav, stream=False)]
    audio = np.concatenate(parts)
    stats.append({"chars": len(para), "seconds": len(audio) / model.sample_rate, "compute": time.time() - t})
    pieces += [audio, np.zeros(int(0.5 * model.sample_rate), dtype=np.float32)]
    print(stats[-1], flush=True)
sf.write(out / "cosyvoice3.wav", np.concatenate(pieces), model.sample_rate)
(out / "cosyvoice3.json").write_text(json.dumps({"load": load, "paragraphs": stats}, indent=1))
