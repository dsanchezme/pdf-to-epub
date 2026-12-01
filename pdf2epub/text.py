"""Inline text rendering: join lines, undo end-of-line hyphenation, map font
styles to semantic markup and link footnote markers."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from .extract import Line

HYPHENS = "-\u2010\u2011\u00ad"
LOWER_START = re.compile(r"^[a-záéíóúüñàèìòùâêîôûçäëïöœæßãõ]")


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    note: str | None = None  # note id if this run is a note marker
    label: str = ""


class Stats:
    """Counters that feed the analysis report, plus the document's own vocabulary
    used to decide whether a hyphen at a line end splits a word or a compound."""

    def __init__(self, vocab: set[str] | None = None, hyphenated: set[str] | None = None):
        self.vocab = vocab or set()
        self.hyphenated = hyphenated or set()
        self.dehyphenated: dict[str, int] = {}
        self.kept_hyphen: dict[str, int] = {}
        self.uncertain: dict[str, int] = {}
        self.unmatched_markers = 0


WORD_RE = re.compile(r"[^\W\d_]+(?:[-\u2010\u2011][^\W\d_]+)*")


def build_vocabulary(lines: list[Line]) -> tuple[set[str], set[str]]:
    """Words seen inside lines (never at a line break) and in-line hyphenated compounds."""
    vocab: set[str] = set()
    hyph: set[str] = set()
    prev_cut = False
    for ln in lines:
        words = WORD_RE.findall(ln.text)
        cut = ln.text.rstrip().endswith(tuple(HYPHENS))
        # words split by a line-end hyphen are not evidence: skip both halves
        if prev_cut and words:
            words = words[1:]
        if cut and words:
            words = words[:-1]
        prev_cut = cut
        for w in words:
            lw = w.lower()
            if any(h in lw for h in HYPHENS):
                hyph.add(lw.replace("\u2010", "-").replace("\u2011", "-"))
                for part in re.split(r"[-\u2010\u2011]", lw):
                    vocab.add(part)
            else:
                vocab.add(lw)
    return vocab, hyph


def line_runs(ln: Line, note_lookup, keep_bold=True) -> list[Run]:
    runs: list[Run] = []
    for i, s in enumerate(ln.spans):
        if i in ln.marker_spans:
            label = s.text.strip().strip("()[].)")
            nid = note_lookup(ln.page, label)
            runs.append(Run("", note=nid, label=label or s.text.strip()))
            continue
        t = s.text.replace(" ", " ").replace("\t", " ")
        runs.append(Run(t, bold=keep_bold and s.bold, italic=s.italic))
    return runs


def join_lines(lines: list[Line], note_lookup, stats: Stats, keep_bold=True,
               hard_breaks=False, text_filter=None) -> list[Run]:
    """Concatenate lines into a single run list. Hyphenated line ends are joined
    when the next line starts in lower case (a word split by the typesetter)."""
    out: list[Run] = []
    for idx, ln in enumerate(lines):
        runs = line_runs(ln, note_lookup, keep_bold)
        if text_filter:
            for r in runs:
                r.text = text_filter(r.text)
        if not out:
            out.extend(runs)
            continue
        if hard_breaks:
            _rstrip(out)
            out.append(Run("\n"))
            _lstrip(runs)
            out.extend(runs)
            continue
        _rstrip(out)
        _lstrip(runs)
        last = _last_text_run(out)
        nxt = next((r.text for r in runs if r.text), "")
        if last is not None and last.text and last.text[-1] in HYPHENS and len(last.text) >= 2 \
                and last.text[-2].isalpha():
            word_tail = re.search(r"(\w+)[" + HYPHENS + r"]$", last.text)
            word_head = re.match(r"\w+", nxt)
            joined = (word_tail.group(1) + word_head.group(0)).lower() if word_tail and word_head else ""
            compound = (word_tail.group(1) + "-" + word_head.group(0)).lower() if joined else ""
            soft = last.text[-1] == "\u00ad"
            next_is_compound = bool(re.match(r"^\w+[-\u2010\u2011]\w", nxt))
            if soft or (LOWER_START.match(nxt) and not next_is_compound
                        and not (compound in stats.hyphenated and joined not in stats.vocab)):
                last.text = last.text[:-1]
                if joined:
                    w = word_tail.group(1) + word_head.group(0)
                    stats.dehyphenated[w] = stats.dehyphenated.get(w, 0) + 1
                    # ambiguous: the joined word is unknown but both halves are words on their own
                    if (not soft and joined not in stats.vocab and word_tail.group(1).lower() in stats.vocab
                            and word_head.group(0).lower() in stats.vocab):
                        stats.uncertain[w] = stats.uncertain.get(w, 0) + 1
            else:
                # real compound hyphen before a capital/number: keep hyphen, no space
                if word_tail and word_head:
                    w = word_tail.group(1) + "-" + word_head.group(0)
                    stats.kept_hyphen[w] = stats.kept_hyphen.get(w, 0) + 1
        elif re.match(r"^[—–][.,;:)»”\"']", nxt):
            pass  # closing dialogue dash glued to previous word ("dijo—.")
        elif last is not None and last.text.endswith(("—", "–")) and re.match(r"^[.,;:)»”]", nxt):
            pass
        elif last is not None and last.text.endswith("/"):
            pass
        else:
            out.append(Run(" "))
        out.extend(runs)
    return out


def _last_text_run(runs: list[Run]) -> Run | None:
    for r in reversed(runs):
        if r.note is None and r.text:
            return r
    return None


def _rstrip(runs: list[Run]) -> None:
    while runs and runs[-1].note is None and not runs[-1].text.strip():
        runs.pop()
    if runs and runs[-1].note is None:
        runs[-1].text = runs[-1].text.rstrip()


def _lstrip(runs: list[Run]) -> None:
    while runs and runs[0].note is None and not runs[0].text.strip():
        runs.pop(0)
    if runs and runs[0].note is None:
        runs[0].text = runs[0].text.lstrip()


def runs_to_html(runs: list[Run], unmatched: list[int] | None = None) -> str:
    # merge runs with identical formatting
    merged: list[Run] = []
    for r in runs:
        if r.note is None and merged and merged[-1].note is None and \
                (merged[-1].bold, merged[-1].italic) == (r.bold, r.italic):
            merged[-1].text += r.text
        elif r.note is None and merged and merged[-1].note is None and not r.text.strip():
            merged[-1].text += r.text  # whitespace takes the previous style
        else:
            merged.append(Run(r.text, r.bold, r.italic, r.note, r.label))
    parts = []
    for r in merged:
        if r.note is not None:
            if r.note:
                parts.append(f'<a epub:type="noteref" role="doc-noteref" class="noteref" '
                             f'id="ref-{r.note}" href="#{r.note}">{html.escape(r.label)}</a>')
            else:
                parts.append(f"<sup>{html.escape(r.label)}</sup>")
            continue
        text = re.sub(r"[ ]{2,}", " ", r.text)
        lead = re.match(r"^\s*", text).group(0)
        trail = re.search(r"\s*$", text).group(0)
        core = text.strip()
        if not core:
            parts.append(_ws(text))
            continue
        core = html.escape(core, quote=False).replace("\n", "<br/>")
        if r.italic:
            core = f"<em>{core}</em>"
        if r.bold:
            core = f"<strong>{core}</strong>"
        parts.append(_ws(lead) + core + _ws(trail))
    out = "".join(parts)
    out = out.replace("\n", "<br/>")
    return re.sub(r"[ ]{2,}", " ", out).strip()


def _ws(s: str) -> str:
    return "\n" if "\n" in s else (" " if s else "")


def plain(runs: list[Run]) -> str:
    return re.sub(r"\s+", " ", "".join(r.text for r in runs if r.note is None)).strip()


def apply_corrections(runs: list[Run], corrections: list[dict], hits: dict[int, int]) -> list[Run]:
    """Apply user-approved text corrections (`{"find": ..., "replace": ...}`) to a
    paragraph's runs. A match may span several runs (e.g. across an italic
    boundary); the replacement takes the formatting of the run where it starts.
    `hits` counts how many times each correction (by index) was applied."""
    if not corrections:
        return runs
    for ci, corr in enumerate(corrections):
        find, repl = corr.get("find", ""), corr.get("replace", "")
        if not find or find == repl:
            continue
        guard = 0
        while guard < 50:
            guard += 1
            spans = []  # (run index, start offset in joined text)
            joined = ""
            for i, r in enumerate(runs):
                if r.note is None:
                    spans.append((i, len(joined)))
                    joined += r.text
            pos = joined.find(find)
            if pos < 0:
                break
            end = pos + len(find)
            first = True
            for i, start in spans:
                r = runs[i]
                stop = start + len(r.text)
                if stop <= pos or start >= end:
                    continue
                a, b = max(pos, start) - start, min(end, stop) - start
                r.text = r.text[:a] + (repl if first else "") + r.text[b:]
                first = False
            hits[ci] = hits.get(ci, 0) + 1
    return runs
