"""Transcribe each sample with Whisper and compare it with the text: skipped, changed or invented words."""
import difflib
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from readaloud.lang import get_language

here = Path(__file__).parent
root = Path(sys.argv[1])
dest = Path(sys.argv[2])
dest.mkdir(parents=True, exist_ok=True)
asr = WhisperModel("medium", device="cpu", compute_type="int8")


def words(t):
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-zñ]+", t)


ref = words(next(root.rglob("passage_spoken.txt")).read_text(encoding="utf-8"))
lines = ["# Spanish voice comparison", "", "Passage: an original text written for this test, in the style of the book (dash dialogue, questions, exclamations, a year and a Roman numeral; " + str(len(ref)) + " words).",
         "Machine: GitHub Actions runner, 4 CPU cores, no GPU.", "",
         "| Voice | Audio | Time to generate | Real-time factor | Word errors (Whisper medium) |", "|---|---|---|---|---|"]
details = []
for name in ["davefx", "chatterbox", "cosyvoice3"]:
    wavs = list(root.rglob(f"{name}.wav"))
    if not wavs:
        lines.append(f"| {name} | failed | | | |")
        continue
    wav = wavs[0]
    info = json.loads(wav.with_suffix(".json").read_text())
    secs = sum(p["seconds"] for p in info["paragraphs"])
    comp = sum(p["compute"] for p in info["paragraphs"])
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768
    segs, _ = asr.transcribe(audio, language="es", beam_size=5)
    hyp = words(get_language("es").normalize(" ".join(s.text for s in segs)))  # Whisper writes numbers as digits
    sm = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    ops = [o for o in sm.get_opcodes() if o[0] != "equal"]
    errs = sum(max(i2 - i1, j2 - j1) for _, i1, i2, j1, j2 in ops)
    lines.append(f"| {name} | {secs:.0f} s | {comp:.0f} s (+{info['load']:.0f} s load) | {comp / secs:.2f} | {errs} ({errs / len(ref):.1%}) |")
    details += ["", f"## {name}", ""] + [f"- {op}: `{' '.join(ref[i1:i2])}` → `{' '.join(hyp[j1:j2])}`" for op, i1, i2, j1, j2 in ops]
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-ac", "1", "-b:a", "64k", str(dest / f"{name}.mp3")], check=True)
(dest / "report.md").write_text("\n".join(lines + details) + "\n", encoding="utf-8")
print("\n".join(lines + details))
