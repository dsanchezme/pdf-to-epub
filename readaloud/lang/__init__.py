"""Language rules: how written text is turned into speakable text.

Each language provides abbreviations, number reading, Roman numeral reading,
the dialogue convention most books use, and a heuristic for words that a
voice trained on that language will probably mispronounce (foreign names,
Latin phrases). Everything is rule based and reported, so a reader can see
exactly what was changed and override it with a pronunciation lexicon.
"""

from __future__ import annotations

import re
from collections import Counter

from .numbers import (en_cardinal, en_ordinal, en_year, es_cardinal, es_ordinal, int_to_roman,
                      roman_to_int)

UPPER = "A-ZÁÉÍÓÚÜÑÀÈÌÒÙÂÊÎÔÛÄËÏÖÇ"
LOWER = "a-záéíóúüñàèìòùâêîôûäëïöç"
LETTER = UPPER + LOWER


class Language:
    code = "xx"
    note_label = "Note"
    dialogue_style = "quotes"  # "dash" (Spanish raya) or "quotes"
    abbreviations: dict[str, str] = {}
    name_titles: dict[str, str] = {}  # abbreviations only expanded before a capitalised name
    roman_keywords: set[str] = set()
    decimal = "."
    thousands = ","
    percent = "percent"
    and_word = "and"

    def __init__(self) -> None:
        self._abbr_re = _alternation(self.abbreviations)
        self._title_re = _alternation(self.name_titles, before_name=True)
        kw = "|".join(sorted(map(re.escape, self.roman_keywords), key=len, reverse=True)) or "(?!)"
        self._kw_roman_re = re.compile(rf"\b({kw})\s+([IVXLCDM]+)\b(?![{LETTER}])", re.I)

    # --------------------------------------------------------------- numbers
    def cardinal(self, n: int, apocope: bool = False) -> str:
        raise NotImplementedError

    def ordinal(self, n: int, feminine: bool = False) -> str:
        raise NotImplementedError

    def year(self, n: int) -> str:
        return self.cardinal(n)

    def regnal(self, n: int) -> str:
        return self.ordinal(n)

    def decimal_number(self, whole: str, frac: str) -> str:
        raise NotImplementedError

    def time(self, h: int, m: int) -> str:
        return f"{self.cardinal(h)} {self.cardinal(m) if m else ''}".strip()

    # --------------------------------------------------------------- pipeline
    def normalize(self, text: str, stats: Counter | None = None) -> str:
        """Rewrite one line of text into its spoken form."""
        stats = stats if stats is not None else Counter()
        text = text.replace("…", "...")
        text = re.sub(r"\.{4,}", "...", text)
        text = self.expand_abbreviations(text, stats)
        text = self.fix_caps(text, stats)
        text = self.expand_romans(text, stats)
        text = self.expand_numbers(text, stats)
        text = self.expand_symbols(text, stats)
        return re.sub(r"\s{2,}", " ", text).strip()

    def fix_caps(self, text: str, stats: Counter) -> str:
        """Lines in capitals (headings, title pages) are read as words, not letter by letter."""
        letters = [c for c in text if c.isalpha()]
        words = re.findall(rf"[{LETTER}]+", text)
        if len(letters) >= 2 and sum(c.isupper() for c in letters) / len(letters) > 0.85 \
                and any(len(w) > 1 and not re.fullmatch("[IVX]+", w) for w in words):
            stats["caps lines"] += 1

            def lower_word(m: re.Match) -> str:
                w = m.group(0)
                # keep chapter numerals (IV, XII) and initials ("M." before a name)
                if re.fullmatch("[IVX]+", w) and roman_to_int(w) or \
                        (len(w) == 1 and text[m.end(): m.end() + 1] == "."):
                    return w
                return w.lower()

            text = re.sub(rf"[{LETTER}]+", lower_word, text)
            text = re.sub(rf"^([^{LETTER}]*)([{LOWER}])", lambda m: m.group(1) + m.group(2).upper(), text)
        return text

    def expand_abbreviations(self, text: str, stats: Counter) -> str:
        def full(m: re.Match) -> str:
            stats[f"abbreviation {m.group(1)}"] += 1
            return self.abbreviations[m.group(1)]

        def title(m: re.Match) -> str:
            stats[f"abbreviation {m.group(1)}"] += 1
            return self.name_titles[m.group(1)]

        text = self._abbr_re.sub(full, text) if self.abbreviations else text

        # initialisms: "S. J." → "S J", "O.C.S.O." → "O C S O"
        def initials(m: re.Match) -> str:
            stats["initialisms"] += 1
            return " ".join(re.findall(f"[{UPPER}]", m.group(0)))

        text = re.sub(rf"(?<![{LETTER}])(?:[{UPPER}]\.\s?){{2,}}", lambda m: initials(m) + " ", text)

        # "S. Bernardo" → "san Bernardo", but "John P. Flanagan" keeps its middle initial
        def title_if_not_initial(m: re.Match) -> str:
            before = text[: m.start()].rstrip()
            prev = re.search(rf"([{LETTER}]+)$", before)
            if prev and prev.group(1)[0].isupper() and not re.search(r"[.!?:;—–\"“«(]\s*$", before[: prev.start()] or "."):
                return m.group(0)
            return title(m)

        text = self._title_re.sub(title_if_not_initial, text) if self.name_titles else text
        # single initial before a name: "M. Raymond" → "M Raymond"
        text = re.sub(rf"(?<![{LETTER}])([{UPPER}])\.\s+(?=[{UPPER}][{LETTER}])", r"\1 ", text)
        return re.sub(r" +([,;:.!?)])", r"\1", text)

    def expand_romans(self, text: str, stats: Counter) -> str:
        def kw(m: re.Match) -> str:
            n = roman_to_int(m.group(2))
            if n is None:
                return m.group(0)
            stats["roman numerals"] += 1
            return f"{m.group(1)} {self.cardinal(n)}"

        text = self._kw_roman_re.sub(kw, text)

        # regnal numbers after a capitalised name: "Luis XIV", "Pío X", "Henry VIII"
        def regnal(m: re.Match) -> str:
            n = roman_to_int(m.group(2))
            if n is None or (m.group(2) == "I" and not self.allow_regnal_i):
                return m.group(0)
            stats["roman numerals"] += 1
            return f"{m.group(1)} {self.regnal(n)}"

        text = re.sub(rf"\b([{UPPER}][{LOWER}]+)\s+([IVXL]+)\b(?![{LETTER}.]|\.\s+[{UPPER}])", regnal, text)

        # a line that is only a numeral (chapter number in a heading)
        m = re.fullmatch(r"\s*([IVXLCDM]+)\.?\s*", text)
        if m and roman_to_int(m.group(1)):
            stats["roman numerals"] += 1
            return self.cardinal(roman_to_int(m.group(1)))
        return text

    allow_regnal_i = True

    def expand_numbers(self, text: str, stats: Counter) -> str:
        t, d = re.escape(self.thousands), re.escape(self.decimal)

        def timefmt(m: re.Match) -> str:
            stats["times"] += 1
            return self.time(int(m.group(1)), int(m.group(2)))

        text = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", timefmt, text)
        text = self.expand_ordinals(text, stats)

        def num(m: re.Match) -> str:
            s = m.group(0)
            stats["numbers"] += 1
            if re.search(d + r"\d", s):
                whole, frac = re.split(d, s, maxsplit=1)
                return self.decimal_number(whole.replace(self.thousands, ""), frac)
            digits = s.replace(self.thousands, "")
            n = int(digits)
            after = text[m.end(): m.end() + 2]
            if len(digits) == 4 and 1000 <= n <= 2099 and self.thousands not in s:
                return self.year(n)
            # apocope before a word: "21 años" → "veintiún años"
            return self.cardinal(n, apocope=bool(re.match(rf"\s[{LETTER}]", after)))

        return re.sub(rf"(?<![\w{d}{t}])\d{{1,3}}(?:{t}\d{{3}})+(?:{d}\d+)?(?![\w])|(?<![\w{d}{t}])\d+(?:{d}\d+)?(?![\w])",
                      num, text)

    def expand_ordinals(self, text: str, stats: Counter) -> str:
        return text

    def expand_symbols(self, text: str, stats: Counter) -> str:
        text = re.sub(r"\s*%", " " + self.percent, text)
        text = re.sub(r"\s&\s", f" {self.and_word} ", text)
        # characters a voice would spell out or choke on
        text = re.sub(r"[*#_|~^<>{}\[\]\\]", " ", text)
        return text

    # --------------------------------------------------------------- analysis
    def looks_foreign(self, word: str) -> bool:
        return False


