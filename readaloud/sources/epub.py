"""Read an EPUB (2 or 3) into the listening model.

The reader follows the spine, so the order is the publisher's reading order.
It uses the markup's semantics, not its looks: headings, block quotes,
epigraphs, verse, scene breaks and footnotes each get their own block kind.
Navigation documents, printed tables of contents and pages without text
(covers, image plates) are skipped; title pages that contain only headings
(e.g. "PART ONE") are folded into the chapter that follows them.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from ..document import HEADING, PARAGRAPH, QUOTE, SCENE_BREAK, VERSE, Block, Book, Chapter, heading_title

SCENE_RE = re.compile(r"^[\s*·•⁂~#◇◆○●§_\-–—]+$")
INVISIBLE_RE = re.compile("[­​‌‍⁠﻿]")
SPACE_RE = re.compile(r"[ \t\r\f\v  -   　]+")

BLOCK_TAGS = {"p", "div", "section", "article", "blockquote", "li", "ul", "ol", "dl", "dt", "dd",
              "h1", "h2", "h3", "h4", "h5", "h6", "pre", "figure", "figcaption", "table", "tr",
              "td", "th", "header", "footer", "main", "body", "hr", "aside", "nav"}
SKIP_TAGS = {"script", "style", "head", "title", "svg", "math", "rt", "rp", "audio", "video", "object"}
VOID_TAGS = {"br", "hr", "img", "meta", "link", "input", "col", "area", "base", "wbr", "source"}
EMPHASIS_TAGS = {"em", "i", "strong", "b", "cite"}
NOTE_TYPES = {"footnote", "endnote", "rearnote", "note", "footnotes", "endnotes", "rearnotes"}
NOTE_ROLES = {"doc-footnote", "doc-endnote", "doc-endnotes"}


def clean_text(s: str) -> str:
    s = INVISIBLE_RE.sub("", s)
    lines = [SPACE_RE.sub(" ", ln).strip() for ln in s.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _types(attrs: dict) -> set[str]:
    return set((attrs.get("epub:type") or "").split()) | set((attrs.get("role") or "").split())


def _classes(attrs: dict) -> set[str]:
    return set((attrs.get("class") or "").lower().split())


@dataclass
class _Frame:
    tag: str
    attrs: dict
    skip: bool = False
    note_id: str | None = None  # this element is a footnote body
    noteref: bool = False


@dataclass
class ParsedDoc:
    blocks: list[Block] = field(default_factory=list)
    notes: dict[str, str] = field(default_factory=dict)
    link_chars: int = 0
    text_chars: int = 0
    links: int = 0
    lang: str = ""


class _XHTMLReader(HTMLParser):
    """Turns one XHTML document into blocks (lenient: works on tag soup too)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.doc = ParsedDoc()
        self.stack: list[_Frame] = []
        self.buf: list[str] = []
        self.emph: list[str] = []
        self.refs: list[str] = []
        self.note_buf: dict[str, list[str]] = {}
        self.has_br = False

    # ---- context helpers
    def _in(self, pred) -> bool:
        return any(pred(f) for f in self.stack)

    def _skipping(self) -> bool:
        return any(f.skip for f in self.stack)

    def _note(self) -> str | None:
        for f in reversed(self.stack):
            if f.note_id:
                return f.note_id
        return None

    def _kind(self) -> tuple[str, int]:
        for f in reversed(self.stack):
            if re.fullmatch(r"h[1-6]", f.tag):
                return HEADING, int(f.tag[1])
        cls = set().union(*(_classes(f.attrs) for f in self.stack)) if self.stack else set()
        types = set().union(*(_types(f.attrs) for f in self.stack)) if self.stack else set()
        if cls & {"verse", "poem", "poetry", "stanza", "lyrics"}:
            return VERSE, 0
        if self._in(lambda f: f.tag == "blockquote") or cls & {"epigraph", "quote", "blockquote", "citation"} \
                or "epigraph" in types:
            return QUOTE, 0
        if cls & {"scene", "scene-break", "scenebreak", "section-break", "asterism", "dinkus"}:
            return SCENE_BREAK, 0
        return PARAGRAPH, 0

    # ---- flushing
    def _flush(self) -> None:
        raw = "".join(self.buf)
        self.buf = []
        emph, self.emph = self.emph, []
        refs, self.refs = self.refs, []
        had_br, self.has_br = self.has_br, False
        text = clean_text(raw)
        if not text:
            if refs and self.doc.blocks:
                self.doc.blocks[-1].notes.extend(refs)
            return
        kind, level = self._kind()
        if kind == SCENE_BREAK or (kind != HEADING and SCENE_RE.match(text) and len(text) <= 12):
            self.doc.blocks.append(Block(SCENE_BREAK))
            return
        if kind in (PARAGRAPH, QUOTE) and "\n" in text:
            lines = text.split("\n")
            if had_br and len(lines) >= 2 and sum(map(len, lines)) / len(lines) < 48:
                kind = VERSE
            else:
                text = " ".join(lines)
        b = Block(kind, text, level=level, notes=list(refs),
                  emphasis=[e for e in (clean_text(x) for x in emph) if e])
        self.doc.blocks.append(b)

    # ---- parser callbacks
    def handle_starttag(self, tag: str, attrs_list) -> None:
        attrs = {k: (v or "") for k, v in attrs_list}
        tag = tag.lower()
        if tag == "html" and attrs.get("xml:lang", attrs.get("lang")):
            self.doc.lang = attrs.get("xml:lang") or attrs.get("lang")
        if tag in VOID_TAGS:
            self.handle_startendtag(tag, attrs_list)
            return
        types = _types(attrs)
        frame = _Frame(tag, attrs)
        note_container = bool(types & NOTE_TYPES or types & NOTE_ROLES)
        if tag in SKIP_TAGS or (tag == "nav") or "pagebreak" in types or "doc-pagebreak" in types:
            frame.skip = True
        elif note_container:
            if self._note() is None and not self._skipping():
                self._flush()
            frame.note_id = attrs.get("id") or self._note() or "_notes"
            self.note_buf.setdefault(frame.note_id, [])
        elif tag == "a" and self._is_backlink(attrs, types):
            frame.skip = True
        elif tag == "a" and self._is_noteref(attrs, types):
            frame.noteref = True
            frame.skip = True
            href = attrs.get("href", "")
            if "#" in href:
                self.refs.append(unquote(href.split("#", 1)[1]))
        elif tag in BLOCK_TAGS and not self._skipping() and self._note() is None:
            self._flush()
        if tag in EMPHASIS_TAGS:
            frame.attrs = dict(attrs, _emph_start=str(len("".join(self.buf))))
        if tag == "a" and not frame.skip and attrs.get("href"):
            self.doc.links += 1
            frame.attrs = dict(frame.attrs, _link_start=str(len("".join(self.buf))))
        self.stack.append(frame)

    def handle_startendtag(self, tag, attrs_list) -> None:
        tag = tag.lower()
        if self._skipping():
            return
        if tag == "br":
            target = self.note_buf[self._note()] if self._note() else self.buf
            target.append("\n")
            self.has_br = True
        elif tag == "hr" and self._note() is None:
            self._flush()
            if self.doc.blocks and self.doc.blocks[-1].kind != SCENE_BREAK:
                self.doc.blocks.append(Block(SCENE_BREAK))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in VOID_TAGS:
            return
        # pop to the matching frame (tolerates unclosed inline tags)
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i].tag == tag), None)
        if idx is None:
            return
        frame = self.stack[idx]
        outer_skip = any(f.skip for f in self.stack[:idx])
        if frame.skip or outer_skip:
            del self.stack[idx:]
            return
        if "_emph_start" in frame.attrs and not self._note():
            start = int(frame.attrs["_emph_start"])
            self.emph.append("".join(self.buf)[start:])
        if "_link_start" in frame.attrs:
            self.doc.link_chars += len("".join(self.buf)[int(frame.attrs["_link_start"]):].strip())
        if tag in BLOCK_TAGS and self._note() is None:
            del self.stack[idx + 1:]
            self._flush()  # flush while the element is still on the stack, so its kind is known
        del self.stack[idx:]
        if frame.note_id and self._note() != frame.note_id:
            self.doc.notes[frame.note_id] = clean_text(" ".join(
                clean_text("".join(self.note_buf.pop(frame.note_id, []))).split("\n")))

    def handle_data(self, data: str) -> None:
        if self._skipping():
            return
        nid = self._note()
        if nid:
            self.note_buf[nid].append(data)
            return
        self.doc.text_chars += len(data.strip())
        self.buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()

    @staticmethod
    def _is_noteref(attrs: dict, types: set[str]) -> bool:
        if types & {"noteref", "doc-noteref"} or "noteref" in _classes(attrs):
            return True
        return False

    @staticmethod
    def _is_backlink(attrs: dict, types: set[str]) -> bool:
        return bool(types & {"backlink", "doc-backlink"} or _classes(attrs) & {"back", "backlink"})


