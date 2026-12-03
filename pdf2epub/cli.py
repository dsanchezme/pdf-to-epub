"""Command line interface.

    pdf2epub book.pdf                        # -> book.epub + book.report/
    pdf2epub book.pdf -o out.epub --config settings.json
    pdf2epub book.pdf --check                # also validate with epubcheck
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .convert import convert, load_config


def find_epubcheck() -> list[str] | None:
    jar = os.environ.get("EPUBCHECK_JAR")
    if jar and Path(jar).exists() and shutil.which("java"):
        return ["java", "-jar", jar]
    exe = shutil.which("epubcheck")
    return [exe] if exe else None


def run_epubcheck(epub: str) -> tuple[bool, str]:
    cmd = find_epubcheck()
    if not cmd:
        return False, "epubcheck not found (install it or set EPUBCHECK_JAR)"
    r = subprocess.run(cmd + [epub], capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pdf2epub", description="Convert a PDF into a reflowable EPUB 3.")
    ap.add_argument("pdf")
    ap.add_argument("-o", "--output", help="output .epub path (default: next to the PDF)")
    ap.add_argument("-c", "--config", help="JSON settings file (see suggested-config.json in the report)")
    ap.add_argument("--report", help="report folder (default: <output>.report)")
    ap.add_argument("--no-report", action="store_true")
    ap.add_argument("--title")
    ap.add_argument("--author")
    ap.add_argument("--lang", help="BCP-47 language, e.g. es, en (auto-detected by default)")
    ap.add_argument("--check", action="store_true", help="validate the result with epubcheck")
    ap.add_argument("--proofread", action="store_true",
                    help="flag likely spelling, grammar and punctuation errors and propose fixes "
                         "(built-in checks + local LanguageTool)")
    ap.add_argument("--languagetool", metavar="PATH_OR_URL",
                    help="LanguageTool folder, jar or self-hosted server URL "
                         "(default: $LANGUAGETOOL_HOME, else downloaded once to ~/.cache/reading-tools)")
    args = ap.parse_args(argv)

    out = args.output or str(Path(args.pdf).with_suffix(".epub"))
    report_dir = None if args.no_report else (args.report or str(Path(out).with_suffix("")) + ".report")
    rep = convert(args.pdf, out, load_config(args.config), report_dir,
                  title=args.title, author=args.author, language=args.lang,
                  proofread=args.proofread, languagetool=args.languagetool)

    print(f"EPUB: {out}")
    if report_dir:
        print(f"Report: {report_dir}/report.md")
    if "proofreading" in rep:
        pr = rep["proofreading"]
        print(f"Proofreading: {len(pr['findings'])} possible problem(s) (LanguageTool: {pr['languagetool']})")
    for it in rep["issues"]:
        print(f"  [{it['severity']}] {it['code']}: {it['message']}")
    if args.check:
        ok, msg = run_epubcheck(out)
        print(msg)
        if report_dir:
            rep["epubcheck"] = {"ok": ok, "output": msg}
            Path(report_dir, "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
