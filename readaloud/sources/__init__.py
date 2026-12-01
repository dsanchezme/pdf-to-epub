"""Book sources: EPUB directly, PDF through pdf2epub's layout analysis."""

from __future__ import annotations

from pathlib import Path

from ..document import Book


def load_book(path: str, language: str | None = None, pdf_config: dict | None = None) -> Book:
    ext = Path(path).suffix.lower()
    if ext == ".epub":
        from .epub import read_epub
        book = read_epub(path)
    elif ext == ".pdf":
        from .pdf import read_pdf
        book = read_pdf(path, language, pdf_config)
    else:
        raise ValueError(f"unsupported file type '{ext}' (expected .epub or .pdf)")
    if language:
        book.language = language
    return book
