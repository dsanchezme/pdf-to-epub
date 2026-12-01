"""Listening report: what the planner found and changed, and what to review."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from .document import Book
from .lang import LETTER, Language
from .prosody import Plan, Profile

CHARS_PER_SECOND = 14.0  # typical narrated speech at rate 1.0


def foreign_words(book: Book, lang: Language, limit: int = 40) -> list[tuple[str, int]]:
    """Words the voice will probably mispronounce: foreign names, Latin, loanwords."""
    counts: Counter = Counter()
    for ch in book.chapters:
        for b in ch.blocks:
            for text in [b.text, *b.notes]:
                for w in re.findall(rf"[{LETTER}]+(?:'[{LETTER}]+)?", text):
                    if len(w) > 2 and not w.isupper() and lang.looks_foreign(w):
                        counts[w] += 1
    return counts.most_common(limit)


def estimate_seconds(plan: Plan, rate: float = 1.0) -> float:
    total = 0.0
    for utts in plan.chapters:
        for u in utts:
            total += len(u.text) / (CHARS_PER_SECOND * u.rate * rate) + u.pause_ms / 1000
    return total


def build(book: Book, plan: Plan, lang: Language, profile: Profile, voice: str, rate: float) -> dict:
    roles = {k.split(" ", 1)[1]: v for k, v in plan.stats.items() if k.startswith("role ")}
    changes = {k: v for k, v in plan.stats.items() if not k.startswith("role ")}
    chapters = []
    for i, (title, utts) in enumerate(zip(plan.titles, plan.chapters)):
        secs = sum(len(u.text) / (CHARS_PER_SECOND * u.rate * rate) + u.pause_ms / 1000 for u in utts)
        chapters.append({"index": i + 1, "title": title, "utterances": len(utts),
                         "words": book.chapters[i].words, "estimated_seconds": round(secs)})
    issues = []
    long_utts = [u.text for us in plan.chapters for u in us if len(u.text) > profile.max_chars]
    if long_utts:
        issues.append({"code": "long-utterance", "count": len(long_utts),
                       "message": "Sentences with no clause boundary to split at; voices may rush them.",
                       "examples": long_utts[:3]})
    if plan.dialogue_style == "none" or roles.get("dialogue", 0) == 0:
        issues.append({"code": "no-dialogue", "message": "No dialogue was detected; narration is read uniformly."})
    fw = foreign_words(book, lang)
    if fw:
        issues.append({"code": "foreign-words", "count": len(fw),
                       "message": "Words that look foreign to the voice's language. Add respellings to a "
                                  "lexicon file (--lexicon) if they sound wrong.",
                       "examples": [w for w, _ in fw[:10]]})
    return {
        "title": book.title, "author": book.author, "language": book.language, "voice": voice, "rate": rate,
        "words": book.words, "chapters": chapters, "dialogue_style": plan.dialogue_style,
        "utterances_by_role": roles, "text_changes": changes,
        "estimated_duration_seconds": round(estimate_seconds(plan, rate)),
        "foreign_words": fw, "issues": issues,
    }


def _hms(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def write(rep: dict, plan: Plan, profile: Profile, out_dir: str | Path) -> Path:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "settings.json").write_text(json.dumps(profile.to_dict(), indent=2), encoding="utf-8")
    lexicon = {w: w for w, _ in rep["foreign_words"]}
    (d / "suggested-lexicon.json").write_text(json.dumps(lexicon, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(d / "plan.tsv", "w", encoding="utf-8") as f:
        f.write("chapter\tblock\trole\trate\tpause_ms\ttext\n")
        for utts in plan.chapters:
            for u in utts:
                f.write(f"{u.chapter + 1}\t{u.block}\t{u.role}\t{u.rate}\t{u.pause_ms}\t{u.text}\n")

    lines = [f"# Read-aloud report: {rep['title']}", "",
             f"- Author: {rep['author'] or 'unknown'}",
             f"- Language: `{rep['language']}` · voice: `{rep['voice']}` · rate: {rep['rate']}",
             f"- Words: {rep['words']:,} · estimated duration: {_hms(rep['estimated_duration_seconds'])}",
             f"- Dialogue convention detected: **{rep['dialogue_style']}**", "",
             "## Utterances by role", "", "| Role | Count |", "|---|---|"]
    lines += [f"| {k} | {v:,} |" for k, v in sorted(rep["utterances_by_role"].items(), key=lambda x: -x[1])]
    lines += ["", "## Text rewritten for speech", "", "| Change | Count |", "|---|---|"]
    lines += [f"| {k} | {v:,} |" for k, v in sorted(rep["text_changes"].items(), key=lambda x: -x[1])]
    lines += ["", "## Chapters", "", "| # | Title | Words | Est. time |", "|---|---|---|---|"]
    lines += [f"| {c['index']} | {c['title']} | {c['words']:,} | {_hms(c['estimated_seconds'])} |"
              for c in rep["chapters"]]
    if rep["foreign_words"]:
        lines += ["", "## Words to check", "",
                  "These look foreign to a voice trained on this language. Listen to them; if one sounds wrong, "
                  "copy `suggested-lexicon.json`, change the value to a respelling "
                  "(for example `\"Clairvaux\": \"Clervó\"`) and pass it with `--lexicon`.", "",
                  ", ".join(f"{w} ({n})" for w, n in rep["foreign_words"])]
    if rep["issues"]:
        lines += ["", "## Notes", ""]
        lines += [f"- **{i['code']}**: {i['message']}" for i in rep["issues"]]
    lines += ["", "## Files", "",
              "- `plan.tsv`: every utterance with its role, rate and the pause after it, in reading order.",
              "- `settings.json`: all timings and rates; edit and pass with `--settings`.",
              "- `suggested-lexicon.json`: pronunciation overrides to edit; pass with `--lexicon`.", ""]
    path = d / "report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