def _alternation(table: dict[str, str], before_name: bool = False) -> re.Pattern:
    keys = sorted(table, key=len, reverse=True)
    alt = "|".join(re.escape(k) for k in keys) or "(?!)"
    tail = rf"(?=\s+[{UPPER}])" if before_name else rf"(?![{LETTER}])"
    return re.compile(rf"(?<![{LETTER}.])({alt}){tail}")


class Spanish(Language):
    code = "es"
    note_label = "Nota"
    dialogue_style = "dash"
    decimal = ","
    thousands = "."
    percent = "por ciento"
    and_word = "y"
    abbreviations = {
        "Sr.": "señor", "Sra.": "señora", "Srta.": "señorita", "Sres.": "señores", "Sras.": "señoras",
        "Dr.": "doctor", "Dra.": "doctora", "Dres.": "doctores", "Dña.": "doña", "Dª": "doña",
        "Ud.": "usted", "Uds.": "ustedes", "Vd.": "usted", "Vds.": "ustedes", "Sto.": "santo", "Sta.": "santa",
        "Fr.": "fray", "Mons.": "monseñor", "Excmo.": "excelentísimo", "Excma.": "excelentísima",
        "Ilmo.": "ilustrísimo", "Ilma.": "ilustrísima", "Rvdo.": "reverendo", "Rvda.": "reverenda",
        "pág.": "página", "págs.": "páginas", "cap.": "capítulo", "caps.": "capítulos", "vol.": "volumen",
        "núm.": "número", "nº": "número", "n.º": "número", "etc.": "etcétera", "p. ej.": "por ejemplo",
        "ej.": "ejemplo", "aprox.": "aproximadamente", "a. C.": "antes de Cristo", "d. C.": "después de Cristo",
        "a.C.": "antes de Cristo", "d.C.": "después de Cristo", "J. C.": "Jesucristo", "J.C.": "Jesucristo",
        "N. del T.": "nota del traductor", "N. del E.": "nota del editor", "N. de la T.": "nota de la traductora",
        "km": "kilómetros", "kg": "kilos", "cm": "centímetros", "mm": "milímetros", "Avda.": "avenida",
        "c/": "calle", "art.": "artículo", "arts.": "artículos", "ed.": "edición", "trad.": "traducción",
    }
    name_titles = {"D.": "don", "S.": "san", "P.": "padre", "Hno.": "hermano", "Hna.": "hermana",
                   "Mr.": "míster", "Mrs.": "mises", "St.": "saint"}
    roman_keywords = {"capítulo", "capitulo", "parte", "libro", "tomo", "volumen", "siglo", "siglos", "acto",
                      "escena", "canto", "salmo", "lección", "sección", "artículo", "título", "anexo",
                      "apéndice"}

    def cardinal(self, n: int, apocope: bool = False) -> str:
        return es_cardinal(n, apocope)

    def ordinal(self, n: int, feminine: bool = False) -> str:
        return es_ordinal(n, feminine)

    def regnal(self, n: int) -> str:
        return es_ordinal(n) if n <= 10 else es_cardinal(n)

    def decimal_number(self, whole: str, frac: str) -> str:
        return f"{es_cardinal(int(whole or 0))} coma {' '.join(es_cardinal(int(c)) for c in frac) if frac.startswith('0') else es_cardinal(int(frac))}"

    def time(self, h: int, m: int) -> str:
        if m == 0:
            return es_cardinal(h)
        if m == 30:
            return f"{es_cardinal(h)} y media"
        if m == 15:
            return f"{es_cardinal(h)} y cuarto"
        return f"{es_cardinal(h)} y {es_cardinal(m)}"

    def expand_ordinals(self, text: str, stats: Counter) -> str:
        def ordm(m: re.Match) -> str:
            stats["ordinals"] += 1
            fem = m.group(2) in ("ª", "a")
            n = int(m.group(1))
            apoc = m.group(2) == "er"
            w = es_ordinal(n, fem)
            return w[:-1] if apoc and w.endswith("o") else w

        return re.sub(r"\b(\d{1,3})\.?(º|ª|°(?=\s*[a-záéíóú])|er|ra|do|da|to|ta|vo|va|no|na|mo|ma)(?![\w])",
                      ordm, text)

    def expand_symbols(self, text: str, stats: Counter) -> str:
        text = super().expand_symbols(text, stats)
        text = re.sub(r"(\d)\s*°\s*C\b", r"\1 grados", text)
        text = re.sub(r"€", " euros", text)
        return text

    _FOREIGN = re.compile(r"[wk]|th|(?<!de)sh|ph|ck|eau|aux|eux|ou[^s]?$|tz|gh|^y[^aeiouáéíóú]|[^aeiouáéíóú]y[^aeiouáéíóú]"
                          r"|[^aeiouáéíóúdlnrszjxy]$|ç|[àèìòùâêîôûë]")

    def looks_foreign(self, word: str) -> bool:
        w = word.lower()
        return len(w) > 2 and bool(self._FOREIGN.search(w))


