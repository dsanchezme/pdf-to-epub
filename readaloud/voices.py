"""Voice catalog, download and lookup.

Voices are downloaded once into a local folder and then work offline. The
primary source is the official Piper voice repository on Hugging Face; the
sherpa-onnx GitHub releases, which repackage the same Piper models, are used
as a fallback mirror. Every voice listed here is free to use; the license of
its training data is shown by ``readaloud voices``.
"""

from __future__ import annotations

import os
import sys
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

HF_PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models"
KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"


@dataclass(frozen=True)
class Voice:
    id: str  # short name used with --voice
    model: str  # Piper voice id or kokoro:<voice>
    language: str
    gender: str
    description: str
    license: str
    speaker: int | None = None
    # Piper sampling: more variation in intonation (noise) and in phoneme timing (noise_w) sounds less flat
    noise_scale: float | None = None
    noise_w: float | None = None

    @property
    def engine(self) -> str:
        return "kokoro" if self.model.startswith("kokoro:") else "piper"


# A short, curated list: two male and two female voices per language. Any other
# Piper voice id, kokoro:<name> or a path to a .onnx file also works with --voice.
CATALOG: list[Voice] = [
    Voice("es-male", "es_ES-davefx-medium", "es", "male", "Castilian Spanish, expressive (Piper, fast)", "CC0",
          noise_scale=0.8, noise_w=1.0),
    Voice("es-male-2", "kokoro:em_alex", "es", "male", "Spanish (Kokoro, slower to generate)", "Apache-2.0"),
    Voice("es-female", "es_MX-claude-high", "es", "female", "Mexican Spanish (Piper, fast)", "Apache-2.0"),
    Voice("es-female-2", "kokoro:ef_dora", "es", "female", "Spanish (Kokoro, slower to generate)", "Apache-2.0"),
    Voice("en-male", "en_US-ryan-high", "en", "male", "US English (Piper, fast)", "CC BY 4.0"),
    Voice("en-male-2", "kokoro:am_michael", "en", "male", "US English (Kokoro, slower to generate)", "Apache-2.0"),
    Voice("en-female", "kokoro:af_heart", "en", "female", "US English (Kokoro, slower to generate)", "Apache-2.0"),
    Voice("en-female-2", "en_GB-cori-high", "en", "female", "British English (Piper, fast)", "Public domain"),
]
DEFAULTS = {"es": "es-male", "en": "en-male"}


def resolve(voice: str) -> tuple[str, int | None]:
    """Short catalog name → (model id, speaker). Other ids and paths pass through unchanged."""
    v = find(voice)
    return (v.model, v.speaker) if v else (voice, None)


def data_dir() -> Path:
    env = os.environ.get("READING_TOOLS_DATA")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "reading-tools"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/reading-tools"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "reading-tools"


def voices_dir() -> Path:
    return data_dir() / "voices"


def find(voice_id: str) -> Voice | None:
    return next((v for v in CATALOG if v.id == voice_id), None)


def default_voice(language: str) -> str:
    if language not in DEFAULTS:
        raise ValueError(f"no default voice for language '{language}'; pass --voice")
    return DEFAULTS[language]


def piper_paths(voice_id: str) -> tuple[Path, Path]:
    d = voices_dir() / voice_id
    return d / f"{voice_id}.onnx", d / f"{voice_id}.onnx.json"


def kokoro_paths() -> tuple[Path, Path]:
    d = voices_dir() / "kokoro-v1.0"
    return d / "kokoro-v1.0.onnx", d / "voices-v1.0.bin"


def is_installed(voice_id: str) -> bool:
    voice_id = resolve(voice_id)[0]
    if voice_id.startswith("kokoro:"):
        return all(p.exists() for p in kokoro_paths())
    return all(p.exists() for p in piper_paths(voice_id))


# ---------------------------------------------------------------- download
def _fetch(url: str, dest: Path, quiet: bool = False) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "reading-tools"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done, shown = 0, -10
        while True:
            buf = r.read(1 << 20)
            if not buf:
                break
            f.write(buf)
            done += len(buf)
            pct = done * 100 // total if total else 0
            if not quiet and total and pct >= shown + 10:
                shown = pct - pct % 10
                print(f"  {dest.name}: {shown}% of {total >> 20} MB", file=sys.stderr)
    tmp.replace(dest)


def _piper_hf_url(voice_id: str, ext: str) -> str:
    locale, name, quality = voice_id.split("-", 2)
    family = locale.split("_")[0]
    return f"{HF_PIPER}/{family}/{locale}/{name}/{quality}/{voice_id}{ext}"


def _download_piper(voice_id: str, quiet: bool) -> None:
    onnx, cfg = piper_paths(voice_id)
    errors = []
    try:
        _fetch(_piper_hf_url(voice_id, ".onnx.json"), cfg, quiet)
        _fetch(_piper_hf_url(voice_id, ".onnx"), onnx, quiet)
        return
    except Exception as e:  # network blocked, mirror down… try the GitHub mirror
        errors.append(f"Hugging Face: {e}")
    try:
        url = f"{SHERPA}/vits-piper-{voice_id}.tar.bz2"
        if not quiet:
            print(f"  trying mirror {url}", file=sys.stderr)
        archive = onnx.parent / "voice.tar.bz2"
        _fetch(url, archive, quiet)
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                base = os.path.basename(member.name)
                if base in (onnx.name, cfg.name, "MODEL_CARD") and member.isfile():
                    src = tar.extractfile(member)
                    (onnx.parent / base).write_bytes(src.read())
        archive.unlink()
        if not (onnx.exists() and cfg.exists()):
            raise RuntimeError("archive did not contain the voice files")
    except Exception as e:
        errors.append(f"GitHub mirror: {e}")
        raise RuntimeError(f"could not download voice {voice_id}:\n  " + "\n  ".join(errors)) from e


def download(voice_id: str, quiet: bool = False) -> None:
    voice_id = resolve(voice_id)[0]
    if voice_id.startswith("kokoro:"):
        model, voices = kokoro_paths()
        for path in (model, voices):
            if not path.exists():
                _fetch(f"{KOKORO}/{path.name}", path, quiet)
        return
    if voice_id.count("-") < 2:
        raise ValueError(f"unknown voice '{voice_id}'. See: readaloud voices")
    if not is_installed(voice_id):
        _download_piper(voice_id, quiet)


def load_engine(voice: str, language: str, speaker: int | None = None, auto_download: bool = True):
    """Build an engine from a catalog id, any Piper voice id, ``kokoro:<voice>`` or a path to a .onnx file."""
    entry = find(voice)
    voice, catalog_speaker = resolve(voice)
    speaker = speaker if speaker is not None else catalog_speaker
    tuning = {"noise_scale": entry.noise_scale, "noise_w": entry.noise_w} if entry else {}
    if voice.endswith(".onnx") and Path(voice).exists():
        from .engines.piper import PiperEngine
        return PiperEngine(voice, speaker=speaker)
    if not is_installed(voice):
        if not auto_download:
            raise RuntimeError(f"voice {voice} is not installed. Run: readaloud download {voice}")
        print(f"Downloading voice {voice} (first use only)…", file=sys.stderr)
        download(voice)
    if voice.startswith("kokoro:"):
        from .engines.kokoro import KokoroEngine
        model, voices = kokoro_paths()
        return KokoroEngine(str(model), str(voices), voice.split(":", 1)[1], language)
    from .engines.piper import PiperEngine
    return PiperEngine(str(piper_paths(voice)[0]), speaker=speaker, **tuning)


__all__ = ["CATALOG", "Voice", "download", "load_engine", "default_voice", "is_installed", "data_dir"]