def parse_xhtml(markup: str) -> ParsedDoc:
    p = _XHTMLReader()
    p.feed(markup)
    p.close()
    # A note reference rendered as a bare superscript number would otherwise be read aloud.
    return p.doc


# ------------------------------------------------------------------ package level
OPF_NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}


def _opf_path(z: zipfile.ZipFile) -> str:
    root = ET.fromstring(z.read("META-INF/container.xml"))
    for el in root.iter():
        if el.tag.endswith("rootfile") and el.get("full-path"):
            return el.get("full-path")
    raise ValueError("EPUB has no rootfile in META-INF/container.xml")


def _is_toc(doc: ParsedDoc) -> bool:
    return doc.links >= 5 and doc.text_chars > 0 and doc.link_chars / doc.text_chars > 0.5


def _split_by_headings(blocks: list[Block]) -> list[list[Block]]:
    """Split a document holding several chapters at its top heading level."""
    levels = [b.level for b in blocks if b.kind == HEADING]
    if not levels:
        return [blocks]
    top = min(levels)
    starts = [i for i, b in enumerate(blocks) if b.kind == HEADING and b.level == top]
    # consecutive top headings (title + subtitle) stay together
    starts = [s for k, s in enumerate(starts) if k == 0 or s - starts[k - 1] > 1]
    if len(starts) < 2:
        return [blocks]
    parts = [blocks[: starts[1]]] + [blocks[a:b] for a, b in zip(starts[1:], starts[2:] + [len(blocks)])]
    return [p for p in parts if p]


