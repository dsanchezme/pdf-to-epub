"""Proofreading pass: flag likely errors in the book's text and propose fixes.

Nothing is changed automatically. Every finding becomes a proposed correction
(`{"find", "replace", "apply": false}`) in `suggested-config.json`; the user
sets `"apply": true` on the ones they accept and converts again.

Two kinds of checks run:

* Built-in checks (pure Python, always available). They combine a few
  language rules with statistics measured on the book itself, e.g. a word that
  is almost always lowercase in this book but appears capitalized right after a
  word with no punctuation in between ("…la mano de Guy Pero Guy estaba…"),
  which usually means a period was lost.
* LanguageTool (free, open source, runs locally on Java). Spelling, grammar
  and punctuation rules for Spanish, English and 30+ other languages. Spelling
  hits on names and words the author uses repeatedly are filtered out using the
  book's own vocabulary.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

LT_VERSION = "6.5"
LT_URL = f"https://languagetool.org/download/LanguageTool-{LT_VERSION}.zip"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "reading-tools"

WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)

# LanguageTool categories that are about style or typography rather than errors,
# or that misfire on literary text (dialogue dashes, quotes, ellipses).
DEFAULT_DISABLED_CATEGORIES = ["TYPOGRAPHY", "STYLE", "REDUNDANCY", "REPETITIONS_STYLE", "CREATIVE_WRITING",
                               "PLAIN_ENGLISH", "WIKIPEDIA", "SEMANTICS"]
# Spelling reforms (e.g. the RAE 2010 rules: "sólo" → "solo", "éste" → "este",
# "rió" → "rio"). Older books follow the norm of their time, so these are only
# reported when `proofread.modernize` is true.
MODERNIZE_CATEGORIES = ["CAMBIOS_NORMA"]
MODERNIZE_RULES = ["SOLO", "ESTE_ESE_AQUEL_NOTILDE", "MONOSILABOS", "GUION_TILDE"]

DEFAULT_DISABLED_RULES = ["WHITESPACE_RULE", "COMMA_PARENTHESIS_WHITESPACE", "UPPERCASE_SENTENCE_START",
                          "DOUBLE_PUNCTUATION", "UNPAIRED_BRACKETS", "EN_UNPAIRED_BRACKETS", "EN_QUOTES",
                          "ES_UNPAIRED_BRACKETS", "ES_QUESTION_MARK", "PUNTO_EN_ABREVIATURAS",
                          "MORFOLOGIK_RULE_EN_GB", "EN_UNPAIRED_QUOTES"]

# Spanish prepositions that take the prepositional pronoun "ti" ("para ti").
ES_TI_PREPOSITIONS = {"a", "ante", "bajo", "contra", "de", "desde", "en", "hacia", "hasta", "para", "por",
                      "sin", "sobre", "tras", "mediante", "durante"}


@dataclass
class Paragraph:
    file: str
    title: str
    index: int
    text: str


@dataclass
class Finding:
    id: str
    source: str  # builtin | languagetool
    rule: str
    category: str
    message: str
    chapter: str
    context: str
    find: str
    replace: str
    suggestions: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ helpers
def collect_paragraphs(files) -> list[Paragraph]:
    """Plain text of every paragraph-like element of the rendered book."""
    out = []
    for f in files:
        body = f.html.split("<body", 1)[-1]
        for i, m in enumerate(re.finditer(r"<(p|h[1-6]|li)\b[^>]*>(.*?)</\1>", body, re.S)):
            inner = re.sub(r"<br\s*/?>", "\n", m.group(2))
            inner = re.sub(r'<a [^>]*class="noteref"[^>]*>.*?</a>', "", inner)  # note markers
            inner = re.sub(r'<a [^>]*class="back"[^>]*>.*?</a>', "", inner)
            text = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
            if text:
                out.append(Paragraph(f.name, f.title, i, text))
    return out


def _snippet(text: str, start: int, end: int, words: int = 2) -> tuple[int, int]:
    """Expand [start, end) to whole words plus `words` neighbours on each side
    (within the same line), so the `find` string is specific enough to be unique."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    toks = [(m.start(), m.end()) for m in re.finditer(r"\S+", text[line_start:line_end])]
    toks = [(a + line_start, b + line_start) for a, b in toks]
    inside = [i for i, (a, b) in enumerate(toks) if b >= start and a <= end]
    if not inside:
        return start, end
    i0 = max(0, inside[0] - words)
    i1 = min(len(toks) - 1, inside[-1] + words)
    return min(toks[i0][0], start), max(toks[i1][1], end)


