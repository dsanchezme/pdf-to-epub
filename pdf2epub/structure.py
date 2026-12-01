"""Turn analysed pages into a reflowable document model: sections made of
headings, paragraphs, verse/quote blocks, scene breaks, images and footnotes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .analyze import SCENE_BREAK_RE, Layout, is_heading_candidate
from .extract import Image, Line, Page


@dataclass
class Block:
    kind: str  # heading | para | lines | scene | image
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    cls: str = ""
    image: Image | None = None
    label: list[Line] = field(default_factory=list)  # e.g. chapter number above a title


@dataclass
class Note:
    id: str
    label: str
    lines: list[Line]
    ref_id: str | None = None


@dataclass
class Section:
    kind: str  # cover | front | body
    blocks: list[Block] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    level: int = 0
    title: str = ""
    page: int = 0


class Builder:
    def __init__(self, pages: list[Page], layout: Layout, config: dict):
        self.pages = pages
        self.layout = layout
        self.config = config
        levels = sorted(set(layout.heading_levels.values())) or [1]
        self.split_level = config.get("split_level") or min(2, max(levels))
        self.sections: list[Section] = []
        self.current: Section | None = None
        self.block: Block | None = None
        self.prev_line: Line | None = None
        self.note_counter = 0
        # marker -> note id, per page
        self.page_markers: dict[int, dict[str, str]] = {}
        self.last_note: Note | None = None

    # ---------------------------------------------------------------- helpers
    def geom(self, ln: Line) -> dict:
        L = self.layout
        l, r = L.l(ln.page), L.r(ln.page)
        w = r - l
        lm, rm = ln.x0 - l, r - ln.x1
        size = ln.size or L.body_size
        at_left = abs(lm) < 3
        at_indent = L.indent > 0 and abs(lm - L.indent) < 3
        at_right = rm < max(6.0, 0.015 * w)
        centered = (not at_left and not at_indent and lm > 0.03 * w and
                    abs(lm - rm) < max(6.0, 0.04 * w))
        right_aligned = at_right and lm > 0.3 * w and not at_indent and not centered
        short = rm > max(2 * size, 0.08 * w)
        return dict(at_left=at_left, at_indent=at_indent, centered=centered,
                    right=right_aligned, short=short, lm=lm, rm=rm, w=w)

    def new_section(self, kind: str, page: int, level: int = 0) -> Section:
        self.close_block()
        sec = Section(kind=kind, page=page, level=level)
        self.sections.append(sec)
        self.current = sec
        return sec

    def close_block(self) -> None:
        self.block = None

    def add_block(self, block: Block) -> Block:
        if self.current is None:
            self.new_section("body", block.lines[0].page if block.lines else 0)
        self.current.blocks.append(block)
        self.block = block
        return block

    # ------------------------------------------------------------------ main
    def build(self) -> list[Section]:
        for p in self.pages:
            if p.kind == "skip" or p.kind == "toc":
                continue
            if p.kind == "cover":
                sec = self.new_section("cover", p.number)
                big = max(p.images, key=lambda i: (i.bbox[2] - i.bbox[0]) * (i.bbox[3] - i.bbox[1]))
                sec.blocks.append(Block("image", image=big, cls="cover"))
                self.close_block()
                continue
            if p.kind == "front":
                self.build_front_page(p)
                continue
            self.build_content_page(p)
        self.finish()
        return self.sections

    def build_front_page(self, p: Page) -> None:
        sec = self.new_section("front", p.number)
        L = self.layout
        prev = None
        items = sorted([("line", ln.y0, ln) for ln in p.lines] +
                       [("img", im.bbox[1], im) for im in p.images], key=lambda t: t[1])
        for kind, _, obj in items:
            if kind == "img":
                sec.blocks.append(Block("image", image=obj))
                self.block = None
                prev = None
                continue
            ln = obj
            ratio = ln.size / L.body_size
            cls = "fm-xl" if ratio >= 1.45 else "fm-l" if ratio >= 1.12 else "fm-s" if ratio < 0.9 else "fm"
            g = self.geom(ln)
            align = "" if g["at_left"] and not g["centered"] else "center"
            cls = f"{cls} {align}".strip()
            gap_ok = prev is not None and (ln.y0 - prev.y1) < 1.0 * ln.size
            if self.block is not None and self.block.cls.replace(" spacer", "") == cls and gap_ok:
                self.block.lines.append(ln)
            else:
                far = prev is not None and (ln.y0 - prev.y1) > 4 * L.body_size
                self.block = Block("lines", [ln], cls=cls + (" spacer" if far else ""))
                sec.blocks.append(self.block)
            prev = ln
        self.close_block()

    def build_content_page(self, p: Page) -> None:
        L = self.layout
        body_lines = [ln for ln in p.lines if ln.role != "footnote"]
        note_lines = [ln for ln in p.lines if ln.role == "footnote"]
        items = sorted([("line", ln.y0, ln) for ln in body_lines] +
                       [("img", im.bbox[1], im) for im in p.images if self._useful_image(im)],
                       key=lambda t: t[1])
        first_on_page = True
        for kind, _, obj in items:
            if kind == "img":
                self.add_block(Block("image", image=obj))
                self.close_block()
                self.prev_line = None
                continue
            self.place_line(obj, first_on_page)
            first_on_page = False
        if note_lines:
            self.collect_notes(p, note_lines)

    def _useful_image(self, im: Image) -> bool:
        w = im.bbox[2] - im.bbox[0]
        h = im.bbox[3] - im.bbox[1]
        return w > 24 and h > 24 and im.width > 16 and im.height > 16

    def line_ended(self, prev: Line, ln: Line) -> bool:
        """Did `prev` end its paragraph? Classic typesetting test: if the first
        word of the next line would have fitted in the space left at the end of
        `prev`, the typesetter broke the line on purpose (works for justified
        and ragged-right text alike)."""
        t = prev.text.rstrip()
        if len(t) >= 2 and t[-1] in "-\u2010\u00ad" and t[-2].isalpha():
            return False
        L = self.layout
        remaining = L.r(prev.page) - prev.x1
        words = ln.text.split()
        if not words:
            return True
        cw = (prev.x1 - prev.x0) / max(1, len(prev.text.strip()))
        need = (len(words[0]) + 1) * cw
        return remaining > need * 1.1 + 1

    def heading_level(self, ln: Line, g: dict) -> int:
        if not is_heading_candidate(ln, self.layout):
            return 0
        level = self.layout.heading_levels.get(ln.style_key())
        if not level:
            return 0
        L = self.layout
        if ln.size < L.body_size * 1.1:
            # body-size bold line: must stand alone (not part of running text)
            prev = self.prev_line
            prev_ended = (prev is None or self.block is None or self.block.kind != "para" or
                          self.geom(prev)["short"] or prev.page != ln.page)
            if g["centered"] or g["right"]:
                return level  # a short bold line set apart by its alignment
            if not prev_ended or not g["short"]:
                return 0
        return level

    def place_line(self, ln: Line, first_on_page: bool) -> None:
        L = self.layout
        g = self.geom(ln)
        text = ln.text.strip()
        prev = self.prev_line
        same_page = prev is not None and prev.page == ln.page
        gap = (ln.baseline - prev.baseline) if same_page else None
        size = ln.size or L.body_size
        big_gap = gap is not None and gap > 1.45 * L.line_gap * max(1.0, size / L.body_size)

        # scene break
        if SCENE_BREAK_RE.match(text) and (g["centered"] or g["lm"] > 2 * max(L.indent, size)) and len(text) <= 20:
            self.add_block(Block("scene", [ln]))
            self.close_block()
            self.prev_line = ln
            return

        level = self.heading_level(ln, g)
        if level:
            if (self.block is not None and self.block.kind == "heading" and self.block.level == level
                    and prev is not None and (not same_page or gap < 3.2 * size)
                    and prev.style_key() == ln.style_key()):
                self.block.lines.append(ln)
            else:
                label = []
                b = self.block
                if (b is not None and b.kind == "para" and len(b.lines) == 1 and prev is b.lines[0]
                        and same_page and CHAPTER_LABEL_RE.match(prev.text.strip())):
                    # "II" / "Capítulo 3" just above the title belongs to the heading
                    self.current.blocks.remove(b)
                    label = b.lines
                if level <= self.split_level:
                    self.new_section("body", ln.page, level)
                self.add_block(Block("heading", [ln], level=level, label=label))
            self.prev_line = ln
            return

        small = size < L.body_size * 0.93
        kind = "quote" if small else "para"
        align = "center" if g["centered"] else "right" if g["right"] else ""

        b = self.block
        cont = False
        if b is not None and prev is not None:
            pg = self.geom(prev)
            if (b.kind == "para" and self._para_kind(b) == "quote" and kind == "para" and not big_gap
                    and same_page and abs(ln.x0 - prev.x0) < 3 and not pg["short"]):
                # body-size tail of a quoted block that keeps the quote's left edge
                cont = True
            elif b.kind == "para" and self._para_kind(b) == kind:
                if align or b.cls.endswith(("center", "right")):
                    # aligned blocks (centered/right): group consecutive aligned lines
                    cont = (align == self._align(b)) and not big_gap and (same_page or first_on_page)
                    if cont and align:
                        b.cls = b.cls if "lines" in b.cls else (b.cls + " lines").strip()
                elif kind == "quote":
                    cont = not big_gap
                elif self._para_kind(b) == "quote":
                    pass
                else:
                    cont = not (g["at_indent"] or big_gap or self.line_ended(prev, ln))
                    if g["lm"] > L.indent + 3 and not g["at_indent"]:
                        cont = cont and abs(ln.x0 - prev.x0) < 3  # indented block keeps its own left
        if cont:
            b.lines.append(ln)
        else:
            cls = kind
            if align:
                cls += f" {align}"
            self.add_block(Block("para", [ln], cls=cls))
        self.prev_line = ln

    @staticmethod
    def _para_kind(b: Block) -> str:
        return b.cls.split()[0] if b.cls else "para"

    @staticmethod
    def _align(b: Block) -> str:
        for a in ("center", "right"):
            if a in b.cls.split():
                return a
        return ""

    # ------------------------------------------------------------------ notes
    def collect_notes(self, p: Page, lines: list[Line]) -> None:
        if self.current is None:
            self.new_section("body", p.number)
        notes: list[Note] = []
        markers = self.page_markers.get(p.number, {})
        for ln in lines:
            first = next((s for s in ln.spans if s.text.strip()), None)
            label = None
            if first is not None:
                m = re.match(r"^\s*[\(\[]?(\d{1,3}|[*†‡§¶]{1,3})[\)\]]?[\.\)]?(?=\s|$)", first.text)
                if m and (first.size < self.layout.body_size * 0.8 or first.superscript or m.group(1) in markers
                          or len(first.text.strip()) == len(m.group(0).strip())):
                    label = m.group(1)
                elif m and not notes:
                    label = m.group(1)
            if label is not None:
                self.note_counter += 1
                nid = markers.get(label) or f"fn{self.note_counter}"
                note = Note(nid, label, [ln], ref_id=("ref-" + nid) if label in markers else None)
                notes.append(note)
            elif notes:
                notes[-1].lines.append(ln)
            elif self.last_note is not None:
                # continuation of a note from the previous page
                self.last_note.lines.append(ln)
        for n in notes:
            self.current.notes.append(n)
        if notes:
            self.last_note = notes[-1]

    def register_marker(self, page: int, label: str) -> str:
        """Called by the renderer when it meets an inline note marker."""
        self.note_counter += 0
        d = self.page_markers.setdefault(page, {})
        if label not in d:
            d[label] = f"fn-p{page + 1}-{re.sub(r'[^0-9A-Za-z]', 'x', label)}"
        return d[label]

    def finish(self) -> None:
        # drop empty sections
        self.sections = [s for s in self.sections if s.blocks or s.notes]
        for s in self.sections:
            for b in s.blocks:
                if b.kind == "heading":
                    s.title = s.title or heading_plain(b)
                    break


def prescan_markers(pages: list[Page], builder: Builder) -> None:
    """Register note markers before building so footnotes can link back."""
    for p in pages:
        for ln in p.lines:
            for i in sorted(ln.marker_spans):
                builder.register_marker(p.number, ln.spans[i].text.strip().strip("()[].)"))


CHAPTER_LABEL_RE = re.compile(
    r"^(?:(?:cap[ií]tulo|chapter|chapitre|cap\.?|parte|part|libro|book|livre|secci[oó]n)\s+)?"
    r"(?:[ivxlcdm]{1,7}|\d{1,3})\.?$", re.IGNORECASE)

_LETTERSPACED = re.compile(r"^(?:\S ){2,}\S$")


def fix_letterspacing(text: str) -> str:
    """'L O S  P A D R E S' -> 'LOS PADRES'."""
    stripped = text.strip()
    if not stripped:
        return text
    tokens = stripped.split()
    singles = sum(1 for t in tokens if len(t) == 1)
    if len(tokens) < 4 or singles < 0.6 * len(tokens):
        return text
    words = re.split(r"\s{2,}", stripped)
    out = []
    for w in words:
        parts = w.split(" ")
        if len(parts) >= 2 and all(len(x) <= 2 for x in parts):
            out.append("".join(parts))
        else:
            out.append(w)
    return " ".join(out)


def heading_plain(b: Block) -> str:
    parts = [fix_letterspacing(ln.text).strip() for ln in b.label + b.lines]
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def build(pages: list[Page], layout: Layout, config: dict) -> tuple[list[Section], Builder]:
    builder = Builder(pages, layout, config)
    prescan_markers(pages, builder)
    return builder.build(), builder
