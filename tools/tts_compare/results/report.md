# Spanish voice comparison

Passage: an original text written for this test, in the style of the book (dash dialogue, questions, exclamations, a year and a Roman numeral; 300 words).
Machine: GitHub Actions runner, 4 CPU cores, no GPU.

| Voice | Audio | Time to generate | Real-time factor | Word errors (Whisper medium) |
|---|---|---|---|---|
| davefx | 106 s | 4 s (+0 s load) | 0.04 | 11 (3.7%) |
| chatterbox | 91 s | 768 s (+33 s load) | 8.41 | 4 (1.3%) |
| cosyvoice3 | 103 s | 1250 s (+14 s load) | 12.12 | 2 (0.7%) |

## davefx

- replace: `rodrigo` → `rogrigo`
- insert: `` → `a`
- replace: `tienes` → `tiene esa`
- replace: `galope tendido` → `raro petendido`
- replace: `curtido` → `cultido`
- replace: `huir` → `guia`
- replace: `rugio` → `gucio`
- replace: `barba` → `barroa`
- insert: `` → `de`

## chatterbox

- replace: `curtido` → `ocultido`
- replace: `hacia la torre` → `a geratorre`

## cosyvoice3

- insert: `` → `la`
- replace: `ondeaba` → `endeaba`
