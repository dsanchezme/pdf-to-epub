"""Render a prosody plan to audio files, one per chapter, and optionally an M4B audiobook."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import audio
from .organize import Track, playlist, safe_name
from .prosody import Plan, Utterance


@dataclass
class Voices:
    """The narrator voice, plus an optional second voice for dialogue."""

    narrator: object
    dialogue: object | None = None

    @property
    def sample_rate(self) -> int:
        return self.narrator.sample_rate

    def for_role(self, role: str):
        if role == "dialogue" and self.dialogue is not None:
            return self.dialogue
        return self.narrator


@dataclass
class TrackResult:
    track: Track
    path: Path
    seconds: float
    skipped: bool = False


@dataclass
class RenderResult:
    tracks: list[TrackResult] = field(default_factory=list)
    audiobook: Path | None = None
    playlist: Path | None = None
    synth_seconds: float = 0.0


def synthesize_utterances(utts: list[Utterance], voices: Voices, sink, leveller: audio.Leveller | None = None,
                          lead_ms: int = 0) -> int:
    """Synthesize utterances into ``sink`` (a callable taking float32 arrays). Returns samples written."""
    sr = voices.sample_rate
    leveller = leveller or audio.Leveller()
    total = 0
    if lead_ms:
        s = audio.silence(lead_ms, sr)
        sink(s)
        total += s.size
    for u in utts:
        engine = voices.for_role(u.role)
        wav = engine.synthesize(u.text, u.rate)
        wav = audio.resample(wav, engine.sample_rate, sr)
        wav = audio.fade(audio.trim(wav, sr), sr)
        wav = leveller(wav)
        if u.gain_db:
            # on top of the levelled voice: a shout stays louder, a whisper softer
            wav = audio.limit(wav * np.float32(10 ** (u.gain_db / 20)))
        sink(wav)
        gap = audio.silence(u.pause_ms, sr)
        sink(gap)
        total += wav.size + gap.size
    return total


def render(tracks: list[Track], voices: Voices, out_dir: str | Path, fmt: str = "mp3", title: str = "",
           author: str = "", force: bool = False, limit: int | None = None, lead_ms: int = 600,
           cover: bytes | None = None, log=print) -> RenderResult:
    """Write the tracks chosen by :func:`readaloud.organize.organize` into ``out_dir``.

    Finished tracks are kept between runs (resume after an interruption);
    pass ``force`` to render them again. ``limit`` renders only the first
    utterances of each track, for previews. With ``fmt="m4b"`` the tracks
    become the chapter marks of a single audiobook file.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result = RenderResult()
    leveller = audio.Leveller()
    track_fmt = "wav" if fmt == "m4b" else fmt
    base = out / ".m4b-work" if fmt == "m4b" else out
    for t in tracks:
        utts = t.utterances[:limit] if limit else t.utterances
        folder = base / t.folder if t.folder else base
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / f"{t.filename}.{track_fmt}"
        label = f"[{t.number}/{len(tracks)}] {t.folder + '/' if t.folder else ''}{t.filename}"
        if final.exists() and not force and not limit:
            result.tracks.append(TrackResult(t, final, _duration(final), skipped=True))
            log(f"  {label}: already done")
            continue
        tmp = folder / f"{t.filename}.wav.part"
        writer = audio.WavWriter(tmp, voices.sample_rate)
        t0 = time.time()
        try:
            synthesize_utterances(utts, voices, writer.write, leveller, lead_ms)
        finally:
            writer.close()
        elapsed = time.time() - t0
        result.synth_seconds += elapsed
        wav = folder / f"{t.filename}.wav"
        tmp.replace(wav)
        path = audio.encode(wav, track_fmt, title=t.filename.split(" - ", 1)[-1], artist=author, album=title,
                            track=t.number)
        result.tracks.append(TrackResult(t, path, writer.seconds))
        speed = writer.seconds / elapsed if elapsed else 0
        log(f"  {label}: {_hms(writer.seconds)} of audio in {_hms(elapsed)} ({speed:.0f}x real time)")
    if fmt == "m4b" and result.tracks:
        book = out / f"{safe_name(title or 'audiobook', 80)}.m4b"
        audio.build_m4b([(r.path.stem.split(" - ", 1)[-1], r.path, r.seconds) for r in result.tracks],
                        book, title, author, cover)
        result.audiobook = book
        import shutil
        shutil.rmtree(base, ignore_errors=True)
    elif result.tracks:
        result.playlist = out / "playlist.m3u8"
        result.playlist.write_text(playlist([r.track for r in result.tracks], track_fmt), encoding="utf-8")
    return result


def _duration(path: Path) -> float:
    if path.suffix == ".wav":
        import wave
        with wave.open(str(path)) as w:
            return w.getnframes() / w.getframerate()
    exe = audio.shutil.which("ffprobe")
    if exe:
        import subprocess
        r = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True)
        try:
            return float(r.stdout.strip())
        except ValueError:
            pass
    return 0.0


def _hms(seconds: float) -> str:
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def play(plan: Plan, voices: Voices, chapters: list[int], log=print) -> None:
    """Read aloud through the speakers (needs ffplay, aplay or paplay)."""
    import shutil
    import subprocess
    sr = voices.sample_rate
    if shutil.which("ffplay"):
        cmd = ["ffplay", "-loglevel", "error", "-nodisp", "-autoexit", "-f", "s16le", "-ar", str(sr), "-i", "-"]
        if _ffplay_needs_ch_layout():
            cmd[cmd.index("-ar"):cmd.index("-ar")] = ["-ch_layout", "mono"]
        else:
            cmd[cmd.index("-ar"):cmd.index("-ar")] = ["-ac", "1"]
    elif shutil.which("aplay"):
        cmd = ["aplay", "-q", "-f", "S16_LE", "-c", "1", "-r", str(sr)]
    elif shutil.which("paplay"):
        cmd = ["paplay", "--raw", "--format=s16le", "--channels=1", f"--rate={sr}"]
    else:
        raise RuntimeError("no audio player found: install FFmpeg (ffplay), or write files with 'readaloud convert'")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def sink(samples: np.ndarray) -> None:
        proc.stdin.write(np.clip(samples * 32767.0, -32768, 32767).astype("<i2").tobytes())

    leveller = audio.Leveller()
    try:
        for ci in chapters:
            log(f"▶ {plan.titles[ci]}")
            synthesize_utterances(plan.chapters[ci], voices, sink, leveller, 300)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        proc.wait()


def _ffplay_needs_ch_layout() -> bool:
    import subprocess
    try:
        r = subprocess.run(["ffplay", "-version"], capture_output=True, text=True)
        m = re.search(r"version n?(\d+)", r.stdout)
        return bool(m) and int(m.group(1)) >= 5
    except OSError:
        return False


__all__ = ["Voices", "render", "play", "synthesize_utterances"]
