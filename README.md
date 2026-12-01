# reading-tools

Free, local tools for reading books more comfortably.

| Tool | What it does |
|---|---|
| [**pdf2epub**](docs/pdf2epub.md) | Converts a PDF book into a clean, reflowable EPUB for phones, tablets and e-readers. It measures each document's layout, and writes a diagnostic report and editable settings. |
| [**readaloud**](docs/readaloud.md) | Reads an EPUB or PDF aloud with natural pacing. It uses the book's structure (headings, dialogue, asides, scene breaks, footnotes) and punctuation to set pauses and rates. It makes an audiobook organized into folders and files, or plays through the speakers. |
| [**Web reader**](docs/reader-web.md) | An app for phones that works offline. It reads EPUB books aloud with the same pacing rules, using the phone's own voices. Free at https://dsanchezme.github.io/reading-tools/. |

Everything is free and open source and runs on your own devices: no accounts, no paid services, and no internet once installed.

## Quick start

```bash
git clone https://github.com/dsanchezme/reading-tools
cd reading-tools
pip install ".[piper]"            # pdf2epub only needs: pip install .

pdf2epub book.pdf                 # → book.epub + book.report/
readaloud convert book.epub       # → book.audio/ (folders of MP3 files + playlist + report)
```

`readaloud` needs [FFmpeg](https://ffmpeg.org) (free) for MP3/M4B output and playback. Without it, it writes WAV files.

## Development

```bash
pip install -e ".[dev]"
pytest
```

The tests build synthetic books and check each feature. Audio tests use a fake voice, so no model download is needed. GitHub Actions runs them on every change, with EPUBCheck validation of the generated EPUBs.

## License

AGPL-3.0-or-later. The dependencies are free software: PyMuPDF (AGPL-3.0), piper-tts (GPL-3.0), kokoro-onnx (MIT), ONNX Runtime (MIT) and NumPy (BSD). Each voice model has its own free license, listed by `readaloud voices`.
