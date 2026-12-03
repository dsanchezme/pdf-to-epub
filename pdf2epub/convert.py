"""End-to-end pipeline: extract → analyse → structure → render → report."""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from . import analyze as _analyze
from . import proofread as _proofread
from . import report as _report
from .epub import Meta, Renderer
from .extract import extract
from .structure import build
from .text import Stats, build_vocabulary

STOPWORDS = {
    "es": "de la que el en y los se del las un por con no una su para es al lo como más pero sus le ya o este sí porque esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos durante todos uno les ni contra otros ese eso ante ellos e esto mí antes algunos qué unos yo otro otras otra él tanto esa estos mucho quienes nada muchos cual poco ella estar estas algunas algo nosotros".split(),
    "en": "the of and to in a is that for it as was with be by on not he i this are or his from at which but have an they you were her she there one all we their been has would when who will more if no out so said what up its about into than them can only other".split(),
    "pt": "de a o que e do da em um para é com não uma os no se na por mais as dos como mas foi ao ele das tem à seu sua ou ser quando muito há nos já está eu também só pelo pela até isso ela entre era depois sem mesmo aos ter seus quem nas me esse eles estão você tinha".split(),
    "fr": "de la le et les des en un du une que est pour qui dans a par plus pas au sur ne se ce il sont avec ou son elle nous comme mais on ont cette aux ses leur y tout été être fait je bien sans peut été aussi".split(),
}


def detect_language(text: str) -> str:
    words = Counter(re.findall(r"[a-záéíóúñçàèìòùâêîôûãõäëïöü]+", text.lower()))
    scores = {lang: sum(words[w] for w in set(ws)) for lang, ws in STOPWORDS.items()}
    return max(scores, key=scores.get) if any(scores.values()) else "en"


def load_config(path: str | None) -> dict:
    if not path:
        return {}
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    # page numbers in config files are 1-based for humans; convert to 0-based
    for key in ("skip_pages", "toc_pages", "front_pages"):
        if key in cfg and cfg[key] is not None:
            cfg[key] = [_page_list(v) for v in cfg[key]]
            cfg[key] = [p for sub in cfg[key] for p in sub]
    return cfg


def _page_list(v) -> list[int]:
    if isinstance(v, int):
        return [v - 1]
    a, _, b = str(v).partition("-")
    return list(range(int(a) - 1, int(b or a)))


def _corrections_summary(rep: dict, renderer: Renderer, config: dict) -> None:
    """Report which approved corrections were applied, and keep every correction
    (approved or not) in the suggested settings so nothing is lost on re-runs."""
    hits = renderer.correction_hits
    approved = renderer.corrections
    missing = [c["find"] for i, c in enumerate(approved) if not hits.get(i)]
    rep["corrections"] = {"approved": len(approved), "applied": sum(hits.values()), "not_found": missing}
    if missing:
        rep["issues"].append({"severity": "warning", "code": "corrections-not-found",
                              "message": f"{len(missing)} approved correction(s) did not match any text. "
                                         "Check their `find` strings.", "words": missing[:20]})
    rep["suggested_config"]["corrections"] = list(config.get("corrections", []))
    rep["suggested_config"]["proofread"] = config.get("proofread") or {"ignore_words": [], "disabled_rules": []}


def convert(pdf: str, out: str, config: dict | None = None, report_dir: str | None = None,
            title: str | None = None, author: str | None = None, language: str | None = None,
            proofread: bool = False, languagetool: str | None = None) -> dict:
    config = dict(config or {})
    pages, pdf_meta = extract(pdf)
    layout = _analyze.analyze(pages, config)
    sections, builder = build(pages, layout, config)

    all_lines = [ln for p in pages if p.kind == "content" for ln in p.lines]
    vocab, hyph = build_vocabulary(all_lines)
    stats = Stats(vocab, hyph)

    sample = " ".join(ln.text for ln in all_lines[:3000])
    meta_cfg = config.get("metadata", {})
    meta = Meta(
        title=title or meta_cfg.get("title") or (pdf_meta.get("title") or "").strip() or Path(pdf).stem,
        author=author or meta_cfg.get("author") or (pdf_meta.get("author") or "").strip() or "Unknown",
        language=language or meta_cfg.get("language") or detect_language(sample),
        date=meta_cfg.get("date", ""),
        publisher=meta_cfg.get("publisher", ""),
        description=meta_cfg.get("description", ""),
    )
    if meta_cfg.get("identifier"):
        meta.identifier = meta_cfg["identifier"]

    renderer = Renderer(sections, builder, meta, config, stats)
    renderer.write(out)

    rep = _report.build_report(pdf, out, pages, layout, sections, renderer, config)
    _corrections_summary(rep, renderer, config)
    if proofread:
        result = _proofread.proofread(renderer.files, meta.language, config, languagetool)
        # a finding the user already rejected is not proposed again
        rejected = {c.get("find") for c in config.get("corrections", []) if c.get("rejected")}
        if rejected:
            result["findings"] = [f for f in result["findings"] if f["find"] not in rejected]
            result["counts"] = dict(Counter(f["category"] for f in result["findings"]))
        rep["proofreading"] = result
        known = {c.get("find") for c in rep["suggested_config"]["corrections"]}
        for c in _proofread.corrections_from(result):
            if c["find"] not in known:
                rep["suggested_config"]["corrections"].append(c)
                known.add(c["find"])
        if result["languagetool"] != "ok":
            rep["issues"].append({"severity": "info", "code": "languagetool-unavailable",
                                  "message": "Only the built-in proofreading checks ran. LanguageTool "
                                             f"{result['languagetool'].removeprefix('unavailable: ')}"})
    if report_dir:
        _report.write_report(rep, report_dir)
    return rep
