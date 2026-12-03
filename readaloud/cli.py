"""Command line interface.

    readaloud convert book.epub                 # -> book.audio/ (one MP3 per chapter) + report
    readaloud convert book.pdf --format m4b     # a single audiobook with chapter marks
    readaloud play book.epub --chapters 3       # read aloud through the speakers
    readaloud analyze book.epub                 # report only: structure, dialogue, words to check
    readaloud names book.epub --preview n.wav   # how foreign names will be said (book.lexicon.json)
    readaloud say "¿Qué te pasa?" -o test.wav --lang es
    readaloud voices                            # list recommended free voices
    readaloud download es-female
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def _chapters(spec: str | None, n: int) -> list[int]:
    if not spec:
        return list(range(n))
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        lo = int(a)
        hi = int(b) if b else lo
        if not (1 <= lo <= hi <= n):
            raise SystemExit(f"--chapters {spec}: the book has chapters 1-{n}")
        out += list(range(lo - 1, hi))
    return out


def _load_json(path: str | None) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8")) if path else {}


def _prepare(args):
    from .lang import get_language
    from .prosody import Planner, Profile
    from .sources import load_book

    print(f"Reading {args.book}…", file=sys.stderr)
    book = load_book(args.book, args.lang, _load_json(getattr(args, "pdf_config", None)))
    lang = get_language(book.language)
    profile = Profile.from_dict(_load_json(args.settings))
    if args.notes:
        profile.notes = args.notes
    if args.dialogue:
        profile.dialogue = args.dialogue
    planner = Planner(lang, profile, _book_lexicon(args, book))
    plan = planner.plan(book)
    return book, lang, profile, plan


def _lexicon_path(book_path: str) -> Path:
    return Path(str(Path(book_path).with_suffix("")) + ".lexicon.json")


def _book_lexicon(args, book) -> dict:
    """The --lexicon file; else the book's own <book>.lexicon.json, made from the names it finds on first use."""
    if args.lexicon:
        return _load_json(args.lexicon)
    path = _lexicon_path(args.book)
    if not path.exists():
        from .names import propose

        found = {p["name"]: p["say"] for p in propose(book)}
        if not found:
            return {}
        path.write_text(json.dumps(found, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{len(found)} foreign names will be said the Spanish way; review them in {path} "
              f"(or run 'readaloud names {args.book} --preview names.wav' to hear them)", file=sys.stderr)
    return _load_json(str(path))


def _voices(args, language: str):
    from .render import Voices
    from .voices import default_voice, load_engine

    voice = args.voice or default_voice(language)
    narrator = load_engine(voice, language, args.speaker)
    dialogue = None
    if args.dialogue_voice:
        dialogue = load_engine(args.dialogue_voice, language, args.dialogue_speaker)
    if args.rate != 1.0:
        for eng in filter(None, (narrator, dialogue)):
            _scale_rate(eng, args.rate)
    return voice, Voices(narrator, dialogue)


def _scale_rate(engine, rate: float) -> None:
    original = engine.synthesize

    def synth(text: str, r: float = 1.0):
        return original(text, r * rate)

    engine.synthesize = synth


def _cover(path: str) -> bytes | None:
    if not path.lower().endswith(".epub"):
        return None
    import zipfile
    with zipfile.ZipFile(path) as z:
        imgs = [n for n in z.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png")) and "cover" in n.lower()]
        imgs = imgs or [n for n in z.namelist() if n.lower().endswith((".jpg", ".jpeg"))]
        return z.read(imgs[0]) if imgs else None


def cmd_convert(args) -> int:
    from . import report
    from .audio import ffmpeg
    from .render import render

    book, lang, profile, plan = _prepare(args)
    fmt = args.format or ("mp3" if ffmpeg() else "wav")
    out = Path(args.output) if args.output else Path(str(Path(args.book).with_suffix("")) + ".audio")
    voice, voices = _voices(args, lang.code)
    rep = report.build(book, plan, lang, profile, voice, args.rate)
    rpath = report.write(rep, plan, profile, out / "report")
    from .organize import Layout, organize

    sel = _chapters(args.chapters, len(plan.chapters))
    layout = Layout(max_minutes=args.max_minutes, min_minutes=args.min_minutes, folders=args.folders)
    tracks = organize(book, plan, layout, sel)
    folders = sorted({t.folder for t in tracks if t.folder})
    print(f"{book.title}: {len(tracks)} file(s) in {len(folders) or 1} folder(s), voice {voice}, format {fmt}",
          file=sys.stderr)
    res = render(tracks, voices, out, fmt, title=book.title, author=book.author, force=args.force,
                 limit=args.limit, cover=_cover(args.book) if fmt == "m4b" else None,
                 log=lambda m: print(m, file=sys.stderr))
    print(f"Audio: {res.audiobook or out}")
    print(f"Report: {rpath}")
    return 0


def cmd_play(args) -> int:
    from .render import play

    book, lang, profile, plan = _prepare(args)
    _, voices = _voices(args, lang.code)
    play(plan, voices, _chapters(args.chapters, len(plan.chapters)), log=lambda m: print(m, file=sys.stderr))
    return 0


def cmd_analyze(args) -> int:
    from . import report
    from .voices import default_voice

    book, lang, profile, plan = _prepare(args)
    out = Path(args.output or str(Path(args.book).with_suffix("")) + ".audio") / "report"
    rep = report.build(book, plan, lang, profile, args.voice or default_voice(lang.code), args.rate)
    path = report.write(rep, plan, profile, out)
    print(f"Report: {path}")
    for it in rep["issues"]:
        print(f"  [{it['code']}] {it['message']}")
    return 0


def cmd_say(args) -> int:
    from .audio import WavWriter
    from .document import PARAGRAPH, Block, Chapter
    from .lang import get_language
    from .prosody import Planner, Profile
    from .render import synthesize_utterances

    lang = get_language(args.lang)
    planner = Planner(lang, Profile.from_dict(_load_json(args.settings)), _load_json(args.lexicon))
    planner.style = lang.dialogue_style
    utts = planner.plan_chapter(Chapter("", [Block(PARAGRAPH, t) for t in args.text.split("\n") if t.strip()]))
    for u in utts:
        u.pause_ms = min(u.pause_ms, 1000)
    _, voices = _voices(args, lang.code)
    w = WavWriter(args.output, voices.sample_rate)
    synthesize_utterances(utts, voices, w.write)
    w.close()
    print(f"{args.output} ({w.seconds:.1f} s)")
    return 0


def cmd_names(args) -> int:
    """Find foreign names, propose how to say them, and merge the proposals into the book's lexicon."""
    from .names import propose
    from .sources import load_book

    book = load_book(args.book, args.lang)
    path = Path(args.output) if args.output else _lexicon_path(args.book)
    lexicon = _load_json(str(path)) if path.exists() else {}
    found = propose(book)
    added = 0
    for p in found:
        if p["name"] not in lexicon:  # entries already there may be corrections: keep them
            lexicon[p["name"]] = p["say"]
            added += 1
    path.write_text(json.dumps(lexicon, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for p in found:
        print(f"{p['name']:16} -> {lexicon[p['name']]:16} ({p['origin']}, {p['count']}x)")
    print(f"Lexicon: {path} ({added} new, {len(lexicon)} in total)")
    if args.preview:
        from .audio import WavWriter, silence
        from .voices import default_voice, load_engine

        voice = load_engine(args.voice or default_voice(book.language[:2]), book.language[:2])
        w = WavWriter(args.preview, voice.sample_rate)
        for name, say in lexicon.items():  # each name as written, then as it will be said
            for text in (name, say):
                w.write(voice.synthesize(text + "."))
                w.write(silence(400, voice.sample_rate))
            w.write(silence(700, voice.sample_rate))
        w.close()
        print(f"Preview: {args.preview}")
    return 0


def cmd_voices(args) -> int:
    from .voices import CATALOG, DEFAULTS, is_installed

    for v in CATALOG:
        if args.lang and v.language != args.lang:
            continue
        mark = "✓" if is_installed(v.id) else " "
        default = "  (default)" if DEFAULTS.get(v.language) == v.id else ""
        print(f"{mark} {v.id:12} {v.gender:7} {v.description:42} {v.license}{default}")
    print("\n✓ = downloaded. Use with --voice, e.g. --voice es-female.")
    print("Any other Piper voice id (https://huggingface.co/rhasspy/piper-voices), kokoro:<name>, "
          "or a path to a .onnx file also works.")
    return 0


def cmd_download(args) -> int:
    from .voices import download

    for v in args.voice:
        download(v)
        print(f"{v}: ready")
    return 0


def _common(p: argparse.ArgumentParser, book: bool = True) -> None:
    if book:
        p.add_argument("book", help=".epub or .pdf file")
        p.add_argument("--chapters", help="chapters to read, e.g. 3 or 2-5,8 (see the report for numbers)")
        p.add_argument("--notes", choices=["inline", "end", "skip"], help="where footnotes are read (default inline)")
        p.add_argument("--dialogue", choices=["auto", "dash", "quotes", "none"],
                       help="dialogue convention (default: detected from the book)")
        p.add_argument("--pdf-config", help="pdf2epub settings file, for PDF input")
    p.add_argument("--lang", help="language code (default: from the book)")
    p.add_argument("--voice", help="voice: es-male, es-male-2, es-female, es-female-2, en-male, en-female… (see 'readaloud voices')")
    p.add_argument("--speaker", type=int, help="speaker number for multi-speaker voices")
    p.add_argument("--dialogue-voice", help="optional second voice for dialogue")
    p.add_argument("--dialogue-speaker", type=int)
    p.add_argument("--rate", type=float, default=1.0, help="speaking rate, e.g. 0.9 slower, 1.15 faster")
    p.add_argument("--settings", help="JSON file with pause/rate settings (see report/settings.json)")
    p.add_argument("--lexicon", help="JSON file of pronunciation respellings {\"word\": \"respelling\"}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="readaloud", description="Read EPUB and PDF books aloud with natural pacing.")
    ap.add_argument("--version", action="version", version=f"readaloud {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("convert", help="make an audiobook (one file per chapter, or a single M4B)")
    _common(p)
    p.add_argument("-o", "--output", help="output folder (default: <book>.audio)")
    p.add_argument("--format", choices=["mp3", "opus", "wav", "m4b"], help="default: mp3 if FFmpeg is installed")
    p.add_argument("--force", action="store_true", help="re-render chapters that already exist")
    p.add_argument("--limit", type=int, help="only the first N utterances of each file (preview)")
    p.add_argument("--max-minutes", type=float, default=40,
                   help="split chapters longer than this at headings, scene breaks or paragraph ends (default 40)")
    p.add_argument("--min-minutes", type=float, default=3,
                   help="merge chapters shorter than this with the next one (default 3)")
    p.add_argument("--folders", choices=["auto", "parts", "none"], default="auto",
                   help="one folder per part of the book (auto: only when the book has parts)")
    p.set_defaults(func=cmd_convert)

    p = sub.add_parser("play", help="read aloud through the speakers")
    _common(p)
    p.set_defaults(func=cmd_play)

    p = sub.add_parser("analyze", help="write the listening report without making audio")
    _common(p)
    p.add_argument("-o", "--output", help="output folder (default: <book>.audio)")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("say", help="speak a piece of text into a WAV file")
    p.add_argument("text")
    p.add_argument("-o", "--output", default="say.wav")
    _common(p, book=False)
    p.set_defaults(func=cmd_say, lang="es")

    p = sub.add_parser("names", help="find foreign names and propose how to say them (the book's lexicon)")
    p.add_argument("book", help=".epub or .pdf file")
    p.add_argument("--lang", help="language code (default: from the book)")
    p.add_argument("-o", "--output", help="lexicon file (default: <book>.lexicon.json)")
    p.add_argument("--preview", help="WAV file with each name as written and as it will be said")
    p.add_argument("--voice", help="voice for the preview (default: the language's default voice)")
    p.set_defaults(func=cmd_names)

    p = sub.add_parser("voices", help="list recommended voices")
    p.add_argument("--lang")
    p.set_defaults(func=cmd_voices)

    p = sub.add_parser("download", help="download voices for offline use")
    p.add_argument("voice", nargs="+")
    p.set_defaults(func=cmd_download)

    args = ap.parse_args(argv)
    if getattr(args, "func", None) is cmd_say and not args.lang:
        args.lang = "es"
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
