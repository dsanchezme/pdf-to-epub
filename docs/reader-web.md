# Web reader (phone, offline)

A web app that reads EPUB books aloud on a phone, tablet or computer. You install it from the browser, and after the first visit it works **without internet**. It is published for free with GitHub Pages at:

**https://dsanchezme.github.io/reading-tools/**

## How it works

- The book is read and planned by **the same Python code as `readaloud`**: the EPUB reader, the Spanish and English text rules, dialogue detection, and the pauses and rates for headings, asides, scene breaks and footnotes. That code runs inside the browser with [Pyodide](https://pyodide.org) (free, MPL-2.0).
- The speech comes from **the device's own voices** (Web Speech API). Android and iOS include good offline voices for Spanish and English. Each utterance uses the planned rate, and narrator asides use a slightly lower pitch. The planned silence follows each one.
- Books, your reading position and your settings stay on the device (IndexedDB and local storage). Nothing is uploaded anywhere.
- A service worker stores the whole app, including the Python runtime (about 14 MB), on the first visit.

## Using it on a phone

1. Open the address above in Chrome (Android) or Safari (iPhone).
2. Install it: on Android, menu ⋮ → *Install app* / *Add to Home screen*; on iPhone, Share → *Add to Home Screen*.
3. Tap **+ Add an EPUB book** and pick the file. Convert PDFs first with `pdf2epub`.
4. Press ▶. Tap any paragraph to start reading from there. The current paragraph is highlighted and followed on screen.
5. In ⚙ you can pick the voice from a short list of the device's best voices for the book's language (Spanish or English), with **▶ Listen** to try each one. *Show all voices* lists every voice. You can also set the speed, the pause length, footnotes, and whether the screen stays on.

**Offline voices.** Voices marked "online" in the list need internet. To get offline voices:
- Android: *Settings → Accessibility → Text-to-speech output → Preferred engine (Speech Services by Google) → Install voice data → Spanish*.
- iPhone: *Settings → Accessibility → Spoken Content → Voices → Spanish*. The "Enhanced" and "Premium" voices sound best.

## Limitations

- Browsers pause speech when the app goes to the background or the screen turns off, so the app keeps the screen on while reading. For listening with the screen off, generate the audiobook with `readaloud convert` on a computer and play the files in any player.
- Voice quality depends on the device. The Piper voices used by `readaloud` aren't available inside the browser yet.
- Only EPUB. PDFs need `pdf2epub` first.

## Development

```bash
python web/build.py --out site      # downloads the Pyodide runtime once
python -m http.server -d site 8000  # open http://localhost:8000 (add ?test to skip real speech)
```

`.github/workflows/pages.yml` builds and publishes the site on every push to `main` that changes `web/` or `readaloud/`. One-time setup: *Settings → Pages → Source: GitHub Actions*.
