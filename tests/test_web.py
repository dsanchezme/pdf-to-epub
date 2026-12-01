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
    import build  # noqa: E402
    code = ("import sys; sys.modules['numpy'] = None; sys.modules['pymupdf'] = None\n"
            "import readaloud.prosody, readaloud.sources.epub, readaloud.lang\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    for mod in build.PY_MODULES:
        assert (ROOT / mod).exists()
