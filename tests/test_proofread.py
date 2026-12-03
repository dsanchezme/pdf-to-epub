import json
import os
import zipfile

import pytest

from pdf2epub.convert import convert
from pdf2epub.proofread import LanguageTool, Paragraph, builtin_checks, corrections_from, proofread
from pdf2epub.text import Run, apply_corrections

from make_sample import build as build_sample

# A small Spanish "book": enough sentences for the per-book statistics
# (how often "pero" is lowercase, opens a sentence, what can end a sentence).
BASE = [
    "Guy llegó tarde. Pero nadie dijo nada, pero todos lo miraron.",
    "Era de noche, pero el camino estaba claro. Pero el caballo dudó.",
    "Habló con Guy. Pero Guy no respondió, pero sonrió.",
    "Lo pensó mucho, pero no cambió de idea. Pero mañana será otro día.",
    "Fue a ver a Guy. Guy estaba cansado, pero contento.",
    "Quería ir, pero no pudo. Era tarde, pero no tanto.",
    "Esto es para ti y para mí, pero no para ellos.",
    "La casa estaba lejos, pero la noche era larga y la luna alta.",
    "Volvió a la casa, pero no encontró a nadie, pero esperó.",
    "Era pobre, pero honrado; era viejo, pero fuerte.",
]


def paras(*extra):
    return [Paragraph("ch001.xhtml", "Capítulo", i, t) for i, t in enumerate(BASE + list(extra))]


def rules(found):
    return [f["rule"] for f in found]


def test_missing_sentence_break_uses_book_statistics():
    found = builtin_checks(paras("Sacudió la mano de Guy Pero Guy estaba furioso."), "es", set())
    hits = [f for f in found if f["rule"] == "MISSING_SENTENCE_BREAK"]
    assert len(hits) == 1
    assert hits[0]["find"] == "mano de Guy Pero Guy"
    assert hits[0]["replace"] == "mano de Guy. Pero Guy"


def test_no_sentence_break_after_words_that_never_end_a_sentence():
    # "de" never ends a sentence in this book, so "de Pero" is not a lost period
    found = builtin_checks(paras("Vino el hijo de Pero López."), "es", set())
    assert "MISSING_SENTENCE_BREAK" not in rules(found)


def test_spanish_ti_tu():
    found = builtin_checks(paras("Y ti también lo sabrás."), "es", set())
    hit = next(f for f in found if f["rule"] == "ES_TI_TU")
    assert hit["replace"].startswith("Y tú también")
    # "para ti" is correct, and a mistyped preposition ("hacía ti") is not blamed on "ti"
    ok = builtin_checks(paras("Lo hice para ti.", "Vino hacía ti."), "es", set())
    assert "ES_TI_TU" not in rules(ok)


def test_doubled_word_and_ignore_list():
    found = builtin_checks(paras("Fue a la la casa de Guy."), "es", set())
    assert "DOUBLED_WORD" in rules(found)
    ignored = builtin_checks(paras("Sacudió la mano de Guy Pero Guy estaba furioso."), "es", {"Pero"})
    assert "MISSING_SENTENCE_BREAK" not in rules(ignored)


def test_apply_corrections_across_formatting():
    runs = [Run("la mano de Guy "), Run("Pero", italic=True), Run(" Guy estaba")]
    hits = {}
    apply_corrections(runs, [{"find": "Guy Pero", "replace": "Guy. Pero", "apply": True}], hits)
    assert "".join(r.text for r in runs) == "la mano de Guy. Pero Guy estaba"
    assert hits == {0: 1}


@pytest.fixture(scope="module")
def sample_pdf(tmp_path_factory):
    d = tmp_path_factory.mktemp("proof")
    pdf = d / "sample.pdf"
    build_sample(str(pdf))
    return d, pdf


def test_proofread_in_pipeline_proposes_but_never_applies(sample_pdf):
    d, pdf = sample_pdf
    cfg = {"proofread": {"languagetool": False}}
    rep = convert(str(pdf), str(d / "a.epub"), cfg, str(d / "a.report"), proofread=True)
    assert "proofreading" in rep
    assert rep["proofreading"]["languagetool"] == "disabled"
    assert (d / "a.report" / "proofreading.md").exists()
    assert (d / "a.report" / "proofreading.html").exists()
    sug = json.loads((d / "a.report" / "suggested-config.json").read_text(encoding="utf-8"))
    assert all(c["apply"] is False for c in sug["corrections"])


