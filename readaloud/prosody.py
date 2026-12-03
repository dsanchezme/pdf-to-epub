"""Prosody planning: from book structure to a sequence of utterances.

Neural voices already produce good intonation and word stress *inside* a
sentence, as long as they receive the punctuation that shapes it (¿…?, ¡…!,
commas, ellipses). What they cannot know is the structure *around* the
sentence: that a heading must be followed by a long pause, that "—dijo
Guy—" is a narrator's aside that is spoken quicker and in a lower register
than the speech around it, that a new speaker begins, or that a scene ends.

This module adds that layer. It splits each block into utterances at the
points where a human reader breathes, keeps the punctuation that drives the
voice's intonation, and assigns each utterance

* a role (narration, dialogue, aside, heading, quote, verse, note),
* a relative speaking rate, and
* the length of the silence that follows it,

all derived from the punctuation and the document structure. Every number is
in :class:`Profile` and can be overridden from a JSON settings file.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field, fields

from .document import HEADING, PARAGRAPH, QUOTE, SCENE_BREAK, VERSE, Book, Chapter, heading_phrases
from .delivery import DeliveryReader, scaled
from .lang import LETTER, LOWER, UPPER, Language

DASHES = "—―–"
QUOTE_CHARS = "\"“”«»„‟"
OPEN_Q = "“«„‟"
CLOSE_Q = "”»"
TERMINAL = ".!?…"


@dataclass
class Profile:
    """Timings (milliseconds) and relative rates. 1.0 = the voice's natural rate."""

    # silences after punctuation
    comma: int = 180
    semicolon: int = 320
    colon: int = 360
    sentence: int = 420
    question: int = 480
    exclamation: int = 460
    ellipsis: int = 650
    aside: int = 240  # before a narrator's aside inside dialogue
    short_sentence_factor: float = 0.65  # "¡Nada! ¡Nada!" — fast succession
    # silences between structural units
    line: int = 380  # verse line / heading line
    paragraph: int = 700
    dialogue_turn: int = 800
    quote_block: int = 900
    heading: tuple[int, int, int] = (1800, 1400, 1000)  # after a heading of level 1, 2, 3+
    before_heading: int = 1200
    scene_break: int = 2000
    chapter_start: int = 600
    chapter_end: int = 2500
    # relative rates (>1 faster)
    rate_narration: float = 1.0
    rate_dialogue: float = 1.0
    rate_aside: float = 1.07
    rate_heading: float = 0.9
    rate_quote: float = 0.95
    rate_verse: float = 0.92
    rate_note: float = 1.05
    # utterances longer than this are split at clause boundaries
    max_chars: int = 280
    # footnotes: "inline" (after the paragraph that cites them), "end" (end of chapter) or "skip"
    notes: str = "inline"
    # "auto" detects the book's convention; or "dash", "quotes", "none"
    dialogue: str = "auto"
    # how much the narrator's cues ("susurró", "con la voz quebrada") change pace, loudness and pauses:
    # 0 = off, 1 = default
    delivery: float = 1.0

    @classmethod
    def from_dict(cls, data: dict) -> "Profile":
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"unknown prosody settings: {', '.join(sorted(unknown))}")
        data = dict(data)
        if "heading" in data:
            data["heading"] = tuple(data["heading"])
        return cls(**data)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["heading"] = list(self.heading)
        return d


@dataclass
class Utterance:
    text: str  # speakable text sent to the voice
    role: str
    pause_ms: int  # silence after this utterance
    rate: float = 1.0
    chapter: int = 0
    block: int = 0
    gain_db: float = 0.0  # louder (shouted) or softer (whispered) than ordinary speech


@dataclass
class Plan:
    chapters: list[list[Utterance]] = field(default_factory=list)
    titles: list[str] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    dialogue_style: str = "none"


# ---------------------------------------------------------------- dialogue
def detect_dialogue_style(book: Book, lang: Language) -> str:
    """Which convention marks speech in this book: Spanish-style dashes or quotation marks."""
    dash = quotes = 0
    for ch in book.chapters:
        for b in ch.blocks:
            if b.kind != PARAGRAPH or not b.text:
                continue
            t = b.text.lstrip()
            if t[0] in DASHES or t.startswith("- "):
                dash += 1
            elif t[0] in "\"“«„":
                quotes += 1
    if dash == 0 and quotes == 0:
        return lang.dialogue_style
    return "dash" if dash >= quotes else "quotes"


