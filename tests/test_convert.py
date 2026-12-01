import re
import zipfile
from pathlib import Path

import pytest

from pdf2epub.analyze import page_number_value, roman_to_int
from pdf2epub.cli import find_epubcheck, run_epubcheck
from pdf2epub.convert import convert, detect_language
from pdf2epub.structure import fix_letterspacing

from make_sample import build as build_sample


@pytest.fixture(scope="module")
def converted(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    pdf = d / "sample.pdf"
    build_sample(str(pdf))
    out = d / "sample.epub"
    rep = convert(str(pdf), str(out), {}, str(d / "report"))
    with zipfile.ZipFile(out) as z:
        texts = {n: z.read(n).decode("utf-8") for n in z.namelist() if n.endswith(".xhtml")}
        names = z.namelist()
        mimetype_first = z.infolist()[0].filename == "mimetype"
    body = "\n".join(v for k, v in sorted(texts.items()) if "/text/ch" in k)
    return dict(out=out, rep=rep, texts=texts, body=body, names=names, mimetype_first=mimetype_first, dir=d)


def test_package_layout(converted):
    assert converted["mimetype_first"]
    assert "OEBPS/nav.xhtml" in converted["names"]
    assert "OEBPS/toc.ncx" in converted["names"]


def test_headings_and_chapter_labels(converted):
    hs = re.findall(r"<h1[^>]*>(.*?)</h1>", converted["body"])
    assert len(hs) == 2
    assert "CAPÍTULO I" in hs[0] and "La llegada" in hs[0]
    assert "El regreso" in hs[1]
    nav = converted["texts"]["OEBPS/nav.xhtml"]
    assert "La llegada" in nav and "El regreso" in nav


def test_running_headers_and_folios_removed(converted):
    body = re.sub(r"<h1.*?</h1>", "", converted["body"])
    assert "EL VIAJERO" not in body
    assert not re.search(r"<p>\s*\d+\s*</p>", body)


def test_title_page_keeps_year(converted):
    front = converted["texts"]["OEBPS/text/front001.xhtml"]
    assert "2024" in front and "EL VIAJERO" in front


def test_dehyphenation(converted):
    assert "permanecían" in converted["body"]
    assert "perma-" not in converted["body"]


def test_paragraph_continues_across_pages(converted):
    assert re.search(r"en las brasas\. Era una mañana", converted["body"])


def test_footnote_linked(converted):
    body = converted["body"]
    assert 'epub:type="noteref"' in body
    m = re.search(r'href="#([^"]+)">1</a>', body)
    assert m and f'id="{m.group(1)}"' in body
    assert "cerrada desde 1950" in body
    assert converted["rep"]["footnotes"] == {"found": 1, "linked": 1}


def test_inline_italics_scene_break_and_verse(converted):
    body = converted["body"]
    assert "<em>Cuervo</em>" in body
    assert '<p class="scene">' in body
    assert re.search(r'<blockquote class="verse">\s*<p>Viajero, no hay camino,<br/>se hace camino', body)


def test_no_text_lost(converted):
    assert converted["rep"]["text_coverage"] >= 0.995
    assert not [i for i in converted["rep"]["issues"] if i["severity"] == "error"]


def test_report_files(converted):
    d = converted["dir"] / "report"
    assert (d / "report.md").exists() and (d / "suggested-config.json").exists()


@pytest.mark.skipif(find_epubcheck() is None, reason="epubcheck not installed")
def test_epubcheck(converted):
    ok, msg = run_epubcheck(str(converted["out"]))
    assert ok, msg


def test_helpers():
    assert fix_letterspacing("L O S  P A D R E S") == "LOS PADRES"
    assert fix_letterspacing("Una frase normal de texto") == "Una frase normal de texto"
    assert roman_to_int("xiv") == 14
    assert page_number_value("- 12 -") == 12
    assert page_number_value("Página 7") == 7
    assert page_number_value("Capítulo uno") is None
    assert detect_language("el perro de la casa que se fue con los niños") == "es"
    assert detect_language("the dog of the house that went with the children") == "en"
