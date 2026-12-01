"""Render the document model to XHTML and package a valid EPUB 3 (with an EPUB 2
NCX for older readers)."""

from __future__ import annotations

import datetime as _dt
import html
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .structure import Block, Builder, Section, fix_letterspacing
from .text import Stats, apply_corrections, join_lines, plain, runs_to_html

LABELS = {
    "es": {"cover": "Cubierta", "title": "Portada", "toc": "Índice", "notes": "Notas", "start": "Inicio"},
    "en": {"cover": "Cover", "title": "Title page", "toc": "Contents", "notes": "Notes", "start": "Start"},
    "pt": {"cover": "Capa", "title": "Folha de rosto", "toc": "Sumário", "notes": "Notas", "start": "Início"},
    "fr": {"cover": "Couverture", "title": "Page de titre", "toc": "Table des matières", "notes": "Notes",
           "start": "Début"},
}

CSS = """@charset "utf-8";
/* Reflowable stylesheet tuned for small screens: relative units only, no fixed
   widths, no colours (readers apply their own themes / night mode). */
html, body { margin: 0; padding: 0; }
body { line-height: 1.45; widows: 2; orphans: 2; }
p { margin: 0; text-indent: 1.3em; text-align: justify;
    -webkit-hyphens: auto; -epub-hyphens: auto; hyphens: auto;
    hanging-punctuation: first; }
h1, h2, h3, h4, h5, h6 { text-align: center; text-indent: 0; line-height: 1.25;
    -webkit-hyphens: none; -epub-hyphens: none; hyphens: none;
    page-break-after: avoid; break-after: avoid; font-weight: bold; }
h1 .label, h2 .label, h3 .label { font-size: 0.8em; font-weight: normal; letter-spacing: 0.1em; }
h1 { font-size: 1.6em; margin: 3em 0 1.5em; page-break-before: always; break-before: page; }
h2 { font-size: 1.35em; margin: 2em 0 1.2em; }
h3 { font-size: 1.1em; margin: 2em 0 0.8em; }
h4, h5, h6 { font-size: 1em; margin: 1.5em 0 0.6em; }
h1 + p, h2 + p, h3 + p, h4 + p, h5 + p, h6 + p, .scene + p, blockquote + p, figure + p,
.epigraph + p, .noindent { text-indent: 0; }
.center { text-align: center; text-indent: 0; }
.right { text-align: right; text-indent: 0; }
.epigraph { text-align: right; text-indent: 0; font-style: italic; margin: 0 0 1.8em 25%; }
.epigraph em { font-style: normal; }
.scene { text-align: center; text-indent: 0; margin: 1em 0; letter-spacing: 0.3em; }
blockquote { margin: 0.8em 1.2em; font-size: 0.95em; }
blockquote p { text-indent: 0; }
blockquote p + p { text-indent: 1.3em; }
.verse p, p.lines { text-align: left; text-indent: 0; }
.verse p { margin: 0 0 0.6em; }
figure { margin: 1em 0; text-align: center; page-break-inside: avoid; break-inside: avoid; }
figure img, img { max-width: 100%; height: auto; }
a.noteref { vertical-align: super; font-size: 0.7em; line-height: 0; text-decoration: none; padding: 0 0.1em; }
section.footnotes { margin-top: 2em; border-top: 1px solid; padding-top: 0.5em; font-size: 0.85em; }
section.footnotes aside p { text-indent: 0; margin: 0 0 0.5em; text-align: left; }
section.footnotes a.back { text-decoration: none; font-weight: bold; padding-right: 0.3em; }
/* front matter */
.front { text-align: center; }
.front p { text-indent: 0; text-align: center; margin: 0.4em 0;
    -webkit-hyphens: none; -epub-hyphens: none; hyphens: none; }
.front p.left { text-align: left; }
.fm-xl { font-size: 1.7em; font-weight: bold; margin: 1em 0; line-height: 1.2; }
.fm-l { font-size: 1.2em; font-weight: bold; margin: 0.8em 0; }
.fm-s { font-size: 0.85em; }
.front p.spacer { margin-top: 2.5em; }
/* cover */
body.cover { margin: 0; padding: 0; text-align: center; }
body.cover img { max-width: 100%; max-height: 100vh; }
"""


