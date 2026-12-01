"""Bridge between the web reader (JavaScript) and readaloud's Python planner, run in Pyodide.

The phone app uses exactly the same EPUB reader, language rules and prosody
planner as the command line tool; only the voice differs (the device's own
offline speech voices instead of Piper).
"""

import json

from readaloud.lang import LANGUAGES, get_language
from readaloud.prosody import Planner, Profile, detect_dialogue_style
from readaloud.sources.epub import read_epub

_state = {}


def open_book(path: str, settings_json: str = "{}", lexicon_json: str = "{}") -> str:
    book = read_epub(path)
    code = book.language if book.language in LANGUAGES else "en"
    lang = get_language(code)
    profile = Profile.from_dict(json.loads(settings_json or "{}"))
    planner = Planner(lang, profile, json.loads(lexicon_json or "{}"))
    planner.style = profile.dialogue if profile.dialogue != "auto" else detect_dialogue_style(book, lang)
    _state.update(book=book, planner=planner)
    return json.dumps({
        "title": book.title, "author": book.author, "language": book.language, "dialogue": planner.style,
        "chapters": [{"title": c.title, "words": c.words} for c in book.chapters],
    }, ensure_ascii=False)


def chapter(index: int) -> str:
    book, planner = _state["book"], _state["planner"]
    ch = book.chapters[index]
    utts = planner.plan_chapter(ch, index)
    return json.dumps({
        "title": ch.title,
        "blocks": [{"kind": b.kind, "text": b.text, "level": b.level, "notes": b.notes} for b in ch.blocks],
        "utterances": [[u.text, u.role, u.pause_ms, u.rate, u.block] for u in utts],
    }, ensure_ascii=False)
