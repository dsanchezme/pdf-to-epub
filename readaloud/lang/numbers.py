"""Number verbalisation for the supported languages (no external dependencies)."""

from __future__ import annotations

# ---------------------------------------------------------------- Spanish
_ES_UNITS = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez",
             "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete", "dieciocho",
             "diecinueve", "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro", "veinticinco",
             "veintiséis", "veintisiete", "veintiocho", "veintinueve"]
_ES_TENS = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta", 70: "setenta", 80: "ochenta",
            90: "noventa"}
_ES_HUNDREDS = {100: "ciento", 200: "doscientos", 300: "trescientos", 400: "cuatrocientos", 500: "quinientos",
                600: "seiscientos", 700: "setecientos", 800: "ochocientos", 900: "novecientos"}


def _es_below_1000(n: int) -> str:
    if n == 100:
        return "cien"
    parts = []
    h, r = divmod(n, 100)
    if h:
        parts.append(_ES_HUNDREDS[h * 100])
    if r:
        if r < 30:
            parts.append(_ES_UNITS[r])
        else:
            t, u = divmod(r, 10)
            parts.append(_ES_TENS[t * 10] + (f" y {_ES_UNITS[u]}" if u else ""))
    return " ".join(parts)


def _es_apocope(words: str) -> str:
    """'uno' → 'un' before a noun or a larger unit ('veintiún años', 'un millón')."""
    if words.endswith("veintiuno"):
        return words[:-9] + "veintiún"
    if words.endswith("uno"):
        return words[:-3] + "un"
    return words


def es_cardinal(n: int, apocope: bool = False) -> str:
    if n < 0:
        return "menos " + es_cardinal(-n, apocope)
    if n == 0:
        return "cero"
    out = []
    for value, sing, plur in ((10**12, "un billón", "billones"), (10**6, "un millón", "millones")):
        big, n = divmod(n, value)
        if big:
            out.append(sing if big == 1 else f"{_es_apocope(es_cardinal(big))} {plur}")
    th, n = divmod(n, 1000)
    if th:
        out.append("mil" if th == 1 else f"{_es_apocope(_es_below_1000(th))} mil")
    if n:
        out.append(_es_below_1000(n))
    words = " ".join(out)
    return _es_apocope(words) if apocope else words


_ES_ORD = {1: "primero", 2: "segundo", 3: "tercero", 4: "cuarto", 5: "quinto", 6: "sexto", 7: "séptimo",
           8: "octavo", 9: "noveno", 10: "décimo", 11: "undécimo", 12: "duodécimo", 20: "vigésimo",
           30: "trigésimo", 40: "cuadragésimo", 50: "quincuagésimo", 60: "sexagésimo", 70: "septuagésimo",
           80: "octogésimo", 90: "nonagésimo", 100: "centésimo"}


def es_ordinal(n: int, feminine: bool = False, apocope: bool = False) -> str:
    if n in _ES_ORD:
        w = _ES_ORD[n]
    elif 13 <= n <= 99:
        t, u = divmod(n, 10)
        w = f"{_ES_ORD[t * 10]} {_ES_ORD[u]}"
    else:
        return es_cardinal(n)  # large ordinals are read as cardinals in everyday Spanish
    if feminine:
        w = " ".join(x[:-1] + "a" if x.endswith("o") else x for x in w.split())
    elif apocope and w.endswith(("primero", "tercero")):
        w = w[:-1]
    return w


# ---------------------------------------------------------------- English
_EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
             "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _en_below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(f"{_EN_UNITS[h]} hundred")
    if r:
        if r < 20:
            parts.append(_EN_UNITS[r])
        else:
            t, u = divmod(r, 10)
            parts.append(_EN_TENS[t] + (f"-{_EN_UNITS[u]}" if u else ""))
    return " ".join(parts)


def en_cardinal(n: int) -> str:
    if n < 0:
        return "minus " + en_cardinal(-n)
    if n == 0:
        return "zero"
    out = []
    for value, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        big, n = divmod(n, value)
        if big:
            out.append(f"{_en_below_1000(big)} {name}")
    if n:
        out.append(_en_below_1000(n))
    return " ".join(out)


_EN_ORD_IRREG = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                 "nine": "ninth", "twelve": "twelfth"}


def en_ordinal(n: int) -> str:
    words = en_cardinal(n)
    head, sep, last = words.rpartition(" ")
    pre, dash, lastw = last.rpartition("-")
    if lastw in _EN_ORD_IRREG:
        lastw = _EN_ORD_IRREG[lastw]
    elif lastw.endswith("y"):
        lastw = lastw[:-1] + "ieth"
    else:
        lastw += "th"
    return head + sep + pre + dash + lastw


def en_year(n: int) -> str:
    if 2000 <= n <= 2009:
        return en_cardinal(n)
    if 1000 <= n <= 2099 and n % 100 == 0:
        return f"{en_cardinal(n // 100)} hundred"
    if 1000 <= n <= 2099:
        hi, lo = divmod(n, 100)
        return f"{en_cardinal(hi)} {'oh-' + en_cardinal(lo) if lo < 10 else en_cardinal(lo)}"
    return en_cardinal(n)


# ---------------------------------------------------------------- Roman numerals
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_to_int(s: str) -> int | None:
    s = s.upper()
    if not s or any(c not in _ROMAN for c in s):
        return None
    total, prev = 0, 0
    for c in reversed(s):
        v = _ROMAN[c]
        total += -v if v < prev else v
        prev = max(prev, v)
    return total if int_to_roman(total) == s else None  # reject malformed numerals like "IIII" or "VX"


def int_to_roman(n: int) -> str:
    out = []
    for v, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
                   (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out.append(sym)
            n -= v
    return "".join(out)
