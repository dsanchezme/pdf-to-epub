# pdf-to-epub

Convert PDF books into **reflowable EPUB 3**, where text flows to fit the screen instead of being locked to fixed pages. The output is built for comfortable reading on phones, tablets and e-ink readers.

Before converting, the tool **measures each PDF** and bases its decisions on those measurements instead of fixed rules. It then writes a **diagnostic report with suggestions** and a settings file you can edit to fine-tune the result.

Everything is free and open source: Python, [PyMuPDF](https://pymupdf.readthedocs.io/) and [EPUBCheck](https://www.w3.org/publishing/epubcheck/). No paid services or external APIs are used.

## What it does

| PDF problem | What the tool does |
|---|---|
| Running heads, footers, page numbers | Finds text that repeats at the page edges and learns the book's page numbering. Because of this, it won't delete a year on the title page or a chapter number above a heading. |
| Broken lines and hyphenated words | Rebuilds paragraphs from the indent, the line spacing and the typesetter's test "would the next word have fit on this line?". It joins words that were split at a line end, and uses the book's own vocabulary to tell a split word from a real compound. |
| Paragraphs split across pages | Joins them when the next page continues the same paragraph. |
| Headings | Ranks the styles (size, bold, alignment) that act as headings and gives each a level. It produces chapters, a nested navigable table of contents and an NCX for older readers. |
| Printed table of contents | Detects it (dot leaders and page numbers) and replaces it with the navigable one. |
| Footnotes | Finds the superscript markers and the note text at the bottom of the page, and links them both ways. Readers that support it show the note as a pop-up. |
| Italics and bold | Kept as `<em>` and `<strong>`. |
| Quotes, verse, lists | Smaller or indented text becomes a block quote. Short lines keep their line breaks, as verse. |
| Scene breaks (`* * *`) | Kept and centered. |
| Cover and front matter | Uses the cover image when there is one. The title page and the dedication stay centered, each on its own page. |
| Images | Extracted and scaled to the screen width. |
| Letter-spaced text (`L O S  P A D R E S`) | Rebuilt (`LOS PADRES`). |

The stylesheet uses only relative units and sets no colors, so the reader's own font size, margins and night mode all apply.

## Usage

```bash
pip install .            # or: pip install -e ".[dev]" for development
pdf2epub book.pdf        # creates book.epub and the folder book.report/
```

Useful options:

```bash
pdf2epub book.pdf -o out.epub --title "Title" --author "Author" --lang es
pdf2epub book.pdf --check            # also validate with epubcheck
pdf2epub book.pdf --config settings.json
```

`--check` needs Java and EPUBCheck. Either put `epubcheck` on your PATH or set `EPUBCHECK_JAR=/path/to/epubcheck.jar`.

## Report and settings

`<output>.report/` contains:

- `report.md`: a readable summary. It lists the body font and size, the margins, special pages, removed running heads, headings by level, footnotes, joined words and the **percentage of text kept**. That percentage checks that no letter from the PDF was lost.
- `report.json`: the same data, machine-readable.
- `suggested-config.json`: the detected values, ready to edit.

The diagnostics flag, among other things:

- scanned pages with no text (it suggests free OCR with `ocrmypdf`),
- headings that weren't detected, or lines that may be missed headings,
- unlinked footnotes,
- uncertain word joins,
- suspiciously long paragraphs,
- text loss.

### `--config` keys

```json
{
  "metadata": {"title": "…", "author": "…", "language": "es", "publisher": "…", "date": "1971"},
  "heading_styles": {"20.0B": 1, "18.0B": 2, "16.0B": 3},
  "split_level": 2,
  "toc_depth": 3,
  "toc_pages": [3],
  "front_pages": ["2", "4"],
  "skip_pages": ["360-367"],
  "remove_patterns": ["^Copyright"],
  "body_size": 16.0,
  "indent": 35.0,
  "extra_css": "p { text-align: left; }"
}
```

- Pages are numbered from 1, and ranges are written as `"3-5"`.
- Styles are written as `<size>[B][I]`. For example, `18.0B` means 18 pt bold. The style table in `report.md` lists the styles your book uses.

## Architecture

```
pdf2epub/
  extract.py    PDF → visual lines with style (font, size, bold, italic, position) and images
  analyze.py    document measurements: body text, margins for even/odd pages, indent, line spacing,
                running heads/footers/page numbers, page kinds (cover, front matter, TOC), footnotes, heading styles
  structure.py  lines → book model: sections, headings, paragraphs, quotes/verse, scene breaks, images, notes
  text.py       inline text: line joining, hyphenation, italics/bold, note markers
  epub.py       XHTML + small-screen CSS + OPF/nav/NCX → .epub (EPUB 3, works on EPUB 2 readers)
  report.py     diagnostics, suggestions and suggested settings
  cli.py        command line
```

## Tests

```bash
pytest
```

The tests build a synthetic PDF and check each feature the tool handles:

- running heads and page numbers,
- split words,
- a footnote,
- italics,
- verse,
- a scene break,
- a paragraph that crosses a page,
- a year on the title page.

When EPUBCheck is available, the tests also validate the EPUB with it. GitHub Actions runs them on every change.

## Known limitations

- Scanned PDFs need OCR first (`ocrmypdf`, free).
- Multi-column layouts, complex tables and math are not yet rebuilt with dedicated handling.

## License

PyMuPDF is licensed under AGPL-3.0, so this project uses the same license. It is free to use.
