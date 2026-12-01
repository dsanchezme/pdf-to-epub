"""Analysis report: what was detected, how confident we are, what looks wrong,
and an editable configuration file with the detected values so the user can
adjust and re-run."""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from pathlib import Path

from .analyze import Layout
from .extract import Page
from .structure import Section, heading_plain


def _pages_to_ranges(nums: list[int]) -> list:
    """0-based page list -> compact 1-based list like [1, "3-5"]."""
    nums = sorted(set(nums))
    out = []
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        a, b = nums[i] + 1, nums[j] + 1
        out.append(a if a == b else f"{a}-{b}")
        i = j + 1
    return out


def build_report(pdf: str, out: str, pages: list[Page], layout: Layout, sections: list[Section],
                 renderer, config: dict) -> dict:
    stats = renderer.stats
    kinds: dict[str, list[int]] = {}
    for p in pages:
        kinds.setdefault(p.kind, []).append(p.number)

    # heading inventory
    heading_samples: dict[int, list[str]] = {}
    heading_counts: Counter = Counter()
    for s in sections:
        for b in s.blocks:
            if b.kind == "heading":
                heading_counts[b.level] += 1
                heading_samples.setdefault(b.level, [])
                if len(heading_samples[b.level]) < 6:
                    heading_samples[b.level].append(heading_plain(b))

    notes = sum(len(s.notes) for s in sections)
    linked = sum(1 for s in sections for n in s.notes if n.ref_id)

    issues: list[dict] = []

    def issue(level, code, msg, **extra):
        issues.append({"severity": level, "code": code, "message": msg, **extra})

    # scanned pages
    scanned = [p.number for p in pages
               if p.images and sum(len(ln.text.strip()) for ln in p.lines) < 20 and p.kind != "cover"]
    if scanned:
        sev = "error" if len(scanned) > 0.5 * len(pages) else "warning"
        issue(sev, "scanned-pages",
              f"{len(scanned)} página(s) no tienen texto, solo imagen (¿escaneadas?). Aplica OCR gratuito "
              f"con `ocrmypdf --language spa entrada.pdf salida.pdf` y vuelve a convertir.",
              pages=_pages_to_ranges(scanned))

    if not layout.heading_levels:
        issue("warning", "no-headings",
              "No se detectaron estilos de título. El libro quedará sin índice navegable. Define "
              "`heading_styles` en el archivo de ajustes (ver estilos en `styles`).")

    if stats.unmatched_markers:
        issue("warning", "unmatched-note-markers",
              f"{stats.unmatched_markers} llamada(s) de nota sin texto de nota en la misma página; "
              "se muestran como superíndice sin enlace.")
    if notes and linked < notes:
        issue("info", "notes-without-reference",
              f"{notes - linked} nota(s) al pie sin llamada localizada en el texto; se incluyen sin enlace de retorno.")

    if stats.uncertain:
        top = sorted(stats.uncertain.items(), key=lambda kv: -kv[1])[:40]
        issue("info", "uncertain-dehyphenation",
              f"{len(stats.uncertain)} palabra(s) partidas a final de línea se unieron, pero la palabra unida no "
              "aparece en otra parte del libro y sus dos mitades sí. Revisa que sean correctas.", words=[w for w, _ in top])
    if stats.kept_hyphen:
        issue("info", "kept-hyphens",
              "Guiones de fin de línea conservados (palabras compuestas o seguidas de mayúscula).",
              words=sorted(stats.kept_hyphen)[:40])

    # paragraph shape analysis
    para_lengths = []
    long_paras = []
    single_line = 0
    possible_headings = []
    for s in sections:
        for b in s.blocks:
            if b.kind != "para":
                continue
            text = " ".join(ln.text for ln in b.lines)
            para_lengths.append(len(text))
            if len(b.lines) == 1:
                single_line += 1
            if len(text) > 3500:
                long_paras.append(b.lines[0].page + 1)
            t = text.strip()
            if (len(b.lines) == 1 and len(t) < 70 and "center" in b.cls.split() and
                    not t.endswith((".", ",", ";", ":", "!", "?", "»", '"', "”")) and len(possible_headings) < 20):
                possible_headings.append({"page": b.lines[0].page + 1, "text": t, "style": b.lines[0].style_key()})
    if long_paras:
        issue("warning", "long-paragraphs",
              f"{len(long_paras)} párrafo(s) muy largos (>3500 caracteres): podría faltar algún salto de párrafo.",
              pages=sorted(set(long_paras))[:30])
    if para_lengths and single_line > 0.6 * len(para_lengths) and len(para_lengths) > 50:
        issue("warning", "line-per-paragraph",
              "La mayoría de los párrafos tienen una sola línea: el PDF podría no usar sangría ni espacio entre "
              "párrafos. Revisa `indent` en el archivo de ajustes.")
    if possible_headings:
        issue("info", "possible-missed-headings",
              "Líneas cortas centradas que podrían ser títulos. Si lo son, añade su estilo a `heading_styles`.",
              samples=possible_headings)

    # integrity: every letter/digit kept on content pages must reach the EPUB
    src = sum(sum(1 for c in ln.text if c.isalnum()) for p in pages if p.kind in ("content", "front")
              for ln in p.lines)
    out_chars = 0
    for f in renderer.files:
        body = f.html.split("<body", 1)[-1]
        body = re.sub(r"<[^>]+>", " ", body)
        out_chars += sum(1 for c in html.unescape(body) if c.isalnum())
    coverage = out_chars / src if src else 1.0
    if coverage < 0.995:
        issue("warning", "text-loss",
              f"El EPUB contiene el {coverage:.1%} de los caracteres del PDF: podría haberse perdido texto.")

    big_sections = [(s.title or f"#{i}", sum(len(ln.text) for b in s.blocks for ln in b.lines))
                    for i, s in enumerate(sections)]
    huge = [t for t, n in big_sections if n > 150_000]
    if huge:
        issue("info", "large-sections",
              "Hay secciones muy largas; en lectores lentos tardan en abrir. Considera subir `split_level`.",
              sections=huge[:10])

    # style inventory (helps writing heading_styles by hand)
    style_counter: Counter = Counter()
    style_example: dict[str, str] = {}
    for p in pages:
        if p.kind != "content":
            continue
        for ln in p.lines:
            k = ln.style_key()
            style_counter[k] += len(ln.text)
            style_example.setdefault(k, f"p.{p.number + 1}: {ln.text.strip()[:60]}")
    styles = [{"style": k, "chars": n, "example": style_example[k],
               "heading_level": layout.heading_levels.get(k)} for k, n in style_counter.most_common(25)]

    suggested = {
        "_comment": "Ajustes detectados automáticamente. Edita y vuelve a ejecutar con --config. "
                    "Páginas en numeración 1-based; rangos como \"3-5\".",
        "metadata": {"title": renderer.meta.title, "author": renderer.meta.author,
                     "language": renderer.meta.language},
        "body_size": layout.body_size,
        "indent": layout.indent,
        "heading_styles": layout.heading_levels,
        "split_level": renderer.builder.split_level,
        "toc_depth": renderer.toc_depth,
        "toc_pages": _pages_to_ranges(kinds.get("toc", [])),
        "front_pages": _pages_to_ranges(kinds.get("front", [])),
        "skip_pages": _pages_to_ranges(kinds.get("skip", [])),
        "remove_patterns": config.get("remove_patterns", []),
    }

    return {
        "input": str(pdf),
        "output": str(out),
        "pages": len(pages),
        "layout": {
            "body_font": layout.body_font,
            "body_size": layout.body_size,
            "margins": {"left": layout.left, "right": layout.right},
            "paragraph_indent": layout.indent,
            "line_spacing": layout.line_gap,
        },
        "page_kinds": {k: _pages_to_ranges(v) for k, v in kinds.items() if k != "content"},
        "removed_running_text": dict(layout.removed_furniture.most_common(15)),
        "headings": {str(k): {"count": heading_counts[k], "samples": heading_samples.get(k, [])}
                     for k in sorted(heading_counts)},
        "sections": [s.title for s in sections if s.kind == "body"],
        "footnotes": {"found": notes, "linked": linked},
        "dehyphenation": {"joined": sum(stats.dehyphenated.values()),
                          "kept": sum(stats.kept_hyphen.values()),
                          "uncertain": sum(stats.uncertain.values())},
        "paragraphs": {"count": len(para_lengths),
                       "avg_chars": round(sum(para_lengths) / len(para_lengths)) if para_lengths else 0},
        "images": len(renderer.images),
        "text_coverage": round(coverage, 4),
        "styles": styles,
        "issues": issues,
        "suggested_config": suggested,
    }