class English(Language):
    code = "en"
    note_label = "Note"
    dialogue_style = "quotes"
    allow_regnal_i = False  # "I" is a pronoun far more often than a regnal number
    abbreviations = {
        "Mr.": "Mister", "Mrs.": "Missus", "Ms.": "Miz", "Dr.": "Doctor", "Prof.": "Professor",
        "Rev.": "Reverend", "Fr.": "Father", "Jr.": "Junior", "Sr.": "Senior", "Mt.": "Mount",
        "vs.": "versus", "etc.": "et cetera", "e.g.": "for example", "i.e.": "that is", "pp.": "pages",
        "approx.": "approximately", "Vol.": "Volume", "vol.": "volume", "No.": "Number", "Ch.": "Chapter",
        "ch.": "chapter", "Gen.": "General", "Col.": "Colonel", "Capt.": "Captain", "Lt.": "Lieutenant",
        "Sgt.": "Sergeant", "Gov.": "Governor", "Sen.": "Senator", "Rep.": "Representative",
        "B.C.": "B C", "A.D.": "A D", "a.m.": "A M", "p.m.": "P M",
    }
    name_titles = {"St.": "Saint"}
    roman_keywords = {"chapter", "part", "book", "volume", "act", "scene", "canto", "psalm", "section",
                      "appendix", "article", "world war"}
    percent = "percent"
    and_word = "and"

    def cardinal(self, n: int, apocope: bool = False) -> str:
        return en_cardinal(n)

    def ordinal(self, n: int, feminine: bool = False) -> str:
        return en_ordinal(n)

    def year(self, n: int) -> str:
        return en_year(n)

    def regnal(self, n: int) -> str:
        return "the " + en_ordinal(n)

    def decimal_number(self, whole: str, frac: str) -> str:
        return f"{en_cardinal(int(whole or 0))} point {' '.join(en_cardinal(int(c)) for c in frac)}"

    def time(self, h: int, m: int) -> str:
        if m == 0:
            return f"{en_cardinal(h)} o'clock"
        return f"{en_cardinal(h)} {'oh-' + en_cardinal(m) if m < 10 else en_cardinal(m)}"

    def expand_ordinals(self, text: str, stats: Counter) -> str:
        def ordm(m: re.Match) -> str:
            stats["ordinals"] += 1
            return en_ordinal(int(m.group(1)))

        return re.sub(r"\b(\d+)(st|nd|rd|th)\b", ordm, text)

    def expand_symbols(self, text: str, stats: Counter) -> str:
        return super().expand_symbols(text, stats)

    def normalize(self, text: str, stats: Counter | None = None) -> str:
        # money first, before the decimal point is read as "point"
        text = re.sub(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)\.(\d\d)\b", r"\1 dollars \2 cents", text)
        text = re.sub(r"£\s?(\d{1,3}(?:,\d{3})+|\d+)\.(\d\d)\b", r"\1 pounds \2 pence", text)
        text = re.sub(r"\$\s?(\d{1,3}(?:,\d{3})+|\d+)", r"\1 dollars", text)
        text = re.sub(r"£\s?(\d{1,3}(?:,\d{3})+|\d+)", r"\1 pounds", text)
        return super().normalize(text, stats)

    def looks_foreign(self, word: str) -> bool:
        return bool(re.search(r"[áéíóúñàèìòùâêîôûäëïöüç]", word.lower()))


LANGUAGES = {"es": Spanish, "en": English}


def get_language(code: str) -> Language:
    base = (code or "en").split("-")[0].lower()
    if base not in LANGUAGES:
        raise ValueError(f"language '{code}' is not supported yet (supported: {', '.join(sorted(LANGUAGES))})")
    return LANGUAGES[base]()


__all__ = ["Language", "Spanish", "English", "get_language", "LANGUAGES", "roman_to_int", "int_to_roman"]