def split_dash_dialogue(text: str) -> list[tuple[str, str]]:
    """Split a paragraph at dashes into (role, text) parts.

    Spanish (and Portuguese, French, Italian…) typesetting marks speech with a
    leading dash and the narrator's interruptions with paired dashes:

        —No corras tanto, pequeño —dijo su hermano—. Los mozos me han dicho…

    The punctuation that follows the closing dash belongs to the interrupted
    sentence, so it is copied to the speech before the aside; that is what
    makes the voice close (".") or suspend (",") the first part correctly.
    Inside narration, paired dashes enclose a parenthetical aside.
    """
    t = re.sub(r"(?<=\s)-(?=\S)|(?<=\S)-(?=\s)|^-(?=\s?\S)|--", "—", text.strip())
    starts_with_speech = bool(re.match(rf"^[{QUOTE_CHARS}\s]*[{DASHES}]", t))
    pieces = re.split(rf"\s*[{DASHES}]\s*", t)
    if starts_with_speech:
        pieces = pieces[1:]
    if len(pieces) == 1:
        return [("dialogue" if starts_with_speech else "narration", pieces[0])] if pieces[0] else []
    main = "dialogue" if starts_with_speech else "narration"
    parts: list[tuple[str, str]] = []
    for i, p in enumerate(pieces):
        parts.append(("aside" if i % 2 else main, p))
    # move punctuation that follows a closing dash onto the parts before it
    out: list[tuple[str, str]] = []
    for i, (role, p) in enumerate(parts):
        m = re.match(r"^([.,;:]+)\s*", p)
        if m and out:
            punct = m.group(1)[0]
            p = p[m.end():]
            # the aside and the speech it interrupted both take that punctuation
            for k in range(len(out) - 1, max(-1, len(out) - 3), -1):
                r, q = out[k]
                if q and q[-1] not in TERMINAL + ",;:" + CLOSE_Q:
                    out[k] = (r, q + punct)
        out.append((role, p))
    # speech interrupted by an aside without any punctuation is suspended, not closed
    for k in range(len(out) - 1):
        r, q = out[k]
        if q and r != "aside" and out[k + 1][0] == "aside" and q[-1] not in TERMINAL + ",;:" + CLOSE_Q:
            out[k] = (r, q + ",")
    return [(r, q.strip()) for r, q in out if q.strip(" ,.;:")]


def split_quote_dialogue(text: str) -> list[tuple[str, str]]:
    """English-style: text inside quotation marks is speech, the rest narration."""
    parts: list[tuple[str, str]] = []
    pattern = re.compile(r"“([^”]*)”?|\"([^\"]*)\"?|«([^»]*)»?")
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            parts.append(("narration", text[pos:m.start()]))
        inner = next(g for g in m.groups() if g is not None)
        parts.append(("dialogue", inner))
        pos = m.end()
    if pos < len(text):
        parts.append(("narration", text[pos:]))
    if not any(r == "dialogue" for r, _ in parts):
        return [("narration", text)]
    # narration between two speech parts that starts lowercase is an aside ("he said")
    out = []
    for i, (r, q) in enumerate(parts):
        q = q.strip()
        if not q.strip(" ,.;:"):
            if out and q[:1] in ".,;:" and out[-1][1][-1:] not in TERMINAL + ",;:":
                out[-1] = (out[-1][0], out[-1][1] + q[:1])
            continue
        if r == "narration" and out and out[-1][0] == "dialogue" and re.match(rf"^[,.]?\s*[{LOWER}]", q):
            r = "aside"
        out.append((r, q.lstrip(" ,") if r == "aside" else q))
    return out


# ---------------------------------------------------------------- sentences
_SENT_END = re.compile(rf"([{TERMINAL}]+[{CLOSE_Q}\")\]]*)\s+(?=[{QUOTE_CHARS}(\[]*[¿¡{UPPER}0-9{DASHES}])")
_ELLIPSIS_MID = re.compile(rf"(\.\.\.[{CLOSE_Q}\"]?)\s+(?=[{LOWER}])")


def split_sentences(text: str) -> list[str]:
    text = _SENT_END.sub(lambda m: m.group(1) + "\n", text)
    text = _ELLIPSIS_MID.sub(lambda m: m.group(1) + "\n", text)
    return [s.strip() for s in text.split("\n") if s.strip()]