def _context(text: str, start: int, end: int, width: int = 45) -> str:
    a, b = max(0, start - width), min(len(text), end + width)
    return ("…" if a else "") + text[a:start] + "⟦" + text[start:end] + "⟧" + text[end:b] + ("…" if b < len(text) else "")


def _proposal(p: Paragraph, start: int, end: int, replacement: str) -> tuple[str, str]:
    s, e = _snippet(p.text, start, end)
    find = p.text[s:e]
    replace = p.text[s:start] + replacement + p.text[end:e]
    return find, replace


# --------------------------------------------------------------- built-in
def builtin_checks(paras: list[Paragraph], lang: str, ignore: set[str]) -> list[dict]:
    # Book statistics: how each word is normally written, which words open
    # sentences and which words can close one.
    lower_count: Counter = Counter()
    cap_mid: Counter = Counter()
    starts: Counter = Counter()
    ends: Counter = Counter()
    total: Counter = Counter()
    for p in paras:
        ws = list(WORD_RE.finditer(p.text))
        for k, m in enumerate(ws):
            w = m.group(0)
            lw = w.lower()
            total[lw] += 1
            if w.islower():
                lower_count[w] += 1
            elif w[0].isupper() and w[1:].islower():
                if _after_word(p.text, m.start()):
                    cap_mid[lw] += 1
                elif _sentence_start(p.text, m.start()):
                    starts[lw] += 1
            if re.match(r"\s*[.!?…]", p.text[m.end():]):
                ends[lw] += 1

    found = []
    for p in paras:
        words = list(WORD_RE.finditer(p.text))
        for k, m in enumerate(words):
            w = m.group(0)
            if w in ignore or w.lower() in ignore:
                continue
            prev = words[k - 1] if k else None

            # 1. a normally-lowercase word capitalized mid-sentence: probably a lost period
            if (prev is not None and len(w) > 1 and w[0].isupper() and w[1:].islower()
                    and _after_word(p.text, m.start())):
                lw = w.lower()
                pw = prev.group(0).lower()
                # the word is normally lowercase, often opens sentences, is (almost)
                # never capitalized mid-sentence, and the previous word can end one
                if (lower_count[lw] >= 10 and starts[lw] >= 3
                        and cap_mid[lw] <= max(2, 0.02 * lower_count[lw])
                        and ends[pw] >= max(1, 0.03 * total[pw])):
                    find, rep = _proposal(p, prev.end(), prev.end(), ".")
                    found.append(dict(rule="MISSING_SENTENCE_BREAK", category="PUNCTUATION",
                                      message=f"“{w}” is lowercase {lower_count[lw]} times in this book but "
                                              f"capitalized here with no punctuation before it: a period may be missing.",
                                      para=p, start=prev.start(), end=m.end(), find=find, replace=rep,
                                      suggestions=[p.text[prev.start():prev.end()] + ". " + w]))

            # 2. doubled word ("de de", "the the")
            if prev is not None and w.lower() == prev.group(0).lower() and \
                    re.fullmatch(r"\s+", p.text[prev.end():m.start()]) and lower_count[w.lower()] >= 3:
                find, rep = _proposal(p, prev.end(), m.end(), "")
                found.append(dict(rule="DOUBLED_WORD", category="TYPOS",
                                  message=f"The word “{w}” is repeated.", para=p, start=prev.start(),
                                  end=m.end(), find=find, replace=rep, suggestions=[w]))

            # 3. Spanish: "ti" is only used after a preposition ("para ti"); otherwise "tú"
            if lang == "es" and w.lower() == "ti":
                pw = _strip_accents(prev.group(0).lower()) if prev is not None else ""
                # accent-insensitive so a mistyped preposition ("hacía ti") still counts
                if pw not in ES_TI_PREPOSITIONS and pw != "entre":
                    fix = "Tú" if w[0].isupper() else "tú"
                    if pw == "con":
                        find, rep = _proposal(p, prev.start(), m.end(), "contigo")
                        sug = ["contigo"]
                    else:
                        find, rep = _proposal(p, m.start(), m.end(), fix)
                        sug = [fix]
                    found.append(dict(rule="ES_TI_TU", category="GRAMMAR",
                                      message="“ti” is only used after a preposition (“para ti”); "
                                              "as a subject it is “tú”.",
                                      para=p, start=m.start(), end=m.end(), find=find, replace=rep,
                                      suggestions=sug))
    return found