@dataclass
class Meta:
    title: str
    author: str
    language: str
    identifier: str = field(default_factory=lambda: f"urn:uuid:{uuid.uuid4()}")
    date: str = ""
    publisher: str = ""
    description: str = ""


@dataclass
class OutFile:
    name: str
    title: str
    html: str
    props: str = ""


class Renderer:
    def __init__(self, sections: list[Section], builder: Builder, meta: Meta, config: dict,
                 stats: Stats | None = None):
        self.sections = sections
        self.builder = builder
        self.meta = meta
        self.config = config
        self.labels = LABELS.get(meta.language.split("-")[0], LABELS["en"])
        self.stats = stats or Stats()
        # user-approved text fixes from the settings file (see proofreading)
        self.corrections = [c for c in config.get("corrections", []) if c.get("apply")]
        self.correction_hits: dict[int, int] = {}
        self.files: list[OutFile] = []
        self.images: dict[str, tuple[bytes, str]] = {}
        self.nav: list[tuple[int, str, str]] = []  # (level, title, href)
        self.cover_image: str | None = None
        self.note_ids = {n.id for s in sections for n in s.notes}
        self.heading_counter = 0
        self.toc_depth = int(config.get("toc_depth", 3))
        self.min_level = min((b.level for s in sections for b in s.blocks if b.kind == "heading"), default=1)

    # ------------------------------------------------------------------ utils
    def note_lookup(self, page: int, label: str) -> str:
        nid = self.builder.page_markers.get(page, {}).get(label)
        if nid and nid in self.note_ids:
            return nid
        self.stats.unmatched_markers += 1
        return ""

    def add_image(self, img) -> str:
        ext = (img.ext or "png").lower()
        data = img.data
        if ext in ("jpg", "jpeg"):
            ext, mt = "jpg", "image/jpeg"
        elif ext == "png":
            mt = "image/png"
        elif ext == "gif":
            mt = "image/gif"
        else:
            pix = pymupdf.Pixmap(data)
            if pix.alpha or pix.n - pix.alpha not in (1, 3):
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            data, ext, mt = pix.tobytes("png"), "png", "image/png"
        name = f"img{len(self.images) + 1:04d}.{ext}"
        self.images[name] = (data, mt)
        return name

    def inline(self, lines, **kw) -> str:
        runs = join_lines(lines, self.note_lookup, self.stats, **kw)
        runs = apply_corrections(runs, self.corrections, self.correction_hits)
        return runs_to_html(runs)

    # ---------------------------------------------------------------- render
    def render(self) -> None:
        body_idx = 0
        front_idx = 0
        for sec in self.sections:
            if sec.kind == "cover":
                self.render_cover(sec)
                continue
            if sec.kind == "front":
                front_idx += 1
                name = f"front{front_idx:03d}.xhtml"
                body = self.render_blocks(sec, front=True)
                title = self.labels["title"] if front_idx == 1 else self.meta.title
                self.files.append(OutFile(name, title, self.page(title, body, "front")))
                if front_idx == 1:
                    self.nav.append((0, self.labels["title"], name))
                continue
            body_idx += 1
            name = f"ch{body_idx:03d}.xhtml"
            self.current_file = name
            body = self.render_blocks(sec)
            title = sec.title or (self.meta.title if body_idx == 1 else f"{body_idx}")
            self.files.append(OutFile(name, title, self.page(title, body)))

    def render_cover(self, sec: Section) -> None:
        img = sec.blocks[0].image
        name = self.add_image(img)
        self.cover_image = name
        body = (f'<div class="cover-wrap"><img src="../images/{name}" alt="{html.escape(self.meta.title)}"/></div>')
        self.files.append(OutFile("cover.xhtml", self.labels["cover"],
                                  self.page(self.labels["cover"], body, "cover", epub_type="cover"), props=""))
        self.nav.append((0, self.labels["cover"], "cover.xhtml"))

    def page(self, title: str, body: str, body_cls: str = "", epub_type: str = "") -> str:
        lang = html.escape(self.meta.language)
        et = f' epub:type="{epub_type}"' if epub_type else ""
        bc = f' class="{body_cls}"' if body_cls else ""
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{lang}" lang="{lang}">\n<head>\n<meta charset="utf-8"/>\n'
            f'<title>{html.escape(title)}</title>\n'
            '<link rel="stylesheet" type="text/css" href="../css/style.css"/>\n</head>\n'
            f'<body{bc}{et}>\n{body}\n</body>\n</html>\n'
        )

    def render_blocks(self, sec: Section, front: bool = False) -> str:
        out: list[str] = []
        blocks = sec.blocks
        i = 0
        after_heading = False
        while i < len(blocks):
            b = blocks[i]
            if b.kind == "heading":
                out.append(self.render_heading(b))
                after_heading = True
                i += 1
                continue
            if b.kind == "scene":
                out.append(f'<p class="scene">{html.escape(_scene_text(b))}</p>')
                i += 1
                continue
            if b.kind == "image":
                name = self.add_image(b.image)
                out.append(f'<figure><img src="../images/{name}" alt=""/></figure>')
                i += 1
                continue
            if b.kind == "lines":  # front matter
                cls = b.cls
                prev_gap = ""
                text = self.inline(b.lines, keep_bold=False, hard_breaks=True,
                                   text_filter=None)
                text = fix_letterspacing(text) if "<" not in text else text
                out.append(f'<p class="{cls}">{text}</p>')
                i += 1
                continue
            kind = b.cls.split()[0] if b.cls else "para"
            if kind == "quote":
                group = []
                while i < len(blocks) and blocks[i].kind == "para" and blocks[i].cls.split()[0] == "quote":
                    group.append(blocks[i])
                    i += 1
                out.append(self.render_quote(group))
                after_heading = False
                continue
            out.append(self.render_para(b, after_heading))
            after_heading = after_heading and self._is_epigraph(b)
            i += 1
        if sec.notes:
            out.append(self.render_notes(sec))
        content = "\n".join(out)
        if front:
            return f'<section class="front" epub:type="frontmatter">\n{content}\n</section>'
        return f"<section>\n{content}\n</section>"

    def _is_epigraph(self, b: Block) -> bool:
        return ("right" in b.cls.split() or "center" in b.cls.split()) and all(ln.all_italic for ln in b.lines)

    def render_heading(self, b: Block) -> str:
        level = max(1, min(6, b.level - self.min_level + 1))
        parts = []
        for ln in b.lines:
            t = re.sub(r"\s+", " ", fix_letterspacing(ln.text)).strip()
            parts.append(t)
        # merge pieces that belong to the same visual title, keep explicit line breaks
        html_text = "<br/>".join(html.escape(p) for p in parts if p)
        if b.label:
            lab = " ".join(re.sub(r"\s+", " ", fix_letterspacing(ln.text)).strip() for ln in b.label)
            html_text = f'<span class="label">{html.escape(lab)}</span><br/>' + html_text
            parts = [lab] + parts
        self.heading_counter += 1
        hid = f"h{self.heading_counter}"
        title = re.sub(r"\s+", " ", " ".join(parts)).strip()
        if level <= self.toc_depth:
            self.nav.append((level, title, f"{self.current_file}#{hid}" if level > 0 else self.current_file))
        return f'<h{level} id="{hid}">{html_text}</h{level}>'

    def render_para(self, b: Block, after_heading: bool) -> str:
        cls = [c for c in b.cls.split() if c not in ("para",)]
        lines_mode = "lines" in cls
        if self._is_epigraph(b) and after_heading:
            cls = ["epigraph"]
            text = self.inline(b.lines, hard_breaks=len(b.lines) > 1 and lines_mode)
            # italics are implied by the class; drop the redundant <em>
            text = re.sub(r"</?em>", "", text)
        else:
            text = self.inline(b.lines, hard_breaks=lines_mode)
        if not text:
            return ""
        c = f' class="{" ".join(cls)}"' if cls else ""
        return f"<p{c}>{text}</p>"

    def render_quote(self, group: list[Block]) -> str:
        lines = [ln for b in group for ln in b.lines]
        # verse / list-like: most lines end well before the right margin
        geoms = [self.builder.geom(ln) for ln in lines[:-1]]
        verse = len(lines) > 1 and sum(1 for g in geoms if g["short"]) >= 0.6 * len(geoms)
        paras = []
        for b in group:
            if verse:
                # keep the author's line breaks, but re-join lines that were
                # wrapped by the typesetter (they reach the right margin)
                rows, cur = [], []
                for ln in b.lines:
                    cur.append(ln)
                    if self.builder.geom(ln)["short"]:
                        rows.append(cur)
                        cur = []
                if cur:
                    rows.append(cur)
                paras.append("<p>" + "<br/>".join(self.inline(r) for r in rows) + "</p>")
            else:
                paras.append(f"<p>{self.inline(b.lines)}</p>")
        cls = ' class="verse"' if verse else ""
        return f"<blockquote{cls}>\n" + "\n".join(paras) + "\n</blockquote>"

    def render_notes(self, sec: Section) -> str:
        items = []
        for n in sec.notes:
            text = self.inline(n.lines)
            # strip the leading marker that is repeated in the note text
            text = re.sub(r"^(?:<[^>]+>)*\s*[\(\[]?" + re.escape(n.label) + r"[\)\]]?[\.\)]?\s*", "", text, count=1)
            back = (f'<a class="back" href="#{n.ref_id}">{html.escape(n.label)}</a> ' if n.ref_id
                    else f"<strong>{html.escape(n.label)}</strong> ")
            items.append(f'<aside epub:type="footnote" role="doc-footnote" id="{n.id}">'
                         f"<p>{back}{text}</p></aside>")
        return ('<section class="footnotes" epub:type="footnotes" role="doc-endnotes">\n'
                + "\n".join(items) + "\n</section>")

    # ---------------------------------------------------------------- package
    def write(self, out_path: str | Path) -> None:
        self.render()
        m = self.meta
        modified = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        manifest = ['<item id="css" href="css/style.css" media-type="text/css"/>',
                    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                    '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>']
        spine = []
        for i, f in enumerate(self.files):
            fid = f"f{i:03d}"
            manifest.append(f'<item id="{fid}" href="text/{f.name}" media-type="application/xhtml+xml"/>')
            linear = ' linear="yes"'
            spine.append(f'<itemref idref="{fid}"{linear}/>')
        for name, (_, mt) in self.images.items():
            props = ' properties="cover-image"' if name == self.cover_image else ""
            manifest.append(f'<item id="{name.replace(".", "_")}" href="images/{name}" media-type="{mt}"{props}/>')
        cover_meta = (f'<meta name="cover" content="{self.cover_image.replace(".", "_")}"/>'
                      if self.cover_image else "")
        opt = []
        if m.date:
            opt.append(f"<dc:date>{html.escape(m.date)}</dc:date>")
        if m.publisher:
            opt.append(f"<dc:publisher>{html.escape(m.publisher)}</dc:publisher>")
        if m.description:
            opt.append(f"<dc:description>{html.escape(m.description)}</dc:description>")
        opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{m.language}">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">{html.escape(m.identifier)}</dc:identifier>
