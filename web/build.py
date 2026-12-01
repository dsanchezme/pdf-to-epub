"""Assemble the offline web reader into a static folder (published with GitHub Pages).

    python web/build.py --out site                    # downloads the Pyodide runtime (about 14 MB)
    python web/build.py --out site --pyodide DIR      # use an already downloaded runtime

The site contains the HTML/CSS/JS app, readaloud's pure-Python modules (the
same EPUB reader, language rules and prosody planner as the command line
tool), the Pyodide runtime, and a service worker that caches everything for
offline use.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PYODIDE_VERSION = "0.27.7"
PYODIDE_FILES = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
# readaloud modules the planner needs; audio, engines and rendering stay on the computer
PY_MODULES = ["readaloud/__init__.py", "readaloud/document.py", "readaloud/prosody.py",
              "readaloud/lang/__init__.py", "readaloud/lang/numbers.py",
              "readaloud/sources/__init__.py", "readaloud/sources/epub.py"]
STATIC = ["index.html", "app.js", "style.css", "manifest.webmanifest", "icon.svg", "icon-192.png", "icon-512.png"]


def fetch_pyodide(dest: Path) -> None:
    url = f"https://github.com/pyodide/pyodide/releases/download/{PYODIDE_VERSION}/pyodide-core-{PYODIDE_VERSION}.tar.bz2"
    print(f"Downloading {url}")
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:bz2") as tar:
        for m in tar.getmembers():
            name = Path(m.name).name
            if name in PYODIDE_FILES and m.isfile():
                (dest / name).write_bytes(tar.extractfile(m).read())


def build(out: Path, pyodide_dir: Path | None) -> None:
    if out.exists():
        shutil.rmtree(out)
    (out / "py").mkdir(parents=True)
    (out / "pyodide").mkdir()
    for f in STATIC:
        shutil.copy(WEB / f, out / f)
    py_files = []
    for mod in PY_MODULES:
        (out / "py" / mod).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / mod, out / "py" / mod)
        py_files.append(mod)
    shutil.copy(WEB / "bridge.py", out / "py" / "bridge.py")
    py_files.append("bridge.py")
    (out / "py" / "manifest.json").write_text(json.dumps(py_files), encoding="utf-8")
    if pyodide_dir:
        for f in PYODIDE_FILES:
            shutil.copy(pyodide_dir / f, out / "pyodide" / f)
    else:
        fetch_pyodide(out / "pyodide")
    (out / ".nojekyll").write_text("")

    assets = ["./"] + sorted(p.relative_to(out).as_posix() for p in out.rglob("*")
                             if p.is_file() and p.name not in {"sw.js", ".nojekyll"})
    digest = hashlib.sha256()
    for a in assets[1:]:
        digest.update((out / a).read_bytes())
    sw = (WEB / "sw.js").read_text(encoding="utf-8")
    sw = sw.replace("__VERSION__", digest.hexdigest()[:12]).replace("__ASSETS__", json.dumps(assets))
    (out / "sw.js").write_text(sw, encoding="utf-8")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"Built {out} ({len(assets)} files, {size / 1e6:.1f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="site")
    ap.add_argument("--pyodide", type=Path, help="folder with an extracted Pyodide core release")
    args = ap.parse_args()
    build(Path(args.out), args.pyodide)
