"""Spanish respelling of French names, so a Spanish voice says them close to the original.

Ordered spelling rules (French spelling -> Spanish spelling) plus final stress. A proposal for the
reader to check by ear, not a phonetic transcription.
"""
import re

RULES = [
    (r"eaux?$", "ó"), (r"aux?$", "ó"), (r"eau", "o"), (r"au", "o"), (r"ou", "u"), (r"oi", "ua"),
    (r"^saint$", "san"), (r"ain$", "én"), (r"ains?$", "én"), (r"aines?$", "én"), (r"ais?$", "é"), (r"ai", "e"),
    (r"ey$", "É"), (r"ay$", "É"), (r"oyes$", "uá"), (r"oy", "ua"), (r"ées?$", "É"), (r"é", "É"), (r"è", "e"),
    (r"(?<=[aeiou])illes?$", "IY"), (r"(?<=[aeiou])ill", "IY"), (r"ill", "iY"),
    (r"elles?$", "el"), (r"gn", "ñ"), (r"ch", "SH"), (r"eu", "e"), (r"qu", "k"), (r"gu(?=[ei])", "G"),
    (r"c(?=[eiy])", "S"), (r"ç", "S"), (r"g(?=[eiy])", "Y"), (r"j", "Y"), (r"y$", "í"), (r"y", "i"),
    (r"z", "S"), (r"(?<=[aeiouí])(nts|nt|ts|t|x|d|s|z|rs)$", ""), (r"(?<=[^aeiou])es$", ""),
    (r"(?<=[^aeiou])e$", ""), (r"h", ""), (r"ll", "l"), (r"(.)\1", r"\1"),
]
ACCENT = dict(zip("aeiou", "áéíóú"))


def respell_french(name: str) -> str:
    s = name.lower()
    for pat, rep in RULES:
        s = re.sub(pat, rep, s)
    s = s.lower()
    # French stress falls on the last syllable; mark it where Spanish wouldn't put it there by itself
    if not re.search(r"[áéíóú]", s) and len(re.findall(r"[aeiou]+", s)) > 1 and s[-1] in "aeiouns":
        m = re.search(r"([aeiou])[^aeiou]*$", s)
        s = s[:m.start(1)] + ACCENT[m.group(1)] + s[m.end(1):]
    return s[:1].upper() + s[1:]


EN_RULES = [(r"ff", "f"), (r"^geo", "ye"), (r"ey$", "i"), (r"^h", "j"), (r"w", "u"), (r"th", "z"), (r"y$", "i"),
            (r"(?<=[aeiou])u(?=[aeiou])", "u")]


def respell_english(name: str) -> str:
    s = name.lower()
    for pat, rep in EN_RULES:
        s = re.sub(pat, rep, s)
    return s[:1].upper() + s[1:]


def respell(name: str, origin: str) -> str:
    if re.search(r"[áíóúñ]", name):  # already written the Spanish way (Dijón)
        return name
    if origin == "french":
        return respell_french(name)
    if origin == "english":
        return respell_english(name)
    return name
