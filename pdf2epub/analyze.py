"""Document-level analysis: typical body style, margins, running headers/footers,
special pages (cover, table of contents, front matter) and footnote areas."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .extract import Line, Page

PAGE_NUM_RE = re.compile(
    r"^\s*(?:[-–—|·•]\s*)?(?:p[áa]g(?:ina)?\.?\s*|page\s*)?"
    r"(?:\d{1,4}|[ivxlcdm]{1,7})(?:\s*(?:/|de|of)\s*\d{1,4})?(?:\s*[-–—|·•])?\s*$",
    re.IGNORECASE,
)
TOC_LINE_RE = re.compile(r"(?:\.{3,}|…{2,}|(?:\.\s){3,}|_{4,})\s*[\divxlcdm]+\s*$", re.IGNORECASE)
SCENE_BREAK_RE = re.compile(r"^[\s*·•~#◆◇❖⁂§✻✼❦○●\-–—=]{1,20}$")
NOTE_MARK_RE = re.compile(r"^\s*[\(\[]?(\d{1,3}|[*†‡§¶]{1,3}|[a-z])[\)\]]?[\.\)]?\s*$")


@dataclass
class Layout:
    body_size: float
    body_font: str
    left: dict[int, float]  # by page parity
    right: dict[int, float]
    indent: float
    line_gap: float
    page_width: float
    page_height: float
    heading_levels: dict[str, int] = field(default_factory=dict)
    removed_furniture: Counter = field(default_factory=Counter)

    def l(self, page: int) -> float:
        return self.left[page % 2]

    def r(self, page: int) -> float:
        return self.right[page % 2]

    @property
    def text_width(self) -> float:
        return self.right[0] - self.left[0]


ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def roman_to_int(s: str) -> int | None:
    s = s.lower()
    if not s or any(c not in ROMAN for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = ROMAN[c]
        total += -v if i + 1 < len(s) and ROMAN[s[i + 1]] > v else v
    return total


def page_number_value(text: str) -> int | None:
    text = text.strip()
    if not PAGE_NUM_RE.match(text):
        return None
    m = re.search(r"\d{1,4}", text)
    if m:
        return int(m.group())
    m = re.search(r"[ivxlcdm]{1,7}", text, re.IGNORECASE)
    return roman_to_int(m.group()) if m else None


def _mode(values, default=0.0):
    c = Counter(values)
    return c.most_common(1)[0][0] if c else default


def _norm_furniture(text: str) -> str:
    t = re.sub(r"\d+", "#", text.lower())
    t = re.sub(r"\b[ivxlcdm]+\b", "#", t)
    return re.sub(r"\s+", " ", t).strip()


def analyze(pages: list[Page], config: dict) -> Layout:
    # --- body style -------------------------------------------------------
    size_chars: Counter = Counter()
    font_chars: Counter = Counter()
    for p in pages:
        for ln in p.lines:
            for s in ln.spans:
                n = len(s.text.strip())
                size_chars[round(s.size, 1)] += n
                font_chars[s.font] += n
    body_size = config.get("body_size") or (size_chars.most_common(1)[0][0] if size_chars else 10.0)
    body_font = font_chars.most_common(1)[0][0] if font_chars else ""

    width = _mode([round(p.width) for p in pages], 595)
    height = _mode([round(p.height) for p in pages], 842)

    def is_body(ln: Line) -> bool:
        return abs(ln.size - body_size) < 0.6

    # --- margins ------------------------------------------------------------
    left: dict[int, float] = {}
    right: dict[int, float] = {}
    for parity in (0, 1):
        xs0 = [round(ln.x0) for p in pages if p.number % 2 == parity for ln in p.lines if is_body(ln)]
        xs1 = [round(ln.x1) for p in pages if p.number % 2 == parity for ln in p.lines if is_body(ln)]
        if not xs0:
            xs0 = [round(ln.x0) for p in pages for ln in p.lines if is_body(ln)] or [width * 0.1]
            xs1 = [round(ln.x1) for p in pages for ln in p.lines if is_body(ln)] or [width * 0.9]
        left[parity] = float(_mode(xs0))
        xs1.sort()
        # right margin: mode of the upper part (justified lines all end there)
        top = xs1[int(len(xs1) * 0.5):]
        right[parity] = float(max(_mode(top), xs1[int(len(xs1) * 0.9)] if len(xs1) > 10 else xs1[-1]))

    # --- paragraph indent and line spacing -----------------------------------
    indents = []
    gaps = []
    for p in pages:
        prev = None
        for ln in p.lines:
            if not is_body(ln):
                prev = None
                continue
            d = ln.x0 - left[p.number % 2]
            if 2 < d < width * 0.25:
                indents.append(round(d))
            if prev is not None:
                g = ln.baseline - prev.baseline
                if 0 < g < 3 * body_size:
                    gaps.append(round(g, 1))
            prev = ln
    indent = float(config.get("indent") or _mode(indents, 0))
    line_gap = float(_mode(gaps, body_size * 1.2))

    layout = Layout(body_size, body_font, left, right, indent, line_gap, width, height)

    _remove_furniture(pages, layout, config)
    _classify_pages(pages, layout, config)
    _mark_footnotes(pages, layout)
    _find_heading_styles(pages, layout, config)
    return layout


# --------------------------------------------------------------------------------
def _remove_furniture(pages: list[Page], layout: Layout, config: dict) -> None:
    """Remove running headers, footers and page numbers."""
    band = 0.12
    candidates: Counter = Counter()
    for p in pages:
        for ln in p.lines[:2] + p.lines[-2:]:
            if ln.y1 < p.height * band or ln.y0 > p.height * (1 - band):
                candidates[_norm_furniture(ln.text)] += 1
    threshold = max(3, int(len(pages) * 0.15))
    repeated = {t for t, n in candidates.items() if n >= threshold and t}
    extra = [re.compile(r) for r in config.get("remove_patterns", [])]

    # Printed page numbers keep a constant offset from the PDF page index.
    # Learn that offset so a lone number that is part of the content (a year on
    # the title page, a list item) is not mistaken for a page number.
    offsets: Counter = Counter()
    for p in pages:
        for ln in p.lines[:2] + p.lines[-2:]:
            v = page_number_value(ln.text)
            if v is not None:
                offsets[v - p.number] += 1
    good_offsets = {o for o, n in offsets.items() if n >= max(2, 0.05 * len(pages))}

    for p in pages:
        keep = []
        n = len(p.lines)
        for i, ln in enumerate(p.lines):
            text = ln.text.strip()
            edge = i < 2 or i >= n - 2
            in_band = ln.y1 < p.height * band or ln.y0 > p.height * (1 - band)
            drop = False
            if edge and in_band:
                v = page_number_value(text)
                if v is not None:
                    # must follow the document's numbering (a year on the title page or
                    # a chapter number "II" above a title is content, not a folio)
                    drop = not good_offsets or any(abs(v - p.number - o) <= 1 for o in good_offsets)
                elif _norm_furniture(text) in repeated:
                    drop = True
            if any(r.search(text) for r in extra):
                drop = True
            if drop:
                layout.removed_furniture[_norm_furniture(text)] += 1
            else:
                keep.append(ln)
        p.lines = keep


def _classify_pages(pages: list[Page], layout: Layout, config: dict) -> None:
    skip = set(config.get("skip_pages", []))
    toc_pages = config.get("toc_pages")
    front_pages = config.get("front_pages")

    for p in pages:
        if p.number in skip:
            p.kind = "skip"
            continue
        area = p.width * p.height
        big_img = any((i.bbox[2] - i.bbox[0]) * (i.bbox[3] - i.bbox[1]) > 0.6 * area for i in p.images)
        chars = sum(len(ln.text.strip()) for ln in p.lines)
        if p.number == 0 and big_img and chars < 200:
            p.kind = "cover"
            continue
        if toc_pages is not None:
            if p.number in toc_pages:
                p.kind = "toc"
                continue
        else:
            toc_like = sum(1 for ln in p.lines if TOC_LINE_RE.search(ln.text.strip()))
            if toc_like >= 3 and toc_like >= 0.3 * len(p.lines):
                p.kind = "toc"
                continue

    # Continuation pages of a detected TOC (e.g. entries without dot leaders)
    for i, p in enumerate(pages):
        if p.kind == "toc" and i + 1 < len(pages) and toc_pages is None:
            q = pages[i + 1]
            ending_num = sum(1 for ln in q.lines if re.search(r"\s\d{1,4}\s*$", ln.text))
            if q.kind == "content" and q.lines and ending_num >= 0.6 * len(q.lines):
                q.kind = "toc"

    if front_pages is not None:
        for p in pages:
            if p.number in front_pages and p.kind == "content":
                p.kind = "front"
        return

    # Front matter: pages before the first page with running body text.
    for p in pages:
        if p.kind != "content":
            continue
        if _is_running_text_page(p, layout):
            break
        p.kind = "front"


def _is_running_text_page(p: Page, layout: Layout) -> bool:
    l, r = layout.l(p.number), layout.r(p.number)
    full = 0
    for ln in p.lines:
        if abs(ln.size - layout.body_size) < 0.6 and abs(ln.x0 - l) < 3 and ln.x1 > r - 0.15 * (r - l):
            full += 1
    return full >= 3


def _mark_footnotes(pages: list[Page], layout: Layout) -> None:
    """Detect footnote areas at the bottom of each page and inline note markers."""
    bs = layout.body_size
    for p in pages:
        if p.kind not in ("content",):
            continue
        # inline markers: small and raised spans that look like note references
        for ln in p.lines:
            base = max((s.baseline for s in ln.spans if s.size >= bs * 0.85), default=ln.baseline)
            for i, s in enumerate(ln.spans):
                if i == 0:
                    continue
                small = s.size < bs * 0.8
                raised = s.baseline < base - s.size * 0.2
                if (s.superscript or (small and raised)) and NOTE_MARK_RE.match(s.text):
                    ln.marker_spans.add(i)
        # footnote area: from the last line that starts with a marker followed by
        # smaller text, to the bottom of the page
        lines = p.lines
        start = None
        for i in range(len(lines) - 1, -1, -1):
            ln = lines[i]
            if ln.size >= bs * 0.97:
                break
            first = next((s for s in ln.spans if s.text.strip()), None)
            if first is None:
                continue
            m = re.match(r"^\s*([\(\[]?(?:\d{1,3}|[*†‡§¶]{1,3})[\)\]]?[\.\)]?)(\s|$)", first.text)
            first_small = first.size < bs * 0.8 or first.superscript
            if (first_small and NOTE_MARK_RE.match(first.text)) or m:
                start = i
        if start is not None and start > 0:
            # require a visual separation from the body text above
            above = lines[start - 1]
            if lines[start].y0 - above.y1 > 0.2 * bs or lines[start].size < bs * 0.97:
                for ln in lines[start:]:
                    ln.role = "footnote"


def _find_heading_styles(pages: list[Page], layout: Layout, config: dict) -> None:
    """Rank the styles used for heading lines and map them to heading levels."""
    if config.get("heading_styles"):
        layout.heading_levels = {k: int(v) for k, v in config["heading_styles"].items()}
        return
    bs = layout.body_size
    total_chars = 0
    style_chars: Counter = Counter()
    style_lines: Counter = Counter()
    for p in pages:
        if p.kind != "content":
            continue
        for i, ln in enumerate(p.lines):
            if ln.role == "footnote":
                continue
            n = len(ln.text.strip())
            total_chars += n
            if is_heading_candidate(ln, layout):
                style_chars[ln.style_key()] += n
                style_lines[ln.style_key()] += 1
    styles = []
    for key, n in style_chars.items():
        if n > 0.06 * total_chars:
            continue  # too common to be a heading style
        size = float(re.match(r"[\d.]+", key).group())
        bold = "B" in key
        styles.append((-size, not bold, key))
    styles.sort()
    levels: dict[str, int] = {}
    level = 0
    last_size = None
    for neg_size, not_bold, key in styles:
        size = -neg_size
        # body-size headings must be bold (italic-only body lines are emphasis, not headings)
        if size < bs * 1.1 and "B" not in key:
            continue
        level += 1
        levels[key] = min(level, 6)
        last_size = size
    layout.heading_levels = levels


def is_heading_candidate(ln: Line, layout: Layout) -> bool:
    text = ln.text.strip()
    if not text or len(text) > 160:
        return False
    if SCENE_BREAK_RE.match(text):
        return False
    if ln.size >= layout.body_size * 1.1:
        return True
    if abs(ln.size - layout.body_size) < 0.6 and ln.all_bold and len(text) < 120:
        return True
    return False