def read_epub(path: str) -> Book:
    with zipfile.ZipFile(path) as z:
        opf_name = _opf_path(z)
        base = posixpath.dirname(opf_name)
        opf = ET.fromstring(z.read(opf_name))

        def meta(tag: str) -> str:
            el = opf.find(f".//dc:{tag}", OPF_NS)
            return (el.text or "").strip() if el is not None and el.text else ""

        manifest = {}
        for it in opf.iterfind(".//opf:manifest/opf:item", OPF_NS):
            manifest[it.get("id")] = (posixpath.normpath(posixpath.join(base, unquote(it.get("href", "")))),
                                      it.get("media-type", ""), it.get("properties", ""))
        spine = [ir.get("idref") for ir in opf.iterfind(".//opf:spine/opf:itemref", OPF_NS)
                 if ir.get("linear", "yes") != "no"]

        docs: list[tuple[str, ParsedDoc]] = []
        notes: dict[str, str] = {}
        lang = meta("language")
        for idref in spine:
            if idref not in manifest:
                continue
            href, mtype, props = manifest[idref]
            if "nav" in props.split() or "html" not in mtype:
                continue
            try:
                markup = z.read(href).decode("utf-8", errors="replace")
            except KeyError:
                continue
            doc = parse_xhtml(markup)
            notes.update(doc.notes)
            lang = lang or doc.lang
            if _is_toc(doc):
                continue
            docs.append((href, doc))

    book = Book(title=meta("title") or posixpath.basename(path), author=meta("creator"),
                language=(lang or "en").split("-")[0].lower())
    pending: list[Block] = []  # heading-only pages waiting for the next chapter
    pending_src = ""
    for href, doc in docs:
        blocks = [b for b in doc.blocks if b.kind != SCENE_BREAK or b is not doc.blocks[0]]
        for b in blocks:
            b.notes = [notes[n] for n in b.notes if notes.get(n)]
        if not any(b.text for b in blocks):
            continue
        if all(b.kind == HEADING for b in blocks):
            pending += blocks
            pending_src = pending_src or href
            continue
        for part in _split_by_headings(blocks):
            part = pending + part
            book.chapters.append(Chapter(title=_title(part) or posixpath.basename(href),
                                         blocks=part, source=pending_src or href))
            pending, pending_src = [], ""
    if pending:
        book.chapters.append(Chapter(title=_title(pending), blocks=pending, source=pending_src))
    return book


def _title(blocks: list[Block]) -> str:
    """Chapter title: its leading headings joined (part + chapter), else its first line."""
    heads = []
    for b in blocks:
        if b.kind != HEADING:
            break
        heads.append(heading_title(b.text))
    if not heads:
        heads = [next((b.text.split("\n")[0] for b in blocks if b.text), "")]
    title = " — ".join(heads)
    return title if len(title) <= 120 else title[:117].rsplit(" ", 1)[0] + "…"
