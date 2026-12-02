# Spanish voice comparison

Passage: an original text written for this test, in the style of the book (dash dialogue, questions, exclamations, a year and a Roman numeral; 300 words).
Machine: GitHub Actions runner, 4 CPU cores, no GPU.

| Voice | Audio | Time to generate | Real-time factor | Word errors (Whisper medium) |
|---|---|---|---|---|
| davefx | 106 s | 4 s (+0 s load) | 0.04 | 13 (4.3%) |
| supertonic-F1 | 127 s | 53 s (+3 s load) | 0.42 | 2 (0.7%) |
| supertonic-F2 | 119 s | 51 s (+3 s load) | 0.43 | 4 (1.3%) |
| supertonic-F3 | 131 s | 54 s (+3 s load) | 0.42 | 0 (0.0%) |
| supertonic-F4 | 109 s | 47 s (+3 s load) | 0.43 | 3 (1.0%) |
| supertonic-F5 | 123 s | 52 s (+3 s load) | 0.42 | 1 (0.3%) |
| supertonic-M1 | 127 s | 54 s (+3 s load) | 0.43 | 0 (0.0%) |
| supertonic-M2 | 124 s | 52 s (+3 s load) | 0.42 | 2 (0.7%) |
| supertonic-M3 | 105 s | 44 s (+3 s load) | 0.42 | 5 (1.7%) |
| supertonic-M4 | 119 s | 51 s (+3 s load) | 0.43 | 0 (0.0%) |
| supertonic-M5 | 127 s | 53 s (+3 s load) | 0.42 | 0 (0.0%) |

## davefx

- replace: `rodrigo` → `rogrigo`
- insert: `` → `a`
- replace: `galope tendido` → `raro petendido`
- replace: `murmuro` → `mumulo`
- replace: `curtido` → `cultido`
- replace: `habla de` → `hablale`
- replace: `huir` → `guir`
- replace: `rugio` → `bucio`
- replace: `barba blanca` → `barroablanca`
- insert: `` → `de`

## supertonic-F1

- replace: `mismo lo` → `molo`

## supertonic-F2

- replace: `vi a` → `via`
- insert: `` → `se`
- insert: `` → `cua`

## supertonic-F3


## supertonic-F4

- insert: `` → `bajo`
- replace: `septimo` → `xvi`
- delete: `al` → ``

## supertonic-F5

- insert: `` → `que`

## supertonic-M1


## supertonic-M2

- replace: `vi a` → `via`

## supertonic-M3

- delete: `martin` → ``
- insert: `` → `golpeando`
- replace: `el conde` → `econde`
- replace: `solos` → `solo`

## supertonic-M4


## supertonic-M5

