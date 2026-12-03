"""Names a Spanish voice would misread, and how to respell them so it says them right.

A Spanish voice reads a foreign name letter by letter: "Marseille" as "Mar-se-i-lle",
"Schneider" as "Es-ne-i-der". This module

1. finds the proper names of a book (capitalised words inside sentences that never
   appear in lower case),
2. guesses the language each comes from by its spelling (French, English, Italian,
   German, Portuguese), using the book's other names to settle doubtful ones,
3. asks eSpeak NG, the free phonemizer Piper voices already use, how a speaker of that
   language says it (Marseille → /marsˈɛj/), and
4. writes those sounds in Spanish spelling, with an accent mark where the stress needs
   one ("Marséi").

Without eSpeak (as in the web reader), spelling rules for French and English give an
approximation. The proposals go to a lexicon file ({"Marseille": "Marséi", …}) for the
reader to review; readaloud applies it. Entries already in the file are kept, so
corrections made by hand survive a second run.
"""

from __future__ import annotations

import re
from collections import Counter

from .document import PARAGRAPH, QUOTE, Book

UPPER = "A-ZÁÉÍÓÚÑÜÇ"
LOWER = "a-záéíóúñüçàèêëîïôûœ"

# spelling patterns of each language that Spanish words don't have; a name's score is how many it shows
MARKERS = {
    "fr": r"eaux?$|aux$|eau|ou|oi(?!s)|gn[iy]|gny$|illon$|[aeiou]illes?$|eille?s?$|ée|ain(e|es|s)?$|ais$|ay$|"
          r"[^aeiouy]y$|^ch[aeou]|oyes$|ç|[êëîïôûœàè]|^saint$|(?<=[aeiou])[xt]$|ault|^gu[iy]$|ette?s?$|"
          r"elle$|ier$|eux$|que$|^jean|^jacq",
    "en": r"w|th|sh|ck|ph|oo|ee|ea[^u]|ff|ing$|son$|ton$|ley$|ey$|chae|^j[aeiou]|k|[^aeiou]y[^aeiou]|"
          r"ght|ce$|^wh",
    "it": r"^chi[aeou]|gi[aou]|ci[aou]|chi|ghi|gli|zz|cc[ei]|sc[ei]|etti$|ini$|elli$|ucci$|[^aeiouáéíóúl]i$|ze$|zio$",
    "de": r"sch|[üöäß]|mann$|berg$|stein$|tz|pf|burg$|chs|^zw|ei[dn]er$|^w[aeiou]|aus$|[^aeiou]er$",
    "pt": r"[ãõ]|ão|õe|ães|lh|nh|ç[aãoõu]|ões$",
}
_MARKERS = {lang: re.compile(pat) for lang, pat in MARKERS.items()}
# letters only one of these languages uses
UNIQUE = {"pt": "[ãõ]", "de": "[ßäö]", "fr": "[œêîûëèàâ]"}


# spellings Spanish words never have: a name must show one of these to count as foreign
# (letters Spanish doesn't use, foreign letter groups, endings no Spanish word has)
FOREIGN = re.compile(r"[wkß]|th|sh|ck|ph|oo|ee|ff|zz|ss|tt|pp|gg|bb|dd|mm|nn|hn|eill|[äöëïâêîôûœàèùçãõ]|ü(?![ei])|"
                     r"eau|aux$|ou|oi(?![sc])|ée|^s[^aeiouh]|sch|tz|pf|gn[iy]?$|gne$|lh|nh|[^aeiou]y[^aeiou]|"
                     r"[^aeiouy]y$|[^aeiouy]ay$|[cgpbfvhk]$|nt$|aines?$|elles?$|oyes$|ier$|chae|^chi[aeou]|"
                     r"gi[aou]|gli|cc[ei]|sc[ei]")


def origin_scores(name: str) -> Counter:
    """How strongly the spelling points to each foreign language (empty when it could be Spanish)."""
    low = name.lower()
    if not FOREIGN.search(low):
        return Counter()  # every letter group is possible in Spanish: Mauricio, Nazaret, José, Rafael
    if re.search(r"[áéíóúñ]", low) and not re.search(r"eaux?|ou|ée|ç|[ãõ]", low):
        return Counter()  # written the Spanish way: Dijón, Andrés, Martínez
    for lang, letters in UNIQUE.items():
        if re.search(letters, low):
            return Counter({lang: 10})
    scores = Counter({lang: len(pat.findall(low)) for lang, pat in _MARKERS.items()})
    scores = Counter({k: v for k, v in scores.items() if v})
    return scores or Counter({"?": 1})


