"""Command line interface.

    pdf2epub libro.pdf                       # -> libro.epub + libro.report/
    pdf2epub libro.pdf -o salida.epub --config ajustes.json
    pdf2epub libro.pdf --check               # also validate with epubcheck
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
        return False, "epubcheck no encontrado (instálalo o define EPUBCHECK_JAR)"
    r = subprocess.run(cmd + [epub], capture_output=True, text=True)
    return r.returncode == 0, (r.stdout + r.stderr).strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pdf2epub", description="Convierte PDF a EPUB adaptable (reflowable).")
    ap.add_argument("pdf")
    ap.add_argument("-o", "--output", help="ruta del .epub (por defecto junto al PDF)")
    ap.add_argument("-c", "--config", help="archivo JSON de ajustes (ver suggested-config.json del informe)")
    ap.add_argument("--report", help="carpeta del informe (por defecto <salida>.report)")
    ap.add_argument("--no-report", action="store_true")
    ap.add_argument("--title")
    ap.add_argument("--author")
    ap.add_argument("--lang", help="idioma BCP-47, p. ej. es, en (por defecto se detecta)")
    ap.add_argument("--check", action="store_true", help="validar con epubcheck")
    args = ap.parse_args(argv)

    out = args.output or str(Path(args.pdf).with_suffix(".epub"))
    report_dir = None if args.no_report else (args.report or str(Path(out).with_suffix("")) + ".report")
    rep = convert(args.pdf, out, load_config(args.config), report_dir,
                  title=args.title, author=args.author, language=args.lang)

    print(f"EPUB: {out}")
    if report_dir:
        print(f"Informe: {report_dir}/report.md")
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