def test_approved_correction_is_applied_and_reported(sample_pdf):
    d, pdf = sample_pdf
    cfg = {"corrections": [{"find": "fuente seca", "replace": "fuente vacía", "apply": True},
                           {"find": "no existe en el libro", "replace": "x", "apply": True},
                           {"find": "la plaza", "replace": "el parque", "apply": False}]}
    rep = convert(str(pdf), str(d / "b.epub"), cfg, str(d / "b.report"))
    with zipfile.ZipFile(d / "b.epub") as z:
        body = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".xhtml"))
    assert "fuente vacía" in body and "fuente seca" not in body
    assert "la plaza" in body  # not approved
    assert rep["corrections"]["not_found"] == ["no existe en el libro"]
    assert any(i["code"] == "corrections-not-found" for i in rep["issues"])
    # approvals survive into the suggested settings for the next run
    sug = json.loads((d / "b.report" / "suggested-config.json").read_text(encoding="utf-8"))
    assert sug["corrections"] == cfg["corrections"]


def _finding(fid, find, replace):
    return {"id": fid, "rule": "R", "category": "grammar", "message": "m", "chapter": "Uno",
            "context": f"... ⟦{find}⟧ ...", "find": find, "replace": replace, "source": "builtin"}


def test_review_page_embeds_findings_and_previous_decisions():
    from pdf2epub.review import build_review_html
    rep = {"proofreading": {"findings": [_finding("P1", "Y ti", "Y tú"), _finding("P2", "a </script> b", "x"),
                                         _finding("P3", "la la", "la")]},
           "suggested_config": {"metadata": {"title": "Libro"},
                                "corrections": [{"find": "Y ti", "replace": "Y tú", "apply": True},
                                                {"find": "la la", "replace": "la", "apply": False,
                                                 "rejected": True}]}}
    page = build_review_html(rep)
    assert page.count("</script>") == page.count("<script")  # embedded text cannot close the data block
    raw = page.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0]
    data = json.loads(raw)
    status = {i["id"]: i["status"] for i in data["items"]}
    assert status == {"P1": "accepted", "P2": "", "P3": "rejected"}
    assert data["title"] == "Libro"


def test_rejected_findings_are_not_proposed_again(sample_pdf, monkeypatch):
    import pdf2epub.proofread as pr
    d, pdf = sample_pdf
    fake = {"languagetool": "disabled", "paragraphs_checked": 3, "findings": [_finding("P1", "Y ti", "Y tú"), _finding("P2", "la la", "la")],
            "counts": {"grammar": 2}}
    monkeypatch.setattr(pr, "proofread", lambda *a, **k: json.loads(json.dumps(fake)))
    cfg = {"corrections": [{"find": "la la", "replace": "la", "apply": False, "rejected": True}]}
    rep = convert(str(pdf), str(d / "c.epub"), cfg, str(d / "c.report"), proofread=True)
    assert [f["find"] for f in rep["proofreading"]["findings"]] == ["Y ti"]
    assert rep["proofreading"]["counts"] == {"grammar": 1}
    sug = json.loads((d / "c.report" / "suggested-config.json").read_text(encoding="utf-8"))
    finds = [c["find"] for c in sug["corrections"]]
    assert finds.count("la la") == 1 and "Y ti" in finds  # the rejection is kept, not duplicated


def test_corrections_from_skips_no_op():
    result = {"findings": [{"id": "P1", "find": "a", "replace": "a", "rule": "X", "message": "m"},
                           {"id": "P2", "find": "a b", "replace": "a. b", "rule": "Y", "message": "m"}]}
    assert [c["id"] for c in corrections_from(result)] == ["P2"]


@pytest.mark.skipif(not os.environ.get("LANGUAGETOOL_HOME"), reason="LanguageTool not installed")
def test_languagetool_spanish():
    with LanguageTool(download=False) as lt:
        assert lt.available, lt.error
    result = proofread_text("Para mi es muy importante. Fue a ver a su abuela.")
    assert any(f["rule"] == "MI_TILDE" and "mí" in f["replace"] for f in result["findings"])


def proofread_text(text):
    class F:
        name, title = "ch001.xhtml", "Test"
        html = f"<body><p>{text}</p></body>"
    return proofread([F()], "es", {"proofread": {"download": False}})