def origin(name: str, prior: Counter | None = None) -> str:
    """The language a name's spelling comes from ('fr', 'en', 'it', 'de', 'pt'), or '' when it looks Spanish.

    A tie, or a name that is foreign without saying from where, is settled by `prior`: how many of
    the book's other names come from each language.
    """
    scores = origin_scores(name)
    if not scores:
        return ""
    prior = prior or Counter()
    if "?" in scores:
        return prior.most_common(1)[0][0] if prior else "en"
    return max(scores, key=lambda k: (scores[k], prior[k]))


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


def respell_rules(name: str, lang: str) -> str:
    """Spanish spelling from French or English spelling rules: the fallback when eSpeak isn't available."""
    if lang not in ("fr", "en"):
        return name
    s = name.lower()
    for pat, rep in (_FR if lang == "fr" else _EN):
        s = re.sub(pat, rep, s)
    s = s.lower()
    if lang == "fr" and not re.search(r"[áéíóú]", s) and len(re.findall(r"[aeiou]+", s)) > 1 and s[-1] in "aeiouns":
        # French stress falls on the last syllable; Spanish needs the accent mark to say so
        m = re.search(r"([aeiou])[^aeiou]*$", s)
        s = s[:m.start(1)] + _ACCENT[m.group(1)] + s[m.end(1):]
    return s[:1].upper() + s[1:]


# ---------------------------------------------------------------- sounds → Spanish spelling
# eSpeak's IPA, longest symbols first. Vowels are marked so stress can be placed on them.
_V = "V"
_IPA = [
    ("dʒ", "Y"), ("tʃ", "ch"), ("ts", "ts"), ("aɪ", "ai" + _V), ("eɪ", "ei" + _V), ("ɔɪ", "oi" + _V),
    ("aʊ", "au" + _V), ("oʊ", "o" + _V), ("əʊ", "o" + _V), ("ɐ̃ʊ̃", "aun" + _V), ("ɐ̃", "an" + _V),
    ("ɑ̃", "an" + _V), ("ɔ̃", "on" + _V), ("ɛ̃", "en" + _V), ("œ̃", "an" + _V), ("õ", "on" + _V), ("ẽ", "en" + _V),
    ("ĩ", "in" + _V), ("ũ", "un" + _V), ("ɪə", "ia" + _V), ("eə", "ea" + _V), ("ʊə", "ua" + _V),
    ("a", "a" + _V), ("ɑ", "a" + _V), ("ɐ", "a" + _V), ("æ", "a" + _V), ("ʌ", "a" + _V),
    ("e", "e" + _V), ("ɛ", "e" + _V), ("ə", "e" + _V), ("ɜ", "er" + _V), ("ɚ", "er" + _V), ("ø", "e" + _V),
    ("œ", "e" + _V), ("ɨ", "e" + _V), ("i", "i" + _V), ("ɪ", "i" + _V), ("y", "i" + _V), ("ʏ", "i" + _V),
    ("o", "o" + _V), ("ɔ", "o" + _V), ("ɒ", "o" + _V), ("u", "u" + _V), ("ʊ", "u" + _V), ("ɯ", "u" + _V),
    ("p", "p"), ("b", "b"), ("β", "b"), ("t", "t"), ("d", "d"), ("ð", "d"), ("k", "K"), ("ɡ", "G"), ("g", "G"),
    ("ɣ", "G"), ("f", "f"), ("v", "v"), ("s", "s"), ("z", "s"), ("ʃ", "ch"), ("ʒ", "Y"), ("θ", "z"),
    ("h", "j"), ("x", "j"), ("χ", "j"), ("ç", "j"), ("c", "K"), ("ɟ", "G"), ("m", "m"), ("n", "n"), ("ɲ", "ñ"),
    ("ŋk", "nK"), ("ŋɡ", "nG"), ("ŋ", "ng"), ("l", "l"), ("ɫ", "l"), ("ʎ", "ll"), ("r", "r"), ("ɾ", "r"), ("ʁ", "r"), ("ɹ", "r"), ("ʀ", "r"),
    ("j", "J"), ("w", "W"), ("ɥ", "W"),
]
_IGNORED = set("ːˑ̧ʲ̩̯-ˌ")


