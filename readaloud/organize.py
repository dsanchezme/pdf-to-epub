"""Decide how an audiobook is divided into files and folders.

A whole book in one file is hard to navigate, and one file per EPUB chapter
is not much better: some "chapters" are a dedication of twenty words, others
last three hours. This module measures the planned audio and builds a
layout that a phone's music or audiobook player handles well:

* **Folders for parts.** When the book groups chapters into parts ("PRIMERA
  PARTE", "Book One"), each part gets its own folder. Without parts the
  layout stays flat.
* **Long chapters are split** into files close to a target length, cutting
  at the best boundary available near each target point: a section heading
  first, then a scene break, then a paragraph end. A cut never falls inside
  a paragraph.
* **Tiny pieces are merged** with their neighbours (title page, dedication,
  acknowledgements), so the listener does not skip through ten-second files.

Every file name starts with a running number, so any player sorts them in
reading order. The layout is also written as an M3U playlist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .document import HEADING, SCENE_BREAK, Book, heading_title
from .lang import roman_to_int
from .prosody import Plan, Utterance

CHARS_PER_SECOND = 14.0


@dataclass
class Layout:
    max_minutes: float = 40.0  # files longer than this are split
    min_minutes: float = 3.0  # files shorter than this are merged with a neighbour
    folders: str = "auto"  # "auto" (folders for parts when the book has them), "parts" or "none"


@dataclass
class Track:
    title: str
    folder: str  # "" for the top level
    chapters: list[int]
    utterances: list[Utterance] = field(default_factory=list)
    piece: int = 0  # 1-based piece number when a chapter is split
    pieces: int = 0
    number: int = 0  # running number across the book
    filename: str = ""

    @property
    def seconds(self) -> float:
        return sum(estimate(u) for u in self.utterances)


def estimate(u: Utterance) -> float:
    return len(u.text) / (CHARS_PER_SECOND * u.rate) + u.pause_ms / 1000


def safe_name(s: str, limit: int = 60) -> str:
    s = re.sub(r"[\\/:*?\"<>|\n\r\t]+", " ", s).strip(" .")
    s = re.sub(r"\s{2,}", " ", s)
    return (s[:limit].rsplit(" ", 1)[0] if len(s) > limit else s) or "track"


def _display(s: str) -> str:
    """Headings set in capitals read better in file names in sentence case ("II. La madre (Beata Alice)")."""
    letters = [c for c in s if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) / len(letters) <= 0.8:
        return s

    def word(m: re.Match) -> str:
        w = m.group(0)
        return w if roman_to_int(w) else w.lower()

    s = re.sub(r"\w+", word, s)
    # capital letter at the start, after a period, and inside parentheses
    return re.sub(r"(^|[.(—]\s*|\(\s*)(\w)", lambda m: m.group(1) + m.group(2).upper(), s)


# ---------------------------------------------------------------- parts
def find_parts(book: Book) -> list[str | None]:
    """For each chapter, the title of the part that begins with it (or None).

    A part starts where a chapter opens with two or more headings of
    different levels and the first one is the higher level (for instance an
    h1 "PRIMERA PARTE" folded in front of an h2 chapter title), or where a
    chapter consists only of a heading whose level is above the book's usual
    chapter-heading level.
    """
    first_levels = []
    for ch in book.chapters:
        heads = [b for b in ch.blocks[:3] if b.kind == HEADING]
        first_levels.append([h.level for h in heads])
    chapter_levels = [lv[-1] for lv in first_levels if lv]
    if not chapter_levels:
        return [None] * len(book.chapters)
    usual = max(set(chapter_levels), key=chapter_levels.count)
    out: list[str | None] = []
    for ch, levels in zip(book.chapters, first_levels):
        heads = [b for b in ch.blocks if b.kind == HEADING][: len(levels)]
        if len(levels) >= 2 and levels[0] < levels[1] and levels[0] < usual + 1:
            out.append(heading_title(heads[0].text))
        else:
            out.append(None)
    return out if sum(p is not None for p in out) >= 2 else [None] * len(book.chapters)


# ---------------------------------------------------------------- splitting
def _cut_points(book: Book, ci: int, utts: list[Utterance]) -> dict[int, int]:
    """Utterance index → strength of a cut *before* it (3 heading, 2 scene break, 1 paragraph)."""
    blocks = book.chapters[ci].blocks
    scene_before = set()
    for bi, b in enumerate(blocks):
        if b.kind == SCENE_BREAK:
            nxt = next((k for k in range(bi + 1, len(blocks)) if blocks[k].kind != SCENE_BREAK), None)
            if nxt is not None:
                scene_before.add(nxt)
    points: dict[int, int] = {}
    for i in range(1, len(utts)):
        prev, cur = utts[i - 1], utts[i]
        if cur.block == prev.block:
            continue
        b = blocks[cur.block] if cur.block < len(blocks) else None
        if b is not None and b.kind == HEADING:
            points[i] = 3
        elif cur.block in scene_before:
            points[i] = 2
        else:
            points[i] = 1
    return points


def split_chapter(book: Book, ci: int, utts: list[Utterance], max_seconds: float) -> list[list[Utterance]]:
    """Split a long chapter into pieces of at most ``max_seconds``.

    The cut points are chosen together (dynamic programming), minimising
    a cost that prefers strong boundaries (section heading, then scene
    break, then paragraph end) and pieces close to three quarters of the
    maximum length, so the pieces follow the book's own sections whenever
    the sections allow it.
    """
    total = sum(estimate(u) for u in utts)
    if total <= max_seconds or len(utts) < 2:
        return [utts]
    points = _cut_points(book, ci, utts)
    starts = [0.0]
    for u in utts:
        starts.append(starts[-1] + estimate(u))
    cands = [0] + sorted(points) + [len(utts)]
    penalty = {3: 0.0, 2: 0.3, 1: 1.5}
    ideal = 0.75 * max_seconds
    inf = float("inf")
    best = [inf] * len(cands)
    back = [0] * len(cands)
    best[0] = 0.0
    for b in range(1, len(cands)):
        end = cands[b]
        bp = 0.0 if end == len(utts) else penalty[points[end]]
        for a in range(b - 1, -1, -1):
            length = starts[end] - starts[cands[a]]
            if length > max_seconds:
                if a < b - 1:
                    break  # earlier starts only make the piece longer
                over = 100.0 + length / max_seconds  # a single paragraph longer than the limit
            else:
                over = 0.0
            cost = best[a] + 1.0 + bp + 2.0 * ((length - ideal) / ideal) ** 2 + over
            if cost < best[b]:
                best[b], back[b] = cost, a
    bounds = [len(cands) - 1]
    while bounds[-1] != 0:
        bounds.append(back[bounds[-1]])
    idx = [cands[k] for k in reversed(bounds)]
    return [utts[a:b] for a, b in zip(idx, idx[1:]) if b > a]


# ---------------------------------------------------------------- layout
def organize(book: Book, plan: Plan, layout: Layout | None = None,
             chapters: list[int] | None = None) -> list[Track]:
    layout = layout or Layout()
    parts = find_parts(book) if layout.folders != "none" else [None] * len(book.chapters)
    use_folders = layout.folders == "parts" or (layout.folders == "auto" and any(parts))
    sel = set(chapters if chapters is not None else range(len(plan.chapters)))

    tracks: list[Track] = []
    folder = ""
    part_no = 0
    for ci, utts in enumerate(plan.chapters):
        if parts[ci]:
            part_no += 1
            folder = f"{part_no:02d} - {safe_name(_display(parts[ci]), 50)}"
        if ci not in sel or not utts:
            continue
        title = _chapter_title(plan.titles[ci], parts[ci])
        pieces = split_chapter(book, ci, utts, layout.max_minutes * 60)
        for k, piece in enumerate(pieces, 1):
            tracks.append(Track(title, folder if use_folders else "", [ci], piece,
                                k if len(pieces) > 1 else 0, len(pieces) if len(pieces) > 1 else 0))
    if use_folders and tracks and tracks[0].folder == "":
        for t in tracks:
            if t.folder:
                break
            t.folder = "00 - " + safe_name(_display(book.title), 50)
    tracks = _merge_short(tracks, layout.min_minutes * 60, layout.max_minutes * 60)
    for t in tracks:
        if 0 in t.chapters and len(t.chapters) > 1:
            t.title = book.title  # title page + dedication + … become the book's opening track
    width = max(2, len(str(len(tracks))))
    for n, t in enumerate(tracks, 1):
        t.number = n
        label = _display(t.title) + (f" ({t.piece}-{t.pieces})" if t.pieces else "")
        t.filename = f"{n:0{width}d} - {safe_name(label, 70)}"
    return tracks


def _chapter_title(title: str, part: str | None) -> str:
    if part and title.startswith(part.replace("\n", " ")):
        rest = title[len(part):].lstrip(" —")
        return rest or title
    return title


def _merge_short(tracks: list[Track], min_s: float, max_s: float) -> list[Track]:
    """Merge whole short chapters into the next (or previous) chapter in the same folder."""
    out: list[Track] = []
    pending: Track | None = None
    for t in tracks:
        if pending is not None:
            if pending.folder == t.folder and not t.pieces and pending.seconds + t.seconds <= max_s:
                t = Track(pending.title, t.folder, pending.chapters + t.chapters,
                          pending.utterances + t.utterances)
            else:
                out.append(pending)
            pending = None
        if not t.pieces and t.seconds < min_s:
            pending = t
            continue
        out.append(t)
    if pending is not None:
        last = out[-1] if out else None
        if last and last.folder == pending.folder and not last.pieces and last.seconds + pending.seconds <= max_s:
            last.chapters += pending.chapters
            last.utterances += pending.utterances
        else:
            out.append(pending)
    return out


def playlist(tracks: list[Track], ext: str) -> str:
    lines = ["#EXTM3U"]
    for t in tracks:
        path = f"{t.folder}/{t.filename}.{ext}" if t.folder else f"{t.filename}.{ext}"
        lines += [f"#EXTINF:{int(t.seconds)},{_display(t.title)}", path]
    return "\n".join(lines) + "\n"
