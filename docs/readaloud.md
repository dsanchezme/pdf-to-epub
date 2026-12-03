# readaloud

Read EPUB and PDF books aloud with natural pacing. It produces an audiobook as files organized in folders, or it reads through your speakers. Everything runs on your own computer with free, open-source voices: no accounts, no paid APIs, and no internet after the first voice download.

## Why it sounds better than plain text-to-speech

Modern neural voices already handle intonation and word stress *inside* a sentence well, as long as they get the punctuation that shapes it (`¿…?`, `¡…!`, commas, ellipses). What they can't know is the **structure around the sentence**. readaloud reads that structure from the book and turns it into pacing:

| In the book | What you hear |
|---|---|
| Chapter and section headings | Read a little slower, followed by a long pause. "PRIMERA PARTE / LOS PADRES" becomes two phrases, and a title the printer wrapped onto two lines stays one phrase. |
| Dialogue with dashes (Spanish style): `—No corras —dijo Guy—. Los mozos…` | The speech, a short pause, then the narrator's aside *dijo Guy* a little quicker, as a human reader does. The punctuation after the closing dash is moved to the speech it interrupts, so the voice closes (`.`) or suspends (`,`) it correctly. |
| Dialogue with quotation marks (English style) | The same, detected from the quotation marks. The book's convention is detected automatically. |
| How a line is said: `—susurró`, `rugió Rodrigo`, `con la voz quebrada, murmuró:` | The narrator's cues around a line (in the aside, or in a paragraph that ends with a colon and introduces it) set its delivery: a shout a little faster and louder, a whisper slower and softer, a sad line slower with a longer pause before it. The voice is levelled once and these changes go on top, so a shout stays louder than ordinary speech without making you reach for the volume. `delivery` in the settings scales them (0 turns them off). |
| Foreign names: `Citeaux`, `Clairvaux`, `Guy`, `Pontigny` | Said the way a Spanish reader says them (*Sitó*, *Clervó*, *Gui*, *Pontiñí*) instead of letter by letter. See [Names](#names). |
| A new speaker | A slightly longer pause between dialogue turns than between narration paragraphs. |
| `¿…?` `¡…!` `…` `;` `:` `,` | Each ending has its own pause length. Short exclamations in a row (`¡Nada! ¡Nada!`) come faster. A mid-sentence ellipsis gets a suspense pause. |
| Parenthetical dashes and parentheses | Separated from the sentence, so the voice changes register. |
| Epigraphs, block quotes, verse | Pauses around them; verse lines keep their line breaks. A title page or dedication with lines broken only for looks is read as phrases. |
| Scene breaks (`* * *`) | A two-second pause. |
| Footnotes | Read after the paragraph that cites them, introduced with "Nota:" (or at the end of the chapter, or skipped). |
| Numbers, dates, Roman numerals | `1070` → *mil setenta*; `21 años` → *veintiún años*; `Luis XIV` → *Luis catorce*; `Felipe II` → *Felipe segundo*; `siglo XII` → *siglo doce*; `1.º` → *primero*; `10:30` → *diez y media*. |
| Abbreviations and initials | `Sr.` → *señor*, `S. Bernardo` → *san Bernardo*, `(N. del T.)` → *nota del traductor*; `S. J.` stays as letters. |
| Text in capitals | Read as words, not spelled out. |
| Running heads, page numbers, tables of contents | Never read. PDFs first go through pdf2epub's layout analysis. |

Every timing is in a settings file you can edit. The report shows exactly what was detected and changed.

## Installing

You need Python 3.10 or newer. For MP3, Opus and M4B output and for playback, you also need [FFmpeg](https://ffmpeg.org), which is free.

```bash
pip install ".[piper]"          # from the repository root; add kokoro for the Kokoro voices: ".[piper,kokoro]"
readaloud voices                # list the recommended voices
```

The first time you use a voice, it is downloaded (60–120 MB for Piper voices, 330 MB once for all Kokoro voices) into your user data folder. After that, everything works offline. To prepare a machine before going offline, run `readaloud download es-male es-female`.

## Usage

```bash
readaloud convert book.epub                    # book.audio/: folders, MP3 files, playlist, report
readaloud convert book.pdf --voice es-female --rate 1.1
readaloud convert book.epub --format m4b       # a single audiobook file with chapter marks
readaloud convert book.epub --chapters 5 --limit 40   # a quick preview of the 5th chapter
readaloud play book.epub --chapters 3          # read aloud through the speakers
readaloud analyze book.epub                    # only the report: structure, dialogue, words to check
readaloud say "¿Qué te pasa? —preguntó." -o test.wav
```

### Names

A Spanish voice reads a foreign name letter by letter ("Mar-se-i-lle"). The first time you convert a Spanish book, readaloud:

1. finds the book's proper names (capitalised words inside sentences that never appear in lower case);
2. keeps those whose spelling Spanish can't produce (letters like *w*, *k*, *ü*, groups like *eau*, *sch*, *gli*, endings no Spanish word has), so Spanish names of any origin are left alone;
3. guesses the language from the spelling (French, English, Italian, German, Portuguese), letting the book's clear cases settle the doubtful ones;
4. asks eSpeak NG, which comes with Piper, how that language says the name, and writes the sounds in Spanish spelling with the accent mark the stress needs (*Marseille* → *Marséi*, *Schneider* → *Chnáider*, *Jennifer* → *Yénifer*, *Citeaux* → *Sitó*).

The proposals go to `<book>.lexicon.json` next to the book, and readaloud uses that file every time. Nothing in this is specific to one book.

```bash
readaloud names book.epub --preview names.wav   # list the names, and hear each one as written and as it will be said
```

Edit any respelling in `<book>.lexicon.json` (or delete a line to keep the name as written). Running `names` again adds new names and keeps your corrections. `--lexicon other.json` uses another file instead.

### How the files are organized

A whole book in one file is hard to navigate, and one file per EPUB chapter isn't much better, because some "chapters" are a twenty-word dedication and others last three hours. readaloud estimates the length of every part of the book and decides the layout:

- **Folders for parts.** When the book groups its chapters into parts ("PRIMERA PARTE", "Book One"), each part gets its own folder. Otherwise the layout stays flat.
- **Long chapters are split** into files of at most `--max-minutes` (40 by default). The cut points are chosen together to follow the book's own sections: a section heading is preferred, then a scene break, then the end of a paragraph. A cut never falls inside a paragraph.
- **Very short pieces are merged** (under `--min-minutes`, 3 by default). For example, the title page, dedication and acknowledgements become one opening track.
- File names start with a running number, so every player sorts them in reading order. A `playlist.m3u8` lists them all.

For the test book, the result looks like this:

```
00 - La familia que alcanzó a Cristo/01 - La familia que alcanzó a Cristo.mp3
                                    02 - Introducción.mp3
01 - Primera parte. Los padres/03 - El viejo guerrero (Venerable tescelín) (1-3).mp3
                               …
04 - Cuarta parte. Los hermanos pequeños/32 - IV. El pobre niño rico (Beato nivardo) (4-4).mp3
```

Copy the folder to your phone and play it with any music or audiobook app; it works offline. `--format m4b` instead makes a single file with chapter marks, which audiobook apps (e.g. Voice, Smart AudioBook Player, Apple Books) show as a chapter list.

If a run is interrupted, run the same command again: finished files are kept, and the run continues where it stopped (`--force` renders everything again).

### Voices

A short list to choose from, two male and two female voices per language (`readaloud voices`):

| `--voice` | Voice | Speed to generate |
|---|---|---|
| `es-male` (default for Spanish) | Castilian Spanish, male, expressive settings (Piper davefx, CC0) | fast |
| `es-male-2` | Spanish, male (Kokoro em_alex, Apache-2.0) | about 6× slower |
| `es-female` | Mexican Spanish, female (Piper claude, Apache-2.0) | fast |
| `es-female-2` | Spanish, female (Kokoro ef_dora, Apache-2.0) | about 6× slower |
| `en-male` (default for English) | US English, male (Piper ryan, CC BY 4.0) | fast |
| `en-male-2` | US English, male (Kokoro am_michael, Apache-2.0) | about 6× slower |
| `en-female` | US English, female (Kokoro af_heart, Apache-2.0) | about 6× slower |
| `en-female-2` | British English, female (Piper cori, public domain) | fast |

The language comes from the book (or `--lang es|en`). Any other [Piper voice](https://huggingface.co/rhasspy/piper-voices) id, `kokoro:<name>` or a path to a `.onnx` file also works. `--dialogue-voice` adds a second voice for the dialogue, and the narrator keeps the first one.

Piper generates about 30 times faster than real time on an ordinary laptop, so a 15-hour book takes roughly half an hour.

### Report and settings

`<book>.audio/report/` contains:

- `report.md`: the dialogue convention detected, utterances by role, every kind of text rewrite with counts, chapter durations, and **words to check**. These are foreign names, Latin and loanwords that a voice trained on the book's language may mispronounce.
- `suggested-lexicon.json`: those words, ready to edit. Change a value to a respelling (`"Clairvaux": "Clervó"`) and pass the file with `--lexicon`.
- `settings.json`: all pause lengths (ms) and relative rates. Edit it and pass it with `--settings`.
- `plan.tsv`: every utterance in reading order, with its role, rate and the pause after it. It shows exactly what the voice will receive.

## Architecture

```
readaloud/
  sources/epub.py   EPUB → listening model (spine order; headings, quotes, verse, scene breaks, footnotes;
                    skips navigation and printed tables of contents; folds part pages into the next chapter)
  sources/pdf.py    PDF → pdf2epub layout analysis → EPUB → listening model
  document.py       the listening model: Book → Chapter → Block
  lang/             per-language rules: numbers, Roman numerals, abbreviations, capitals, foreign-word heuristic
  prosody.py        structure + punctuation → utterances with role, rate, loudness and pause (Profile holds every number)
  delivery.py       the narrator's cues (susurró, gritó, con la voz quebrada) → how each line is said
  names.py          foreign names → Spanish respellings for the book's lexicon
  organize.py       measured layout: folders for parts, chapter splitting at the best boundaries, merging
  engines/          Piper and Kokoro behind one small interface
  voices.py         voice catalog, download (Hugging Face, with a GitHub mirror as fallback), lookup
  audio.py          trimming, levelling, streaming WAV, FFmpeg encoding, M4B chapters
  render.py         rendering with resume, playback through the speakers
  report.py         listening report
  cli.py            command line
```

## Limitations

- Voices don't take explicit emphasis or pitch instructions, so italics aren't stressed. Intonation comes from punctuation and the voice model.
- Supported text languages: Spanish and English. Adding one means adding a class in `readaloud/lang/`.
- Homographs depend on the voice's phonemizer (eSpeak NG). Foreign names are proposed for Spanish books only, from French, English, Italian, German and Portuguese spelling. A foreign name whose spelling Spanish could also produce (Michael, Johnson) may be missed; add it to the lexicon by hand. The web reader has no eSpeak in Python, so it uses simpler French and English spelling rules.
- Delivery follows the narrator's explicit cues. A line with no cue around it is said plainly, with the intonation its punctuation gives.