def spanish_spelling(ipa: str) -> str:
    """Write eSpeak IPA in Spanish spelling, with an accent mark where the stress needs one."""
    units, stress_next, i = [], False, 0   # units: (text, is_vowel, stressed)
    while i < len(ipa):
        ch = ipa[i]
        if ch == "ˈ":
            stress_next, i = True, i + 1
            continue
        if ch in _IGNORED or ch.isspace():
            i += 1
            continue
        for sym, out in _IPA:
            if ipa.startswith(sym, i):
                vowel = out.endswith(_V)
                units.append((out.rstrip(_V), vowel, vowel and stress_next))
                if vowel:
                    stress_next = False
                i += len(sym)
                break
        else:
            i += 1  # a symbol Spanish has no equivalent for
    # glides: between or before vowels a consonant (y, u/gu), elsewhere a vowel
    text, marks = "", []                   # marks: index in text of each vowel unit's first letter, stressed?
    for k, (t, vowel, stressed) in enumerate(units):
        nxt = units[k + 1] if k + 1 < len(units) else None
        if t == "J":
            t = "y" if (nxt and nxt[1] and (k == 0 or units[k - 1][1])) else "i"
        elif t == "W":
            t = "u"
        elif t == "K":
            t = "qu" if nxt and (nxt[0] == "J" or nxt[1] and nxt[0][:1] in "ei") else "c"
        elif t == "G":
            t = "gu" if nxt and (nxt[0] == "J" or nxt[1] and nxt[0][:1] in "ei") else "g"
        elif t == "Y":
            t = "y"
        if vowel:
            marks.append((len(text), stressed))
        text += t
    text = re.sub(r"(?<=[^aeiou])r(?=[^aeiou]|$)|(?<=[aeiou])r(?=$)", "r", text)
    text = re.sub(r"([bcdfgjkmnpstvz])\1", r"\1", text)          # no double consonants (keep ll, rr)
    text = re.sub(r"([aeiou])\1", r"\1", text)
    text = re.sub(r"(?<=[aeiou])r(?=[aeiou])", "r", text)
    return _accent(text, [m for m in marks if m[1]])


def _accent(word: str, stressed: list) -> str:
    """Put the accent mark Spanish needs for the stressed vowel group."""
    groups = [(m.start(), m.end()) for m in re.finditer(r"[aeiou]+", word)]
    if not groups or not stressed:
        return word
    pos = stressed[-1][0]
    target = next((g for g in groups if g[0] <= pos < g[1] or pos < g[0]), groups[-1])
    t = groups.index(target)
    # Spanish's own rule: words ending in a vowel, n or s stress the next-to-last group, others the last
    natural = len(groups) - 2 if word[-1] in "aeiouns" and len(groups) > 1 else len(groups) - 1
    if t == natural:
        return word
    a, b = target
    seg = word[a:b]
    k = next((j for j, c in enumerate(seg) if c in "aeo"), None)  # the strong vowel carries the mark
    if k is None:
        k = len(seg) - 1 if len(seg) > 1 and seg[0] in "iu" else 0
    return word[:a + k] + _ACCENT[seg[k]] + word[a + k + 1:]


ESPEAK_VOICE = {"fr": "fr", "en": "en-us", "it": "it", "de": "de", "pt": "pt"}


def espeak_phonemizer():
    """A function (lang, word) -> IPA from the eSpeak NG that comes with Piper, or None."""
    try:
        from piper.phonemize_espeak import EspeakPhonemizer
    except ImportError:
        return None
    ph = EspeakPhonemizer()

    def phonemize(lang: str, word: str) -> str:
        return "".join("".join(s) for s in ph.phonemize(ESPEAK_VOICE.get(lang, lang), word))
    return phonemize


FOREIGN_SOUNDS = {"fr": set("ɹʌɪʊθðæː"), "it": set("ɹʌæθð"), "de": set("ɹʌæθð"), "pt": set("ɹʌæθð")}


def respell(name: str, lang: str, phonemize=None) -> str:
    """Spanish spelling that sounds like the name said in its own language."""
    if phonemize is not None:
        try:
            ipa = phonemize(lang, name)
        except Exception:  # an eSpeak problem must not stop the book
            ipa = ""
        if ipa and not (set(ipa) & FOREIGN_SOUNDS.get(lang, set())):
            # (eSpeak sometimes reads an unknown word as English; then its sounds aren't the language's own)
            s = spanish_spelling(ipa)
            if s:
                return s[:1].upper() + s[1:]
    return respell_rules(name, lang)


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


def propose(book: Book, phonemize="auto") -> list[dict]:
    """[{name, origin, say, count}] for each foreign-looking name, most frequent first.

    phonemize: "auto" uses eSpeak when Piper is installed; None uses spelling rules only.
    """
    if not book.language.lower().startswith("es"):
        return []
    if phonemize == "auto":
        phonemize = espeak_phonemizer()
    names = find_names(book)
    # the book's clear cases (one language only) settle the doubtful ones
    prior = Counter()
    for name in names:
        sc = origin_scores(name)
        if len(sc) == 1 and "?" not in sc:
            prior[next(iter(sc))] += 1
    out = []
    for name, n in names.most_common():
        lang = origin(name, prior)
        if lang:
            say = respell(name, lang, phonemize)
            if say.lower() != name.lower():
                out.append({"name": name, "origin": lang, "say": say, "count": n})
    return out


__all__ = ["espeak_phonemizer", "find_names", "origin", "origin_scores", "propose", "respell", "respell_rules",
           "spanish_spelling"]
