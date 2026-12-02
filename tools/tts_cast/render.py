"""Read the passage with one voice per character, cast from the LLM's analysis.

The narrator keeps davefx (Piper). Each character gets a voice matched to their gender and age: candidate
voices are measured (median pitch) and older characters get the deeper ones. Each line's emotion and
intensity, from the analysis, set its speed, loudness and the pause before it.

usage: render.py OUT_DIR CAST_JSON {supertonic|piper}
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from readaloud import audio  # noqa: E402
from readaloud.document import PARAGRAPH, Block, Book, Chapter  # noqa: E402
from readaloud.lang import get_language  # noqa: E402
from readaloud.prosody import Planner  # noqa: E402
from readaloud.voices import load_engine  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
cast = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
family = sys.argv[3]
SR = 24000

# emotion -> (speed, gain in dB, extra pause before in ms); intensity scales the change
DELIVERY = {
    # loudness changes stay small: emotion shows in pace and pauses, not in a volume the listener must chase
    "neutral": (1.0, 0, 0), "calm": (0.95, 0, 100), "angry": (1.08, 1.5, 0), "furious": (1.12, 2, 0),
    "worried": (1.03, 0, 100), "afraid": (1.06, 0, 150), "sad": (0.9, 0, 300), "ashamed": (0.9, 0, 350),
    "pleading": (0.95, 0, 150), "tender": (0.92, 0, 150), "joyful": (1.06, 1, 0), "surprised": (1.05, 1, 0),
    "impatient": (1.1, 1, 0), "solemn": (0.88, 0, 400), "whispering": (0.9, -4, 250),
}


def delivery(emotion: str, intensity: int) -> tuple[float, float, int]:
    speed, gain, pause = DELIVERY.get(emotion, DELIVERY["neutral"])
    k = {1: 0.5, 2: 1.0, 3: 1.4}.get(intensity, 1.0)
    return 1 + (speed - 1) * k, gain * k, int(pause * k)


class Supertonic:
    def __init__(self, tts, name):
        self.tts, self.name = tts, f"supertonic:{name}"
        self.style = tts.get_voice_style(voice_name=name)
        self.sample_rate = tts.sample_rate

    def synthesize(self, text, rate=1.0):
        wav, _ = self.tts.synthesize(text, voice_style=self.style, total_steps=8, speed=rate, lang="es")
        return np.asarray(wav, dtype=np.float32).squeeze()


def candidates():
    if family.startswith("supertonic"):
        from supertonic import TTS
        tts = TTS(auto_download=True)
        return {"male": [Supertonic(tts, f"M{i}") for i in range(1, 6)],
                "female": [Supertonic(tts, f"F{i}") for i in range(1, 6)]}
    piper = {"male": ["es_ES-carlfm-x_low", "es_MX-ald-medium", "es_ES-sharvard-medium"],
             "female": ["es_MX-claude-high", "es_ES-sharvard-medium", "es_AR-daniela-high"]}
    speakers = {("male", "es_ES-sharvard-medium"): 0, ("female", "es_ES-sharvard-medium"): 1}
    out = {}
    for g, ids in piper.items():
        out[g] = []
        for v in ids:
            try:
                out[g].append(load_engine(v, "es", speaker=speakers.get((g, v))))
            except Exception as e:  # a voice that can't be downloaded is left out
                print("skip", v, e)
    return out


def median_pitch(wav: np.ndarray, sr: int) -> float:
    """Median F0 in Hz by autocorrelation over voiced 40 ms frames."""
    n, hop = int(0.04 * sr), int(0.01 * sr)
    f0 = []
    for i in range(0, len(wav) - n, hop):
        f = wav[i:i + n] * np.hanning(n)
        if np.sqrt(np.mean(f ** 2)) < 0.02:
            continue
        ac = np.correlate(f, f, "full")[n - 1:]
        lo, hi = int(sr / 400), int(sr / 60)
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.3 * ac[0]:
            f0.append(sr / lag)
    return float(np.median(f0)) if f0 else 0.0


t0 = time.time()
pool = candidates()
if family == "supertonic-all":
    # one engine for every voice; the narrator takes the clearest male voice of the comparison (M4: no word errors,
    # mid pitch) and is left out of the characters' pool
    narrator = next(v for v in pool["male"] if v.name.endswith("M4"))
    pool["male"] = [v for v in pool["male"] if v is not narrator]
else:
    narrator = load_engine("es-male", "es")
probe = "Ya tienes edad para saber que un caballo no se deja sudando al raso."
pitch = {}
for g, vs in pool.items():
    for v in vs:
        pitch[v.name] = median_pitch(v.synthesize(probe), v.sample_rate)
print("pitch", json.dumps(pitch, indent=1))

# casting: per gender, older characters get deeper voices; never the same voice for two characters
AGE_RANK = {"old": 0, "adult": 1, "young": 2, "child": 3}
voice_of, used = {}, set()
for g in ("male", "female"):
    people = sorted((c for c in cast["characters"] if c["gender"] == g), key=lambda c: AGE_RANK.get(c["age"], 1))
    free = sorted(pool.get(g, []), key=lambda v: pitch[v.name])
    if len(people) == 1 and free:
        # one character: pick by age from the whole range (old -> deepest, young -> highest)
        idx = round(AGE_RANK.get(people[0]["age"], 1) / 3 * (len(free) - 1))
        voice_of[people[0]["name"]] = free[idx]
    else:
        # spread over the whole range, oldest on the deepest voice and youngest on the highest
        for i, c in enumerate(people[:len(free)]):
            voice_of[c["name"]] = free[round(i * (len(free) - 1) / max(1, min(len(people), len(free)) - 1))]
names = {c["name"]: c["name"] for c in cast["characters"]}
for c in cast["characters"]:
    for a in c.get("aliases", []):
        names[a] = c["name"]
print("casting", {k: v.name for k, v in voice_of.items()})

paras = [p for p in (Path(__file__).parents[1] / "tts_compare" / "passage.txt").read_text(encoding="utf-8").splitlines()
         if p.strip()]
book = Book("t", "a", "es", [Chapter("c", [Block(PARAGRAPH, p) for p in paras])])
plan = Planner(get_language("es")).plan(book)
by_line = {ln["line"]: ln for ln in cast["lines"]}
dialogue_blocks = []
for u in plan.chapters[0]:
    if u.role == "dialogue" and u.block not in dialogue_blocks:
        dialogue_blocks.append(u.block)

levellers = {}   # one per voice: each voice is brought to the same loudness on its own
loud = {}
pieces, script = [], []
t1 = time.time()
for u in plan.chapters[0]:
    engine, speed, gain, before, who, how = narrator, 1.0, 0.0, 0, "narrator", ""
    if u.role == "dialogue":
        ln = by_line.get(dialogue_blocks.index(u.block) + 1, {})
        who = names.get(ln.get("speaker", ""), ln.get("speaker", ""))
        engine = voice_of.get(who, narrator)
        speed, gain, before = delivery(ln.get("emotion", "neutral"), ln.get("intensity", 2))
        how = f"{ln.get('emotion')} {ln.get('intensity')}"
    wav = engine.synthesize(u.text, u.rate * speed)
    wav = audio.resample(wav, engine.sample_rate, SR)
    wav = audio.fade(audio.trim(wav, SR), SR)
    level = levellers.setdefault(engine.name, audio.Leveller())
    wav = level(wav)
    if wav.size:
        loud.setdefault(who, []).append(float(np.sqrt(np.mean(wav ** 2))))
    wav = wav * (10 ** (gain / 20))
    if before:
        pieces.append(audio.silence(before, SR))
    pieces += [wav, audio.silence(u.pause_ms, SR)]
    script.append(f"[{who}{', ' + how if how else ''} -> {engine.name.rsplit('/', 1)[-1]}] {u.text}")
synth = time.time() - t1
mix = np.clip(np.concatenate(pieces), -1, 1)
tag = f"multivoice-{family}"
sf.write(out / f"{tag}.wav", mix, SR)
(out / f"{tag}.txt").write_text("\n".join(script) + "\n", encoding="utf-8")
(out / f"{tag}.json").write_text(json.dumps({"load": round(t1 - t0, 1), "paragraphs": [
    {"seconds": len(mix) / SR, "compute": synth}], "pitch": pitch,
    "casting": {k: v.name for k, v in voice_of.items()},
    "loudness_db": {k: round(20 * np.log10(np.median(v)), 1) for k, v in loud.items()}}, indent=1))
print("loudness (dB, median per utterance, before emotion):",
      {k: round(20 * np.log10(np.median(v)), 1) for k, v in loud.items()})
print("\n".join(script))
print(f"{len(mix) / SR:.1f} s of audio in {synth:.1f} s")