def write_report(rep: dict, report_dir: str) -> None:
    d = Path(report_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "suggested-config.json").write_text(json.dumps(rep["suggested_config"], ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    (d / "report.md").write_text(to_markdown(rep), encoding="utf-8")


def to_markdown(rep: dict) -> str:
    L = rep["layout"]
    lines = [
        f"# Informe de conversión",
        "",
        f"- Entrada: `{Path(rep['input']).name}` ({rep['pages']} páginas)",
        f"- Salida: `{Path(rep['output']).name}`",
        f"- Texto base: {L['body_font']} {L['body_size']} pt, sangría {L['paragraph_indent']} pt, "
        f"interlineado {L['line_spacing']} pt",
        f"- Párrafos: {rep['paragraphs']['count']} (media {rep['paragraphs']['avg_chars']} caracteres)",
        f"- Notas al pie: {rep['footnotes']['found']} ({rep['footnotes']['linked']} enlazadas)",
        f"- Guiones de fin de línea: {rep['dehyphenation']['joined']} unidos, {rep['dehyphenation']['kept']} "
        f"conservados, {rep['dehyphenation']['uncertain']} dudosos",
        f"- Imágenes: {rep['images']}",
        f"- Texto conservado: {rep['text_coverage']:.2%} de los caracteres del PDF (sin cabeceras ni folios)",
        "",
        "## Páginas especiales",
        "",
    ]
    names = {"cover": "Cubierta", "front": "Preliminares", "toc": "Índice impreso (se sustituye por el índice "
             "navegable)", "skip": "Omitidas"}
    for k, v in rep["page_kinds"].items():
        lines.append(f"- {names.get(k, k)}: {', '.join(map(str, v))}")
    lines += ["", "## Cabeceras, pies y números de página eliminados", ""]
    for t, n in rep["removed_running_text"].items():
        lines.append(f"- `{t}` × {n}")
    lines += ["", "## Títulos", ""]
    for lvl, h in rep["headings"].items():
        lines.append(f"- Nivel {lvl}: {h['count']} — ej.: " + "; ".join(h["samples"][:4]))
    lines += ["", "## Diagnóstico y propuestas", ""]
    if not rep["issues"]:
        lines.append("Sin problemas detectados.")
    for it in rep["issues"]:
        icon = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}[it["severity"]]
        lines.append(f"- {icon} **{it['code']}**: {it['message']}")
        for key in ("pages", "words", "sections"):
            if key in it:
                lines.append(f"  - {key}: {', '.join(map(str, it[key]))}")
        if "samples" in it:
            for smp in it["samples"][:10]:
                lines.append(f"  - p.{smp['page']} `{smp['style']}`: {smp['text']}")
    lines += ["", "## Estilos de texto encontrados", "", "| estilo | caracteres | nivel de título | ejemplo |",
              "|---|---|---|---|"]
    for s in rep["styles"]:
        ex = s["example"].replace("|", "\\|")
        lines.append(f"| `{s['style']}` | {s['chars']} | {s['heading_level'] or ''} | {ex} |")
    lines += ["", "El archivo `suggested-config.json` contiene los valores detectados; edítalo y vuelve a "
              "ejecutar con `--config suggested-config.json` para ajustar la conversión.", ""]
    return "\n".join(lines)
