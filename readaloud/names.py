"""Names a Spanish voice would misread, and how to respell them so it says them right.

A book set in France is full of French names (Citeaux, Clairvaux, Guy, Pontigny) that a
Spanish voice reads letter by letter: "Si-te-a-uks". This module finds the proper names
of a book, picks those whose spelling can't be Spanish, and proposes a respelling in
Spanish spelling that sounds close to the original ("Sitó", "Clervó", "Gui", "Pontiñí").

The proposals are written to a lexicon file ({"Citeaux": "Sitó", …}) for the reader to
review; readaloud applies it with --lexicon. Entries already in the file are kept, so
corrections made by hand survive a second run.
"""

from __future__ import annotations

import re
from collections import Counter

from .document import PARAGRAPH, QUOTE, Book

UPPER = "A-ZÁÉÍÓÚÑÜÇ"
LOWER = "a-záéíóúñüçàèêëîïôûœ"

# spellings that don't occur in Spanish words
FRENCH = re.compile(r"eaux?$|aux$|eau|ou|oi(?!s)|gn[iy]|gny$|illon$|[aeiou]illes?$|ée|ain(e|es|s)?$|ais$|ay$|"
                    r"[^aeiouy]y$|^ch[aeiou]|oyes$|ç|[êëîïôûœà]|^saint$|"
                    r"(?<=[aeiou])x$|ault|^gu[iy]$|ey$")
ENGLISH = re.compile(r"ff|^th|w|ing$|oo|ey$")


def origin(name: str) -> str:
    """'fr' or 'en' when the spelling can't be Spanish; '' otherwise."""
    low = name.lower()
    if re.search(r"[áíóúñ]", low) or re.search(r"[aeiou]s$", low) and not FRENCH.search(low[:-1] + "x"):
        # written the Spanish way (Dijón, Andrés), or a plain Spanish ending
        if not re.search(r"eaux?|ou|ée|ç", low):
            return ""
    if ENGLISH.search(low) and not re.search(r"eaux?$|aux$|ou|gn", low):
        return "en"
    if FRENCH.search(low):
        return "fr"
    return ""


_FR = [
    (r"eaux?$", "ó"), (r"aux?$", "ó"), (r"eau", "o"), (r"au", "o"), (r"ou", "u"), (r"oi", "ua"),
    (r"^saint$", "san"), (r"aines?$", "én"), (r"ains?$", "én"), (r"ais?$", "é"), (r"ai", "e"),
    (r"ey$", "É"), (r"ay$", "É"), (r"oyes$", "uá"), (r"oy", "ua"), (r"ées?$", "É"), (r"[éèêë]", "É"),
    (r"(?<=[aeiou])illes?$", "IY"), (r"(?<=[aeiou])ill", "IY"), (r"ill", "iY"),
    (r"elles?$", "el"), (r"gn", "ñ"), (r"ch", "CH"), (r"eu", "e"), (r"qu", "k"), (r"gu(?=[eiy])", "GU"), (r"ges?$", "CH"),
    (r"c(?=[eiy])", "S"), (r"ç", "S"), (r"g(?=[eiy])", "Y"), (r"j", "Y"), (r"y$", "í"), (r"y", "i"),
    (r"z", "S"), (r"[îï]", "i"), (r"[ôœ]", "o"), (r"û", "u"), (r"à", "a"),
    (r"(?<=[aeiouí])(nts|nt|ts|t|x|d|s|z|rs)$", ""), (r"(?<=[^aeiou])es$", ""), (r"(?<=[^aeiou])e$", ""),
    (r"h", ""), (r"ll", "l"), (r"(.)\1", r"\1"),
]
_EN = [(r"ff", "f"), (r"^geo", "ye"), (r"ey$", "i"), (r"^h", "j"), (r"w", "u"), (r"^th", "t"), (r"th", "z"),
       (r"oo", "u"), (r"y$", "i")]
_ACCENT = dict(zip("aeiou", "áéíóú"))


def respell(name: str, lang: str) -> str:
    """Spanish spelling for a French ('fr') or English ('en') name."""
    s = name.lower()
    for pat, rep in (_FR if lang == "fr" else _EN):
        s = re.sub(pat, rep, s)
    s = s.lower()
    if lang == "fr" and not re.search(r"[áéíóú]", s) and len(re.findall(r"[aeiou]+", s)) > 1 and s[-1] in "aeiouns":
        # French stress falls on the last syllable; Spanish needs the accent mark to say so
        m = re.search(r"([aeiou])[^aeiou]*$", s)
        s = s[:m.start(1)] + _ACCENT[m.group(1)] + s[m.end(1):]
    return s[:1].upper() + s[1:]


def find_names(book: Book, min_count: int = 2) -> Counter:
    """Capitalised words used inside sentences (not only after a full stop): names of people and places."""
    inside, anywhere, lower = Counter(), Counter(), set()
    for ch in book.chapters:
        for b in ch.blocks:
            if b.kind not in (PARAGRAPH, QUOTE):
                continue
            lower.update(re.findall(rf"(?<![{UPPER}{LOWER}])[{LOWER}]{{3,}}", b.text))
            for m in re.finditer(rf"(^|[.!?¡¿—«\"“]\s*|\s)([{UPPER}][{LOWER}]{{2,}})", b.text):
                anywhere[m.group(2)] += 1
                if not m.group(1).strip() and m.start() > 0:
                    inside[m.group(2)] += 1
    # a word also written in lower case is an ordinary word at the start of a phrase ("Entonces", "Rey")
    return Counter({w: anywhere[w] for w in inside if anywhere[w] >= min_count and w.lower() not in lower})


def propose(book: Book) -> list[dict]:
    """[{name, origin, say, count}] for each foreign-looking name, most frequent first."""
    if not book.language.lower().startswith("es"):
        return []
    out = []
    for name, n in find_names(book).most_common():
        lang = origin(name)
        if lang:
            say = respell(name, lang)
            if say.lower() != name.lower():
                out.append({"name": name, "origin": lang, "say": say, "count": n})
    return out


__all__ = ["find_names", "origin", "propose", "respell"]
