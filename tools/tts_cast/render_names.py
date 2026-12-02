"""Say each foreign name as written and as respelled, with davefx and with Supertonic M4, to check by ear.

The local LLM (results/names.json) says which language each name comes from; respell.py turns
French and English spelling into Spanish spelling.
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

here = Path(__file__).parent
sys.path.insert(0, str(here.parents[1]))
sys.path.insert(0, str(here))
from respell import respell  # noqa: E402
from readaloud import audio  # noqa: E402
from readaloud.voices import load_engine  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
names = json.loads((here / "results" / "names.json").read_text(encoding="utf-8"))["names"]
pairs = [(n["name"], respell(n["name"], n["origin"]), n["origin"]) for n in names]
pairs = [p for p in pairs if p[1] != p[0]]
(out / "names-lexicon.json").write_text(json.dumps({a: b for a, b, _ in pairs}, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
(out / "names-list.txt").write_text("\n".join(f"{a} ({o}) -> {b}" for a, b, o in pairs) + "\n", encoding="utf-8")


class Supertonic:
    def __init__(self):
        from supertonic import TTS
        self.tts = TTS(auto_download=True)
        self.style = self.tts.get_voice_style(voice_name="M4")
        self.sample_rate = self.tts.sample_rate

    def synthesize(self, text):
        wav, _ = self.tts.synthesize(text, voice_style=self.style, total_steps=8, speed=1.0, lang="es")
        return np.asarray(wav, dtype=np.float32).squeeze()


SR = 24000
for tag, voice in (("davefx", load_engine("es-male", "es")), ("supertonic-M4", Supertonic())):
    synth = voice.synthesize
    pieces = []
    for written, said, _ in pairs:
        for text in (written, said):
            wav = audio.resample(synth(text + "."), voice.sample_rate, SR)
            pieces += [audio.fade(audio.trim(wav, SR), SR), audio.silence(450, SR)]
        pieces.append(audio.silence(900, SR))
    level = audio.Leveller()
    sf.write(out / f"names-{tag}.wav", level(np.concatenate(pieces)), SR)
print((out / "names-list.txt").read_text(encoding="utf-8"))
