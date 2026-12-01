"""Low-level extraction: turn a PDF into pages of styled lines and images."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

# PyMuPDF span flags
FLAG_SUPERSCRIPT = 1
FLAG_ITALIC = 2
FLAG_BOLD = 16


@dataclass
class Span:
    text: str
    font: str
    size: float
    flags: int
    x0: float
    y0: float
    x1: float
    y1: float
    baseline: float

    @property
    def bold(self) -> bool:
        f = self.font.lower()
        return bool(self.flags & FLAG_BOLD) or "bold" in f or "black" in f or "heavy" in f

    @property
    def italic(self) -> bool:
        f = self.font.lower()
        return bool(self.flags & FLAG_ITALIC) or "italic" in f or "oblique" in f

    @property
    def superscript(self) -> bool:
        return bool(self.flags & FLAG_SUPERSCRIPT)


@dataclass
class Line:
    page: int
    spans: list[Span]
    x0: float
    y0: float
    x1: float
    y1: float
    # filled in by analysis
    role: str = "body"
    marker_spans: set[int] = field(default_factory=set)

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)

    @property
    def baseline(self) -> float:
        return max(s.baseline for s in self.spans)

    def main_spans(self) -> list[Span]:
        """Spans that carry real text (ignores whitespace and tiny markers)."""
        out = [s for i, s in enumerate(self.spans) if s.text.strip() and i not in self.marker_spans]
        return out or [s for s in self.spans if s.text.strip()] or self.spans

    @property
    def size(self) -> float:
        """Dominant font size of the line, weighted by characters."""
        weights: dict[float, int] = {}
        for s in self.main_spans():
            k = round(s.size, 1)
            weights[k] = weights.get(k, 0) + len(s.text.strip())
        return max(weights, key=weights.get) if weights else 0.0

    @property
    def all_bold(self) -> bool:
        spans = self.main_spans()
        return bool(spans) and all(s.bold for s in spans)

    @property
    def all_italic(self) -> bool:
        spans = self.main_spans()
        return bool(spans) and all(s.italic for s in spans)

    def style_key(self) -> str:
        bold = "B" if self.all_bold else ""
        ital = "I" if self.all_italic else ""
        return f"{self.size:.1f}{bold}{ital}"


@dataclass
class Image:
    page: int
    bbox: tuple[float, float, float, float]
    data: bytes
    ext: str
    width: int
    height: int


@dataclass
class Page:
    number: int  # 0-based
    width: float
    height: float
    lines: list[Line]
    images: list[Image]
    kind: str = "content"  # content | cover | front | toc | skip


_WS = re.compile(r"[ \t ]+")


def extract(pdf_path: str) -> tuple[list[Page], dict]:
    doc = pymupdf.open(pdf_path)
    pages: list[Page] = []
    for pno in range(len(doc)):
        page = doc[pno]
        raw = page.get_text("dict", sort=True)
        lines: list[Line] = []
        images: list[Image] = []
        for block in raw["blocks"]:
            if block["type"] == 1:
                data = block.get("image")
                if not data:
                    continue
                images.append(Image(pno, tuple(block["bbox"]), data, block.get("ext", "png"),
                                    block.get("width", 0), block.get("height", 0)))
                continue
            for ln in block.get("lines", []):
                # ignore rotated text (watermarks, spine text)
                dx, dy = ln.get("dir", (1, 0))
                if abs(dy) > 0.1:
                    continue
                spans = []
                for s in ln["spans"]:
                    t = s["text"].replace("­", "­")
                    if not t:
                        continue
                    x0, y0, x1, y1 = s["bbox"]
                    spans.append(Span(t, s["font"], s["size"], s["flags"], x0, y0, x1, y1, s["origin"][1]))
                if not spans or not "".join(sp.text for sp in spans).strip():
                    continue
                xs0 = min(sp.x0 for sp in spans if sp.text.strip())
                xs1 = max(sp.x1 for sp in spans if sp.text.strip())
                lines.append(Line(pno, spans, xs0, min(sp.y0 for sp in spans), xs1, max(sp.y1 for sp in spans)))
        lines = _merge_same_baseline(lines)
        pages.append(Page(pno, page.rect.width, page.rect.height, lines, images))
    meta = dict(doc.metadata or {})
    doc.close()
    return pages, meta


def _merge_same_baseline(lines: list[Line]) -> list[Line]:
    """PDF producers often split one visual line into several pieces (style
    changes, superscripts, small caps). Re-assemble visual rows: pieces that
    overlap vertically and do not overlap horizontally belong to the same row."""
    if not lines:
        return lines
    rows: list[Line] = []
    for ln in sorted(lines, key=lambda l: (l.y0 + l.y1) / 2):
        target = None
        for row in reversed(rows[-4:]):
            ov = min(row.y1, ln.y1) - max(row.y0, ln.y0)
            h = min(row.y1 - row.y0, ln.y1 - ln.y0) or 1
            if ov >= 0.5 * h and (not _x_overlap(row, ln) or _is_small_piece(row, ln)):
                target = row
                break
        if target is None:
            rows.append(Line(ln.page, list(ln.spans), ln.x0, ln.y0, ln.x1, ln.y1))
            continue
        target.spans.extend(ln.spans)
        target.spans.sort(key=lambda s: s.x0)
        target.x0 = min(target.x0, ln.x0)
        target.x1 = max(target.x1, ln.x1)
        target.y0 = min(target.y0, ln.y0)
        target.y1 = max(target.y1, ln.y1)
    rows.sort(key=lambda l: (round(l.baseline), l.x0))
    return rows


def _is_small_piece(row: Line, ln: Line) -> bool:
    """A superscript/note marker hugging a word: small type, few characters,
    and it starts at the very end of an existing text run or ends at its start."""
    sizes = [s.size for s in row.spans if s.text.strip()]
    first = next((s for s in ln.spans if s.text.strip()), None)
    if not sizes or first is None:
        return False
    if first.size < 0.8 * max(sizes) and len(first.text.strip()) <= 3:
        return first.x0 >= row.x1 - 0.6 * first.size * 3 or first.x1 <= row.x0 + 2
    return False


def _x_overlap(a: Line, b: Line) -> bool:
    for s in b.spans:
        if not s.text.strip():
            continue
        for t in a.spans:
            narrow = min(s.x1 - s.x0, t.x1 - t.x0)
            # glyph boxes of neighbouring pieces often overlap a little; only a
            # substantial overlap means two different rows
            if t.text.strip() and min(s.x1, t.x1) - max(s.x0, t.x0) > max(1.0, 0.5 * narrow):
                return True
    return False