def _strip_accents(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _sentence_start(text: str, pos: int) -> bool:
    before = text[:pos].rstrip(" \"'“”«»¡¿(—–-")
    return not before or before[-1] in ".!?…:\n"


def _after_word(text: str, pos: int) -> bool:
    """True when only spaces separate `pos` from a preceding letter (no punctuation,
    quote, dash or line break that could start a sentence)."""
    i = pos - 1
    while i >= 0 and text[i] == " ":
        i -= 1
    return i >= 0 and i < pos - 1 and text[i].isalpha()


# ----------------------------------------------------------- LanguageTool
class LanguageTool:
    """A local LanguageTool HTTP server (or a self-hosted URL)."""

    def __init__(self, location: str | None = None, download: bool = True):
        self.proc = None
        self.url = None
        self.location = location or os.environ.get("LANGUAGETOOL") or os.environ.get("LANGUAGETOOL_HOME")
        self.download = download
        self.error = ""

    def __enter__(self):
        try:
            self.start()
        except Exception as e:  # report, don't fail the conversion
            self.error = str(e)
            self.close()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None

    @property
    def available(self) -> bool:
        return self.url is not None

    def start(self):
        loc = self.location
        if loc and loc.startswith(("http://", "https://")):
            self.url = loc.rstrip("/")
            return
        classpath = _find_classpath(Path(loc)) if loc else None
        if classpath is None:
            cached = CACHE_DIR / f"LanguageTool-{LT_VERSION}"
            classpath = _find_classpath(cached)
            if classpath is None and self.download:
                _download(cached)
                classpath = _find_classpath(cached)
        if classpath is None:
            raise RuntimeError("LanguageTool not found; pass --languagetool <folder|url> or set LANGUAGETOOL_HOME")
        java = shutil.which("java")
        if not java:
            raise RuntimeError("Java is required to run LanguageTool locally (install a free JDK/JRE 17+)")
        port = _free_port()
        self.proc = subprocess.Popen(
            [java, "-Xmx1g", "-cp", classpath, "org.languagetool.server.HTTPServer", "--port", str(port),
             "--allow-origin", "*"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        url = f"http://127.0.0.1:{port}"
        for _ in range(120):
            if self.proc.poll() is not None:
                raise RuntimeError("LanguageTool server exited during start-up")
            try:
                urllib.request.urlopen(url + "/v2/languages", timeout=2).read()
                self.url = url
                return
            except OSError:
                time.sleep(0.5)
        raise RuntimeError("LanguageTool server did not start in time")

    def check(self, text: str, lang: str, disabled_rules: list[str], disabled_categories: list[str]) -> list[dict]:
        data = urllib.parse.urlencode({
            "text": text, "language": lang, "disabledRules": ",".join(disabled_rules),
            "disabledCategories": ",".join(disabled_categories)}).encode()
        req = urllib.request.Request(self.url + "/v2/check", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read().decode("utf-8"))["matches"]


def _find_classpath(path: Path) -> str | None:
    if not path or not path.exists():
        return None
    if path.is_file() and path.suffix == ".jar":
        return str(path)
    server = next(path.rglob("languagetool-server.jar"), None)
    if server is not None:
        return str(server)
    if any(path.glob("languagetool-server-*.jar")):
        return str(path / "*")  # folder of jars (e.g. from Maven)
    return None


def _download(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f"LanguageTool-{LT_VERSION}.zip"
    print(f"Downloading LanguageTool {LT_VERSION} (~250 MB, one time) to {target.parent} …")
    urllib.request.urlretrieve(LT_URL, tmp)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(target.parent)
    tmp.unlink(missing_ok=True)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def languagetool_checks(lt: LanguageTool, paras: list[Paragraph], lang: str, settings: dict,
                        vocab: Counter, ignore: set[str]) -> list[dict]:
    disabled_rules = DEFAULT_DISABLED_RULES + settings.get("disabled_rules", [])
    disabled_cats = DEFAULT_DISABLED_CATEGORIES + settings.get("disabled_categories", [])
    if not settings.get("modernize", False):
        disabled_rules += MODERNIZE_RULES
        disabled_cats += MODERNIZE_CATEGORIES
    found = []
    # send the book in chunks of whole paragraphs
    chunk, offsets, size = [], [], 0

    def flush():
        nonlocal chunk, offsets, size
        if not chunk:
            return
        text = "\n\n".join(p.text for p in chunk)
        matches = lt.check(text, lang, disabled_rules, disabled_cats)
        # several unknown words close together are a foreign phrase (Latin, French…)
        typo_pos = [m["offset"] for m in matches if m["rule"]["category"]["id"] == "TYPOS"]
        for m in matches:
            if m["rule"]["category"]["id"] == "TYPOS" and \
                    sum(1 for o in typo_pos if abs(o - m["offset"]) < 40) >= 2:
                continue
            pos = m["offset"]
            # locate the paragraph
            k = max(i for i, o in enumerate(offsets) if o <= pos)
            p, start = chunk[k], pos - offsets[k]
            end = start + m["length"]
            if end > len(p.text):
                continue
            word = p.text[start:end]
            cat = m["rule"]["category"]["id"]
            if cat == "TYPOS" and _skip_spelling(word, vocab, ignore, lang):
                continue
            if word in ignore:
                continue
            reps = [r["value"] for r in m.get("replacements", [])[:5]]
            if not reps:
                find, rep = _proposal(p, start, end, word)
            else:
                find, rep = _proposal(p, start, end, reps[0])
            found.append(dict(rule=m["rule"]["id"], category=cat, message=m["message"], para=p, start=start,
                              end=end, find=find, replace=rep, suggestions=reps))
        chunk, offsets, size = [], [], 0

    for p in paras:
        if size + len(p.text) > 20000:
            flush()
        offsets.append(size)
        chunk.append(p)
        size += len(p.text) + 2
    flush()
    return found


# Spanish diminutive/augmentative/pejorative endings: dictionaries miss most
# derived forms ("senderito", "agujerito", "bichejo").
ES_DERIVED = re.compile(r"(?:ecit|cit|it|ecill|cill|ill|uel|ich|ej|ot|ón|on)(?:o|a|os|as)$|(?:ones|ona|onas)$")


def _skip_spelling(word: str, vocab: Counter, ignore: set[str], lang: str = "") -> bool:
    """Spelling hits that are almost certainly intentional: names (capitalized),
    foreign or archaic words the author uses more than once, numbers, and
    derived forms of words the book already uses."""
    if not word or any(c.isdigit() for c in word):
        return True
    if word[0].isupper():
        return True
    lw = word.lower()
    if vocab[lw] >= 2 or lw in ignore:
        return True
    if lang == "es":
        m = ES_DERIVED.search(lw)
        if m:
            stem = _strip_accents(lw[:m.start()])
            plain_vocab = _plain_vocab(vocab)
            if any(stem + end in plain_vocab for end in ("o", "a", "e", "os", "as", "es", "")) and len(stem) >= 3:
                return True
    return False


_PLAIN_CACHE: dict[int, set[str]] = {}


def _plain_vocab(vocab: Counter) -> set[str]:
    key = id(vocab)
    if key not in _PLAIN_CACHE:
        _PLAIN_CACHE.clear()
        _PLAIN_CACHE[key] = {_strip_accents(w) for w in vocab}
    return _PLAIN_CACHE[key]


# ------------------------------------------------------------------- main
def proofread(files, lang: str, config: dict, languagetool: str | None = None,
              download: bool = True) -> dict:
    settings = config.get("proofread", {}) or {}
    ignore = set(settings.get("ignore_words", []))
    paras = collect_paragraphs(files)
    vocab: Counter = Counter(w.lower() for p in paras for w in WORD_RE.findall(p.text))
    lang = lang.split("-")[0]

    raw = builtin_checks(paras, lang, ignore)
    lt_status = "disabled"
    if settings.get("languagetool", True):
        with LanguageTool(languagetool, download=settings.get("download", download)) as lt:
            if lt.available:
                raw += languagetool_checks(lt, paras, lang, settings, vocab, ignore)
                lt_status = "ok"
            else:
                lt_status = f"unavailable: {lt.error}"

    # de-duplicate (same place found by two checks) and number the findings
    seen = set()
    findings: list[Finding] = []
    for r in sorted(raw, key=lambda r: (r["para"].file, r["para"].index, r["start"])):
        key = (r["para"].file, r["para"].index, r["start"], r["end"])
        if key in seen:
            continue
        seen.add(key)
        p = r["para"]
        findings.append(Finding(
            id=f"P{len(findings) + 1:04d}", source="builtin" if r["rule"] in BUILTIN_RULES else "languagetool",
            rule=r["rule"], category=r["category"], message=r["message"], chapter=p.title,
            context=_context(p.text, r["start"], r["end"]), find=r["find"], replace=r["replace"],
            suggestions=r["suggestions"]))

    return {
        "language": lang,
        "languagetool": lt_status,
        "paragraphs_checked": len(paras),
        "counts": dict(Counter(f.category for f in findings)),
        "findings": [asdict(f) for f in findings],
    }


BUILTIN_RULES = {"MISSING_SENTENCE_BREAK", "DOUBLED_WORD", "ES_TI_TU"}


def corrections_from(result: dict) -> list[dict]:
    """Proposed corrections for suggested-config.json (never pre-approved)."""
    out = []
    for f in result.get("findings", []):
        if f["find"] == f["replace"]:
            continue
        out.append({"id": f["id"], "find": f["find"], "replace": f["replace"], "apply": False,
                    "why": f"{f['rule']}: {f['message']}"[:200]})
    return out
