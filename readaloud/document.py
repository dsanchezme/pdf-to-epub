"""Engine-independent model of a book as it should be *heard*.

Sources (EPUB, PDF) produce this model; the prosody planner turns it into
utterances with pauses and speaking rates; an engine renders those to audio.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Block kinds, in the order of how strongly they separate the flow of speech.
HEADING = "heading"
PARAGRAPH = "paragraph"
QUOTE = "quote"  # block quotes and epigraphs
VERSE = "verse"  # lines kept as lines (poetry, letters)
SCENE_BREAK = "scene_break"
KINDS = {HEADING, PARAGRAPH, QUOTE, VERSE, SCENE_BREAK}


@dataclass
class Block:
    kind: str
    text: str = ""  # whitespace-normalised text; VERSE and HEADING use "\n" between lines
    level: int = 0  # heading level (1 = most important)
    notes: list[str] = field(default_factory=list)  # footnote texts referenced from this block
    emphasis: list[str] = field(default_factory=list)  # emphasised (<em>/<strong>) spans

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown block kind: {self.kind}")


@dataclass
class Chapter:
    title: str
    blocks: list[Block] = field(default_factory=list)
    source: str = ""  # file or page range the chapter came from

    @property
    def words(self) -> int:
        return sum(len(b.text.split()) for b in self.blocks)


@dataclass
class Book:
    title: str
    author: str
    language: str
    chapters: list[Chapter] = field(default_factory=list)

    @property
    def words(self) -> int:
        return sum(c.words for c in self.chapters)


# Words that label a heading line ("PRIMERA PARTE", "CHAPTER 3") in the supported languages.
_LABEL_WORDS = {"parte", "capítulo", "capitulo", "libro", "tomo", "volumen", "acto", "escena", "canto", "lección",
                "part", "chapter", "book", "volume", "act", "scene", "section", "prólogo", "epílogo", "prologue",
                "epilogue", "introducción", "introduction", "apéndice", "appendix"}
_NUMERAL_RE = re.compile(r"^(?:[IVXLCDM]+|\d+)[.:]?$", re.I)


def heading_phrases(text: str) -> list[str]:
    """Group the printed lines of a heading into the phrases a reader would say.

    "PRIMERA PARTE / LOS HERMANOS / MAYORES" → ["PRIMERA PARTE", "LOS HERMANOS MAYORES"]:
    a new phrase starts after a numeral or a label line ("PARTE", "CHAPTER"),
    after a line ending in punctuation, or at a parenthesis; otherwise a line
    break is only the typesetter wrapping a long title.
    """
    phrases: list[str] = []
    for ln in (x.strip() for x in text.split("\n")):
        if not ln:
            continue
        if phrases:
            prev = phrases[-1]
            last_word = re.findall(r"\w+", prev.lower())[-1:] or [""]
            new = (_NUMERAL_RE.match(prev.split()[-1]) or last_word[0] in _LABEL_WORDS or prev[-1] in ".:;!?—)"
                   or ln.startswith("("))
            if not new:
                phrases[-1] = f"{prev} {ln}"
                continue
        phrases.append(ln)
    return phrases


def heading_title(text: str) -> str:
    """One-line display form of a heading: "II. LA MADRE (BEATA ALICE)"."""
    out = ""
    for ph in heading_phrases(text):
        if out:
            out += " " if ph.startswith("(") or out[-1] in ".:;!?—" else ". "
        out += ph
    return out
