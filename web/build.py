"""Assemble the offline web reader into a static folder (published with GitHub Pages).

    python web/build.py --out site                    # downloads the Pyodide runtime (about 14 MB)
    python web/build.py --out site --pyodide DIR      # use an already downloaded runtime
    python web/build.py --out site --cache DIR        # keep downloads (Piper engine, voices) between builds

The site contains the HTML/CSS/JS app, readaloud's pure-Python modules (the
same EPUB reader, language rules and prosody planner as the command line
tool), the Pyodide runtime, and a service worker that caches the app for
offline use.

It also contains the Piper speech engine compiled to WebAssembly (eSpeak NG
phonemizer + ONNX Runtime Web) and a few Piper voices. These are large, so the
service worker doesn't store them on the first visit: the app downloads them
when the reader picks a Piper voice, and keeps them for offline use.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
PYODIDE_VERSION = "0.27.7"
PYODIDE_FILES = ["pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
# readaloud modules the planner needs; audio, engines and rendering stay on the computer
PY_MODULES = ["readaloud/__init__.py", "readaloud/document.py", "readaloud/prosody.py", "readaloud/delivery.py",
              "readaloud/names.py",
              "readaloud/lang/__init__.py", "readaloud/lang/numbers.py",
              "readaloud/sources/__init__.py", "readaloud/sources/epub.py"]
STATIC = ["index.html", "app.js", "piper-worker.js", "style.css", "manifest.webmanifest", "icon.svg",
          "icon-192.png", "icon-512.png"]

# Piper in the browser: npm packages (MIT) → files in site/piper/
NPM = "https://registry.npmjs.org"
PIPER_ENGINE = {
    f"{NPM}/onnxruntime-web/-/onnxruntime-web-1.20.1.tgz":
        ["dist/ort.wasm.min.js", "dist/ort-wasm-simd-threaded.mjs", "dist/ort-wasm-simd-threaded.wasm"],
    # piper-phonemize (the phonemizer Piper uses, with eSpeak NG data) compiled to WebAssembly
    f"{NPM}/@diffusionstudio/piper-wasm/-/piper-wasm-1.0.0.tgz":
        ["build/piper_phonemize.js", "build/piper_phonemize.wasm", "build/piper_phonemize.data"],
}
# Piper voices offered by the web reader. Medium-quality models: they sound like the high ones
# but take about half the work, which matters on a phone. es-male is the desktop default voice,
# with the same expressive settings.
WEB_VOICES = [
    {"id": "es-male", "model": "es_ES-davefx-medium", "language": "es", "gender": "male",
     "name": "Davefx", "description": "Spain, male, expressive", "license": "CC0",
     "noise_scale": 0.8, "noise_w": 1.0},
    {"id": "en-male", "model": "en_US-ryan-medium", "language": "en", "gender": "male",
     "name": "Ryan", "description": "United States, male", "license": "CC BY 4.0"},
]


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


def _download(url: str, cache: Path) -> bytes:
    """Fetch a URL once; later builds reuse the copy in the cache folder."""
    path = cache / url.rsplit("/", 1)[1]
    if not path.exists():
        print(f"Downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "reading-tools"})
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path.read_bytes()


def add_piper(out: Path, cache: Path) -> dict:
    """Copy the Piper engine and voices into the site; return the description the app reads."""
    engine = out / "piper"
    engine.mkdir()
    for url, members in PIPER_ENGINE.items():
        with tarfile.open(fileobj=io.BytesIO(_download(url, cache)), mode="r:gz") as tar:
            for m in members:
                (engine / Path(m).name).write_bytes(tar.extractfile("package/" + m).read())
    # voices come from the same place as the desktop readaloud (Hugging Face, GitHub mirror)
    os.environ["READING_TOOLS_DATA"] = str(cache)
    sys.path.insert(0, str(ROOT))
    from readaloud import voices as catalog
    (out / "voices").mkdir()
    listed = []
    for v in WEB_VOICES:
        catalog.download(v["model"], quiet=True)
        files = []
        for src in catalog.piper_paths(v["model"]):
            shutil.copy(src, out / "voices" / src.name)
            files.append("voices/" + src.name)
        listed.append({**v, "config": files[1], "files": files})
    engine_files = sorted("piper/" + p.name for p in engine.iterdir())
    sizes = {f: (out / f).stat().st_size for f in engine_files + [f for v in listed for f in v["files"]]}
    return {"engine": engine_files, "voices": listed, "sizes": sizes}


def build(out: Path, pyodide_dir: Path | None, cache: Path | None = None, piper: bool = True) -> None:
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
    if piper:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            info = add_piper(out, cache or Path(tmp))
    else:
        info = {"engine": [], "voices": [], "sizes": {}}
    (out / "voices.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    (out / ".nojekyll").write_text("")

    # the service worker stores the app; the engine and voices are downloaded when chosen
    assets = ["./"] + sorted(p.relative_to(out).as_posix() for p in out.rglob("*")
                             if p.is_file() and p.name not in {"sw.js", ".nojekyll"}
                             and p.relative_to(out).parts[0] not in {"piper", "voices"})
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
    ap.add_argument("--cache", type=Path, help="folder that keeps downloads between builds")
    ap.add_argument("--no-piper", action="store_true", help="leave out the Piper engine and voices")
    args = ap.parse_args()
    build(Path(args.out), args.pyodide, args.cache, not args.no_piper)