<dc:title>{html.escape(m.title)}</dc:title>
<dc:creator id="creator">{html.escape(m.author)}</dc:creator>
<dc:language>{html.escape(m.language)}</dc:language>
{chr(10).join(opt)}
<meta property="dcterms:modified">{modified}</meta>
<meta property="schema:accessMode">textual</meta>
<meta property="schema:accessModeSufficient">textual</meta>
<meta property="schema:accessibilityFeature">structuralNavigation</meta>
<meta property="schema:accessibilityFeature">tableOfContents</meta>
<meta property="schema:accessibilityHazard">none</meta>
<meta property="schema:accessibilitySummary">Reflowable text converted from PDF with semantic headings, navigation and linked footnotes.</meta>
{cover_meta}
</metadata>
<manifest>
{chr(10).join(manifest)}
</manifest>
<spine toc="ncx">
{chr(10).join(spine)}
</spine>
</package>
"""
        with zipfile.ZipFile(out_path, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
            z.writestr("META-INF/container.xml", CONTAINER, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("OEBPS/nav.xhtml", self.nav_xhtml(), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("OEBPS/toc.ncx", self.ncx(), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("OEBPS/css/style.css", CSS + self.config.get("extra_css", ""), compress_type=zipfile.ZIP_DEFLATED)
            for f in self.files:
                z.writestr(f"OEBPS/text/{f.name}", f.html, compress_type=zipfile.ZIP_DEFLATED)
            for name, (data, _) in self.images.items():
                z.writestr(f"OEBPS/images/{name}", data, compress_type=zipfile.ZIP_STORED)

    def _tree(self):
        """Nest nav entries by level. Level 0 entries (cover/title) are top level."""
        root: list = []
        stack: list[tuple[int, list]] = [(0, root)]
        for level, title, href in self.nav:
            lvl = max(level, 1)
            node = (title, href, [])
            while len(stack) > 1 and stack[-1][0] >= lvl:
                stack.pop()
            stack[-1][1].append(node)
            stack.append((lvl, node[2]))
        return root

    def nav_xhtml(self) -> str:
        def ol(nodes, depth=0):
            ind = "  " * depth
            s = f"{ind}<ol>\n"
            for title, href, kids in nodes:
                s += f'{ind}  <li><a href="text/{href}">{html.escape(title)}</a>'
                if kids:
                    s += "\n" + ol(kids, depth + 2) + f"{ind}  "
                s += "</li>\n"
            return s + f"{ind}</ol>\n"

        lang = html.escape(self.meta.language)
        first_body = next((f.name for f in self.files if f.name.startswith("ch")), self.files[0].name)
        landmarks = []
        if self.cover_image:
            landmarks.append(f'<li><a epub:type="cover" href="text/cover.xhtml">{self.labels["cover"]}</a></li>')
        landmarks.append(f'<li><a epub:type="bodymatter" href="text/{first_body}">{self.labels["start"]}</a></li>')
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'xml:lang="{lang}" lang="{lang}">\n<head>\n<meta charset="utf-8"/>\n'
            f'<title>{self.labels["toc"]}</title>\n'
            '<link rel="stylesheet" type="text/css" href="css/style.css"/>\n</head>\n<body>\n'
            f'<nav epub:type="toc" id="toc" role="doc-toc">\n<h1>{self.labels["toc"]}</h1>\n'
            + ol(self._tree()) +
            '</nav>\n<nav epub:type="landmarks" hidden="hidden">\n<ol>\n' + "\n".join(landmarks) +
            "\n</ol>\n</nav>\n</body>\n</html>\n"
        )

    def ncx(self) -> str:
        counter = [0]

        def points(nodes, depth=1):
            s = ""
            for title, href, kids in nodes:
                counter[0] += 1
                n = counter[0]
                s += (f'<navPoint id="np{n}" playOrder="{n}"><navLabel><text>{html.escape(title)}</text>'
                      f'</navLabel><content src="text/{href}"/>' + points(kids, depth + 1) + "</navPoint>\n")
            return s

        tree = self._tree()

        def depth(nodes):
            return 1 + max((depth(k) for _, _, k in nodes), default=0) if nodes else 0

        return (f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head>
<meta name="dtb:uid" content="{html.escape(self.meta.identifier)}"/>
<meta name="dtb:depth" content="{depth(tree)}"/>
<meta name="dtb:totalPageCount" content="0"/>
<meta name="dtb:maxPageNumber" content="0"/>
</head>
<docTitle><text>{html.escape(self.meta.title)}</text></docTitle>
<navMap>
""" + points(tree) + "</navMap>\n</ncx>\n")


CONTAINER = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles>
<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
</rootfiles>
</container>
"""


def _scene_text(b: Block) -> str:
    t = re.sub(r"\s+", " ", b.lines[0].text).strip()
    return t if len(t) <= 12 else "* * *"
