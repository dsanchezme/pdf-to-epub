"""The web reader's Python bridge (run here with CPython; in the browser it runs in Pyodide)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _bridge():
    spec = importlib.util.spec_from_file_location("bridge", ROOT / "web" / "bridge.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def sample_epub(tmp_path_factory):
    from make_sample import build as build_sample

    from pdf2epub.convert import convert

    d = tmp_path_factory.mktemp("web")
    build_sample(str(d / "s.pdf"))
    convert(str(d / "s.pdf"), str(d / "s.epub"), {}, None)
    return d / "s.epub"


def test_bridge_opens_book_and_plans_chapters(sample_epub):
    bridge = _bridge()
    info = json.loads(bridge.open_book(str(sample_epub)))
    assert info["language"] == "es" and info["dialogue"] in ("dash", "quotes")
    titles = [c["title"] for c in info["chapters"]]
    assert "CAPÍTULO I. La llegada" in titles
    ch = json.loads(bridge.chapter(titles.index("CAPÍTULO I. La llegada")))
    assert ch["utterances"][0][:2] == ["Capítulo uno.", "heading"]
    # every utterance points at a block the app can highlight
    assert all(0 <= u[4] < len(ch["blocks"]) for u in ch["utterances"])
    skip = json.loads(bridge.open_book(str(sample_epub), json.dumps({"notes": "skip"})))
    assert skip["chapters"] == info["chapters"]
    planned = json.loads(bridge.chapter(titles.index("CAPÍTULO I. La llegada")))
    assert not any(u[1] == "note" for u in planned["utterances"])


def test_web_modules_are_pure_python():
    """The browser only gets the modules listed in build.py: they must not import numpy, audio or engines."""
    sys.path.insert(0, str(ROOT / "web"))
    import build
    code = ("import sys; sys.modules['numpy'] = None; sys.modules['pymupdf'] = None\n"
            "import readaloud.prosody, readaloud.sources.epub, readaloud.lang\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for mod in build.PY_MODULES:
        assert (ROOT / mod).exists()


def test_bridge_plans_a_voice_sample():
    bridge = _bridge()
    utts = json.loads(bridge.plan_text("—¿Adónde vas tan temprano? —preguntó su madre, mientras encendía el fuego."))
    assert [u[1] for u in utts] == ["dialogue", "aside"]
    assert utts[0][0] == "¿Adónde vas tan temprano?"


def test_web_voices_match_the_desktop_default():
    """The phone's default Spanish voice is the desktop default, with the same expressive settings."""
    sys.path.insert(0, str(ROOT / "web"))
    import build

    from readaloud.voices import find

    es = next(v for v in build.WEB_VOICES if v["language"] == "es")
    desk = find("es-male")
    assert (es["model"], es["noise_scale"], es["noise_w"]) == (desk.model, desk.noise_scale, desk.noise_w)
    assert {v["language"] for v in build.WEB_VOICES} >= {"es", "en"}


def test_site_caches_the_app_but_not_the_voices(tmp_path):
    """The service worker stores the app on the first visit; Piper files are downloaded only on request."""
    sys.path.insert(0, str(ROOT / "web"))
    import build

    fake = tmp_path / "pyodide"
    fake.mkdir()
    for f in build.PYODIDE_FILES:
        (fake / f).write_text("x")
    out = tmp_path / "site"
    build.build(out, fake, piper=False)
    sw = (out / "sw.js").read_text(encoding="utf-8")
    assert '"piper-worker.js"' in sw and '"voices.json"' in sw and '"app.js"' in sw
    assert '"piper/' not in sw and '"voices/' not in sw
    assert "Cross-Origin-Embedder-Policy" in sw
    assert json.loads((out / "voices.json").read_text())["voices"] == []