_CLAUSE_PRIORITY = [r";\s+", r":\s+", r",\s+(?=(?:y|e|o|u|pero|mas|sino|que|porque|pues|aunque|mientras|cuando|"
                    r"donde|and|but|or|so|yet|which|who|while|because|although|when|where)\b)", r",\s+"]


def split_long(sentence: str, max_chars: int) -> list[str]:
    """Split an over-long sentence at the clause boundary nearest its middle."""
    if len(sentence) <= max_chars:
        return [sentence]
    mid = len(sentence) / 2
    for pat in _CLAUSE_PRIORITY:
        cands = [m.end() for m in re.finditer(pat, sentence) if 25 < m.end() < len(sentence) - 25]
        if cands:
            cut = min(cands, key=lambda c: abs(c - mid))
            return split_long(sentence[:cut].rstrip(), max_chars) + split_long(sentence[cut:], max_chars)
    return [sentence]


def end_pause(text: str, p: Profile) -> int:
    t = text.rstrip(f"{CLOSE_Q}\")] ")
    if t.endswith("...") or t.endswith("…"):
        pause = p.ellipsis
    elif t.endswith("?"):
        pause = p.question
    elif t.endswith("!"):
        pause = p.exclamation
    elif t.endswith("."):
        pause = p.sentence
    elif t.endswith(";"):
        return p.semicolon
    elif t.endswith(":"):
        return p.colon
    elif t.endswith(","):
        return p.comma
    else:
        return p.comma
    if len(t.split()) <= 3:
        pause = int(pause * p.short_sentence_factor)
    return pause


