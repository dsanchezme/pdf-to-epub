"""Audio assembly: trimming, levelling, silences, streaming WAV output and encoding.

Chapters of a novel can last hours, so audio is written to disk as it is
produced instead of being kept in memory. Encoding to MP3, Opus or a single
M4B audiobook with chapter marks uses FFmpeg (free) when it is installed.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

FORMATS = ("wav", "mp3", "opus", "m4b")


def trim(samples: np.ndarray, sr: int, threshold: float = 0.012, margin_ms: int = 25) -> np.ndarray:
    """Remove leading and trailing silence so the planned pauses are exact."""
    if samples.size == 0:
        return samples
    win = max(1, sr // 100)  # 10 ms windows
    n = samples.size // win
    if n == 0:
        return samples
    env = np.abs(samples[: n * win]).reshape(n, win).max(axis=1)
    loud = np.nonzero(env > threshold)[0]
    if loud.size == 0:
        return samples[:0]
    margin = int(sr * margin_ms / 1000)
    start = max(0, loud[0] * win - margin)
    end = min(samples.size, (loud[-1] + 1) * win + margin)
    return samples[start:end]


def fade(samples: np.ndarray, sr: int, ms: int = 8) -> np.ndarray:
    n = min(samples.size // 2, int(sr * ms / 1000))
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
        samples = samples.copy()
        samples[:n] *= ramp
        samples[-n:] *= ramp[::-1]
    return samples


class Leveller:
    """Keeps a voice at a steady loudness without flattening its natural dynamics.

    The gain is learned from the first utterances (median RMS) and then held,
    so an exclamation stays louder than a whisper; a soft limiter prevents
    clipping.
    """

    def __init__(self, target_rms: float = 0.075, learn: int = 12):
        self.target = target_rms
        self.learn = learn
        self.rms: list[float] = []
        self.gain = 1.0

    def __call__(self, samples: np.ndarray) -> np.ndarray:
        if samples.size == 0:
            return samples
        if len(self.rms) < self.learn:
            r = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
            if r > 1e-4:
                self.rms.append(r)
                self.gain = float(np.clip(self.target / np.median(self.rms), 0.25, 8.0))
        out = samples * self.gain
        return np.tanh(out * 1.1) / np.tanh(1.1) if np.max(np.abs(out)) > 0.9 else out


def limit(samples: np.ndarray, ceiling: float = 0.9) -> np.ndarray:
    """Soft-limit peaks above the ceiling so a louder line never clips."""
    if samples.size == 0 or np.max(np.abs(samples)) <= ceiling:
        return samples
    return (np.tanh(samples * 1.1) / np.tanh(1.1)).astype(np.float32)


def silence(ms: int, sr: int) -> np.ndarray:
    return np.zeros(int(sr * ms / 1000), dtype=np.float32)


class WavWriter:
    def __init__(self, path: str | Path, sr: int):
        self.path = Path(path)
        self.sr = sr
        self.frames = 0
        self.w = wave.open(str(self.path), "wb")
        self.w.setnchannels(1)
        self.w.setsampwidth(2)
        self.w.setframerate(sr)

    def write(self, samples: np.ndarray) -> None:
        pcm = np.clip(samples * 32767.0, -32768, 32767).astype("<i2")
        self.w.writeframes(pcm.tobytes())
        self.frames += pcm.size

    @property
    def seconds(self) -> float:
        return self.frames / self.sr

    def close(self) -> None:
        self.w.close()


def resample(samples: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or samples.size == 0:
        return samples
    n = int(round(samples.size * sr_to / sr_from))
    x = np.linspace(0, samples.size - 1, n)
    return np.interp(x, np.arange(samples.size), samples).astype(np.float32)


# ---------------------------------------------------------------- encoding
def ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def encode(wav: Path, fmt: str, title: str = "", artist: str = "", album: str = "", track: int | None = None) -> Path:
    """Encode a WAV file to ``fmt`` next to it and remove the WAV."""
    if fmt == "wav":
        return wav
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg is needed for MP3/Opus/M4B output (free: https://ffmpeg.org). "
                           "Use --format wav or install it.")
    out = wav.with_suffix("." + fmt)
    codec = {"mp3": ["-c:a", "libmp3lame", "-q:a", "4"], "opus": ["-c:a", "libopus", "-b:a", "40k"]}[fmt]
    meta = []
    for k, v in (("title", title), ("artist", artist), ("album", album)):
        if v:
            meta += ["-metadata", f"{k}={v}"]
    if track is not None:
        meta += ["-metadata", f"track={track}"]
    subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(wav), *codec, *meta, str(out)], check=True)
    wav.unlink()
    return out


def build_m4b(parts: list[tuple[str, Path, float]], out: Path, title: str, author: str,
              cover: bytes | None = None) -> Path:
    """Join chapter WAVs into one M4B audiobook with chapter marks.

    ``parts`` holds (chapter title, wav path, duration in seconds).
    """
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("FFmpeg is needed for M4B output (free: https://ffmpeg.org)")
    with tempfile.TemporaryDirectory() as td:
        listing = Path(td, "list.txt")
        listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for _, p, _ in parts), encoding="utf-8")
        meta = [";FFMETADATA1", f"title={_esc(title)}", f"artist={_esc(author)}", f"album={_esc(title)}",
                "genre=Audiobook"]
        t = 0.0
        for name, _, dur in parts:
            meta += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(t * 1000)}", f"END={int((t + dur) * 1000)}",
                     f"title={_esc(name)}"]
            t += dur
        meta_path = Path(td, "meta.txt")
        meta_path.write_text("\n".join(meta) + "\n", encoding="utf-8")
        cmd = [exe, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
               "-i", str(meta_path)]
        maps = ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1"]
        if cover:
            cover_path = Path(td, "cover.jpg")
            cover_path.write_bytes(cover)
            cmd += ["-i", str(cover_path)]
            maps += ["-map", "2:v", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
        cmd += maps + ["-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(out)]
        subprocess.run(cmd, check=True)
    return out


def _esc(s: str) -> str:
    return "".join("\\" + c if c in "=;#\\\n" else c for c in s)
