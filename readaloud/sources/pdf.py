"""Read a PDF by running it through pdf2epub's layout analysis first.

pdf2epub already rebuilds paragraphs, removes running heads and page numbers,
joins hyphenated words, finds headings, verse and footnotes. Converting to a
temporary EPUB and reading that gives the narrator the same clean structure,
with a single code path for both formats.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from ..document import Book
from .epub import read_epub


def read_pdf(path: str, language: str | None = None, config: dict | None = None) -> Book:
    from pdf2epub.convert import convert

    with tempfile.TemporaryDirectory() as td:
        out = str(Path(td) / "book.epub")
        convert(path, out, config or {}, None, language=language)
        return read_epub(out)