def speakable(text: str) -> str:
    """Remove marks a voice would read or stumble on, keep those that shape intonation."""
    text = re.sub(rf"[{QUOTE_CHARS}]", "", text)
    text = re.sub(r"(?<![A-Za-z])'|'(?![A-Za-z])", "", text)  # keep apostrophes inside words
    text = re.sub(rf"[{DASHES}]", ", ", text)
    text = re.sub(r"\(\s*", ", ", text)
    text = re.sub(r"\s*\)", ",", text)
    text = re.sub(r"\s*,(\s*,)+", ",", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([,;:])(?=[.!?;:])", "", text)
    text = re.sub(r"^[\s,;:.]+", "", text)
    text = re.sub(r",+$", ",", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


# ---------------------------------------------------------------- planning
class Planner:
    def __init__(self, lang: Language, profile: Profile | None = None, lexicon: dict[str, str] | None = None):
        self.lang = lang
        self.p = profile or Profile()
        self.stats: Counter = Counter()
        self.lexicon = lexicon or {}
        self._lex_re = None
        if self.lexicon:
            alt = "|".join(re.escape(k) for k in sorted(self.lexicon, key=len, reverse=True))
            self._lex_re = re.compile(rf"(?<![{LETTER}])({alt})(?![{LETTER}])", re.I)
            self._lex_lower = {k.lower(): v for k, v in self.lexicon.items()}
        self.style = "none"
        self.delivery = DeliveryReader(lang.code)

    def apply_lexicon(self, text: str) -> str:
        if not self._lex_re:
            return text

        def rep(m: re.Match) -> str:
            self.stats["lexicon replacements"] += 1
            return self._lex_lower[m.group(1).lower()]

        return self._lex_re.sub(rep, text)

    def prepare(self, text: str) -> str:
        return self.lang.normalize(self.apply_lexicon(text), self.stats)

    def plan(self, book: Book) -> Plan:
        style = self.p.dialogue if self.p.dialogue != "auto" else detect_dialogue_style(book, self.lang)
        self.style = style
        plan = Plan(dialogue_style=style)
        for ci, ch in enumerate(book.chapters):
            plan.chapters.append(self.plan_chapter(ch, ci))
            plan.titles.append(ch.title)
        plan.stats = self.stats
        return plan

    def plan_chapter(self, ch: Chapter, ci: int = 0) -> list[Utterance]:
        p = self.p
        out: list[Utterance] = []
        end_notes: list[str] = []

        def add(text: str, role: str, pause: int, rate: float, bi: int, gain: float = 0.0) -> None:
            text = speakable(text)
            if not re.search(rf"[{LETTER}0-9]", text):
                return
            out.append(Utterance(text, role, pause, round(rate, 3), ci, bi, round(gain, 1)))
            self.stats[f"role {role}"] += 1

        def pause_before(ms: int) -> None:
            if out:
                out[-1].pause_ms = max(out[-1].pause_ms, ms)

        prev_kind = None
        prev_dialogue = False
        intro = ""  # the last sentence of a narration paragraph that ends with a colon
        for bi, b in enumerate(ch.blocks):
            if b.kind == SCENE_BREAK:
                pause_before(p.scene_break)
                self.stats["scene breaks"] += 1
                continue
            if b.kind == HEADING:
                if prev_kind not in (None, HEADING):
                    pause_before(p.before_heading)
                lines = heading_phrases(b.text)
                for i, ln in enumerate(lines):
                    spoken = self.prepare(ln)
                    if spoken and spoken[-1] not in TERMINAL + ",;:":
                        spoken += "."  # a heading is a complete phrase: falling intonation
                    add(spoken, "heading", p.line, p.rate_heading, bi)
                pause_before(p.heading[min(max(b.level, 1), 3) - 1])
                self.stats["headings"] += 1
            elif b.kind == VERSE:
                if prev_kind == PARAGRAPH:
                    pause_before(p.quote_block)
                lines = b.text.split("\n")
                if sum(len(ln.split()) <= 2 for ln in lines) * 2 >= len(lines) and len(lines) > 2:
                    # title pages and dedications: lines broken for looks, not for meter
                    lines = heading_phrases(b.text)
                for ln in lines:
                    spoken = self.prepare(ln)
                    add(spoken, "verse", max(p.line, end_pause(spoken, p)), p.rate_verse, bi)
                pause_before(p.quote_block)
            else:
                quote = b.kind == QUOTE
                if quote and prev_kind not in (None, HEADING):
                    pause_before(p.quote_block)
                parts = self.split_roles(b.text) if not quote else [("quote", b.text)]
                is_dialogue = any(r == "dialogue" for r, _ in parts)
                if is_dialogue and prev_dialogue:
                    pause_before(p.dialogue_turn)
                manner = None
                if is_dialogue and p.delivery > 0:
                    manner = self.delivery.manner(intro, *(t for r, t in parts if r in ("aside", "narration")))
                d_rate, d_gain, d_pause = scaled(manner, p.delivery) if manner else (1.0, 0.0, 0)
                if manner:
                    self.stats[f"delivery {manner.name}"] += 1
                    pause_before((out[-1].pause_ms if out else 0) + d_pause)
                for pi, (role, text) in enumerate(parts):
                    rate = {"dialogue": p.rate_dialogue, "aside": p.rate_aside, "quote": p.rate_quote}.get(
                        role, p.rate_narration)
                    gain = 0.0
                    if role == "dialogue":
                        rate, gain = rate * d_rate, d_gain
                    for sent in split_sentences(self.prepare(text)):
                        for chunk in split_long(sent, p.max_chars):
                            add(chunk, role, end_pause(chunk, p), rate, bi, gain)
                    if pi + 1 < len(parts) and parts[pi + 1][0] == "aside" and out:
                        # the narrator cuts in right away: "—No corras tanto —dijo Guy—."
                        out[-1].pause_ms = p.aside
                pause_before(p.quote_block if quote else p.paragraph)
                prev_dialogue = is_dialogue
                intro = ""
                if not is_dialogue and b.text.rstrip().endswith(":"):
                    intro = re.split(r"[.!?…]\s+", b.text.rstrip())[-1]
                if b.kind == PARAGRAPH:
                    self.stats["paragraphs"] += 1
            # footnotes
            if b.notes and p.notes != "skip":
                if p.notes == "end":
                    end_notes.extend(b.notes)
                else:
                    for note in b.notes:
                        self._add_note(note, add, bi)
                    pause_before(p.paragraph)
            prev_kind = b.kind if b.kind != QUOTE else PARAGRAPH
        for note in end_notes:
            self._add_note(note, add, len(ch.blocks))
            pause_before(p.paragraph)
        if out:
            out[-1].pause_ms = max(out[-1].pause_ms, p.chapter_end)
        return out

    def _add_note(self, note: str, add, bi: int) -> None:
        self.stats["notes read"] += 1
        sents = split_sentences(self.prepare(note))
        if sents:
            sents[0] = f"{self.lang.note_label}: {sents[0]}"
        for s in sents:
            for chunk in split_long(s, self.p.max_chars):
                add(chunk, "note", end_pause(chunk, self.p), self.p.rate_note, bi)

    def split_roles(self, text: str) -> list[tuple[str, str]]:
        if self.style == "dash":
            return split_dash_dialogue(text)
        if self.style == "quotes":
            return split_quote_dialogue(text)
        return [("narration", text)]
