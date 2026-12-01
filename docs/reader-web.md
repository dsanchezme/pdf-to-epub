# Web reader (phone, offline)

A web app that reads EPUB books aloud on a phone, tablet or computer. You install it from the browser, and after the first visit it works **without internet**. It is published for free with GitHub Pages at:

**https://dsanchezme.github.io/reading-tools/**

## How it works

- The book is read and planned by **the same Python code as `readaloud`**: the EPUB reader, the Spanish and English text rules, dialogue detection, and the pauses and rates for headings, asides, scene breaks and footnotes. That code runs inside the browser with [Pyodide](https://pyodide.org) (free, MPL-2.0).
- The speech comes from a **Piper voice running inside the browser**, the same voices as `readaloud` on a computer. By default it is *Davefx* (Spain, male) with the same expressive settings as the desktop default; English books use *Ryan* (United States, male). The browser runs the same two steps as the desktop tool: [piper-phonemize](https://github.com/rhasspy/piper-phonemize) with eSpeak NG compiled to WebAssembly turns the text into phonemes, and [ONNX Runtime Web](https://onnxruntime.ai) runs the voice model. Both are free (MIT; eSpeak NG is GPL-3.0).
- The audio is generated a few sentences ahead in a background worker and played as ordinary audio, a few sentences per piece, with the planned silences inside it. That is why it **keeps playing with the screen locked** and shows play/pause and chapter buttons on the lock screen and in the notification.
- The phone's own voices (Web Speech API) are still available in the voice list, for other languages or when the Piper voice isn't downloaded. With them the browser stops speaking when the screen locks, so the app keeps the screen on.
- Books, your reading position and your settings stay on the device (IndexedDB and local storage). Nothing is uploaded anywhere.
- A service worker stores the app, including the Python runtime (about 14 MB), on the first visit. The Piper engine and voice are downloaded only when you choose them (about 93 MB for Davefx, once), into their own storage that app updates don't touch.

## Using it on a phone

1. Open the address above in Chrome (Android) or Safari (iPhone).
2. Install it: on Android, menu ⋮ → *Install app* / *Add to Home screen*; on iPhone, Share → *Add to Home Screen*.
3. Tap **+ Add an EPUB book** and pick the file. Convert PDFs first with `pdf2epub`.
4. Press ▶. Tap any paragraph to start reading from there. The current paragraph is highlighted and followed on screen.
5. The first time you press ▶, the settings open with **Download voice** (about 93 MB; use Wi-Fi). After that the voice works offline.
6. In ⚙ you can also pick one of the device's voices (*Show all device voices* lists every one), try a voice with **Listen**, and set the speed, the pause length, footnotes, and whether the screen stays on with device voices.

**Speed on a phone.** On a 4-core test machine the browser generates speech 4 to 10 times faster than it is spoken (with several cores; about 4 times with one). A mid-range phone is roughly 2 to 3 times slower than that, which still keeps ahead of playback. Very old or low-end phones may fall behind and leave short gaps between pieces. The app uses several cores from the second visit on (the first visit installs the part that enables it).

**Device voices offline.** Device voices marked "online" in the list need internet. To get offline device voices:
- Android: *Settings → Accessibility → Text-to-speech output → Preferred engine (Speech Services by Google) → Install voice data → Spanish*.
- iPhone: *Settings → Accessibility → Spoken Content → Voices → Spanish*. The "Enhanced" and "Premium" voices sound best.

## Limitations

- Screen locked: with a Piper voice, Android (Chrome, and the installed app) keeps playing. On iPhone, Safari may pause web audio some time after the screen locks, especially in the installed app; if that happens, use the lock-screen play button or keep the screen on. Device voices always stop with the screen locked.
- The download is large (the engine with every eSpeak NG language, about 29 MB, plus the voice). Storage is requested as persistent so the browser doesn't delete it, but clearing the site's data removes it.
- Only EPUB. PDFs need `pdf2epub` first.

## Development

```bash
python web/build.py --out site      # downloads the Pyodide runtime, the Piper engine (npm) and the web voices
python web/build.py --out site --cache ~/.cache/reading-tools   # keep those downloads between builds
python -m http.server -d site 8000  # open http://localhost:8000 (add ?test to skip real speech)
```

`.github/workflows/pages.yml` builds and publishes the site on every push to `main` that changes `web/` or `readaloud/`. One-time setup: *Settings → Pages → Source: GitHub Actions*.
