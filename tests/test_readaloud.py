"""Tests for readaloud. None of them needs a voice: audio rendering uses a fake engine."""

import shutil
import wave
import zipfile

import numpy as np
import pytest

from readaloud import audio
from readaloud.cli import main as cli_main
from readaloud.document import (HEADING, PARAGRAPH, SCENE_BREAK, VERSE, Block, Book, Chapter, heading_phrases,
                                 heading_title)
from readaloud.lang import get_language
from readaloud.lang.numbers import en_cardinal, en_ordinal, en_year, es_cardinal, es_ordinal, roman_to_int
from readaloud.prosody import (Planner, Profile, detect_dialogue_style, speakable, split_dash_dialogue,
                               split_long, split_quote_dialogue, split_sentences)
from readaloud.organize import Layout, find_parts, organize, split_chapter
from readaloud.render import Voices, render
from readaloud.sources import load_book
from readaloud.sources.epub import parse_xhtml

from make_sample import build as build_sample

ES = get_language("es")
EN = get_language("en")


# ---------------------------------------------------------------- numbers
@pytest.mark.parametrize("n,words", [
    (0, "cero"), (16, "dieciséis"), (21, "veintiuno"), (31, "treinta y uno"), (100, "cien"),
    (101, "ciento uno"), (500, "quinientos"), (1000, "mil"), (1070, "mil setenta"),
    (2024, "dos mil veinticuatro"), (21000, "veintiún mil"), (1_000_000, "un millón"),
    (2_500_000, "dos millones quinientos mil"),
])
def test_es_cardinal(n, words):
    assert es_cardinal(n) == words


def test_es_ordinal_and_apocope():
    assert es_ordinal(3) == "tercero"
    assert es_ordinal(2, feminine=True) == "segunda"
    assert es_ordinal(23) == "vigésimo tercero"
    assert es_cardinal(21, apocope=True) == "veintiún"


def test_en_numbers():
    assert en_cardinal(1984) == "one thousand nine hundred eighty-four"
    assert en_year(1984) == "nineteen eighty-four"
    assert en_year(1905) == "nineteen oh-five"
    assert en_year(2005) == "two thousand five"
    assert en_ordinal(21) == "twenty-first"
    assert en_ordinal(12) == "twelfth"


def test_roman():
    assert roman_to_int("XIV") == 14
    assert roman_to_int("IIII") is None
    assert roman_to_int("VX") is None


# ---------------------------------------------------------------- normalisation
@pytest.mark.parametrize("text,spoken", [
    ("Luis XIV y Felipe II en el siglo XII", "Luis catorce y Felipe segundo en el siglo doce"),
    ("capítulo IV", "capítulo cuatro"),
    ("Tenía 21 años", "Tenía veintiún años"),
    ("1.500.000 pesos", "un millón quinientos mil pesos"),
    ("el 3,5 %", "el tres coma cinco por ciento"),
    ("el 1.º de mayo y la 2.ª vez", "el primero de mayo y la segunda vez"),
    ("a las 10:30", "a las diez y media"),
    ("el Sr. García y la Sra. López, etc.", "el señor García y la señora López, etcétera"),
    ("S. Bernardo", "san Bernardo"),
    ("el reverendo John P. Flanagan, S. J., de Boston", "el reverendo John P Flanagan, S J, de Boston"),
    ("(N. del T.)", "(nota del traductor)"),
    ("PRIMERA PARTE", "Primera parte"),
    ("II", "dos"),
])
def test_spanish_normalization(text, spoken):
    assert ES.normalize(text) == spoken


@pytest.mark.parametrize("text,spoken", [
    ("In 1984 I saw Henry VIII", "In nineteen eighty-four I saw Henry the eighth"),
    ("It cost $3.50 and $12, or $1,200.", "It cost three dollars fifty cents and twelve dollars, or one thousand two hundred dollars."),
    ("Mr. Smith met St. Paul on the 21st", "Mister Smith met Saint Paul on the twenty-first"),
    ("Chapter XII", "Chapter twelve"),
])
def test_english_normalization(text, spoken):
    assert EN.normalize(text) == spoken


def test_foreign_words_heuristic():
    assert ES.looks_foreign("Clairvaux") and ES.looks_foreign("Thierry") and ES.looks_foreign("Harding")
    assert not any(ES.looks_foreign(w) for w in ("creer", "poseer", "deshonra", "camino", "corazón"))


# ---------------------------------------------------------------- dialogue
def test_dash_dialogue_moves_punctuation_and_marks_aside():
    parts = split_dash_dialogue("—No corras tanto, pequeño —dijo su hermano Guy—. Los mozos me han dicho algo.")
    assert parts == [("dialogue", "No corras tanto, pequeño."), ("aside", "dijo su hermano Guy."),
                     ("dialogue", "Los mozos me han dicho algo.")]


def test_dash_dialogue_comma_and_no_space():
    assert split_dash_dialogue("—¡Oh!, eso es un ejemplo—repuso la Hermana—. Todo me molesta.") == [
        ("dialogue", "¡Oh!, eso es un ejemplo."), ("aside", "repuso la Hermana."), ("dialogue", "Todo me molesta.")]
    assert split_dash_dialogue("—Mira —dijo él— eso es todo") == [
        ("dialogue", "Mira,"), ("aside", "dijo él"), ("dialogue", "eso es todo")]


def test_dash_parenthetical_in_narration():
    parts = split_dash_dialogue("Las lágrimas —lágrimas de rabia— brotaban de sus ojos.")
    assert [r for r, _ in parts] == ["narration", "aside", "narration"]


def test_quote_dialogue():
    assert split_quote_dialogue('"I know," she said, "but not now." Then she left.') == [
        ("dialogue", "I know,"), ("aside", "she said,"), ("dialogue", "but not now."), ("narration", "Then she left.")]


def test_detect_dialogue_style():
    dash = Book("t", "a", "es", [Chapter("c", [Block(PARAGRAPH, "—Hola —dijo."), Block(PARAGRAPH, "Fue.")])])
    quotes = Book("t", "a", "en", [Chapter("c", [Block(PARAGRAPH, '"Hi," he said.')])])
    assert detect_dialogue_style(dash, ES) == "dash"
    assert detect_dialogue_style(quotes, EN) == "quotes"


# ---------------------------------------------------------------- sentences
def test_sentence_split_keeps_spanish_punctuation():
    assert split_sentences("¿Qué te pasa? Tienes frío. ¡Nada! Mi padre... extendió la mano. Dime: ¿por qué?") == [
        "¿Qué te pasa?", "Tienes frío.", "¡Nada!", "Mi padre...", "extendió la mano.", "Dime: ¿por qué?"]


def test_split_long_prefers_clause_boundaries():
    s = ("Cuando llegó la noche el viajero se sentó junto al fuego de la posada; nadie le habló durante horas, "
         "y él tampoco quiso hablar con nadie que no fuera el viejo posadero del pueblo.")
    parts = split_long(s, 100)
    assert len(parts) >= 2 and parts[0].endswith(";")
    assert " ".join(parts) == s


def test_speakable_removes_quotes_and_dashes():
    assert speakable('Era una "Vida de San Bernardo" (en latín).') == "Era una Vida de San Bernardo, en latín."


# ---------------------------------------------------------------- planner
def _chapter():
    return Chapter("Uno", [
        Block(HEADING, "CAPÍTULO I\nLa llegada", level=1),
        Block(PARAGRAPH, "Llegó al pueblo. Nadie salió."),
        Block(PARAGRAPH, "—¿Quién eres? —preguntó la niña—. No te conozco."),
        Block(PARAGRAPH, "—Un viajero."),
        Block(SCENE_BREAK),
        Block(PARAGRAPH, "Se fue.", notes=["Nota del autor."]),
        Block(VERSE, "Caminante, no hay camino,\nse hace camino al andar."),
    ])


def test_plan_roles_pauses_and_rates():
    p = Profile()
    planner = Planner(ES, p)
    planner.style = "dash"
    utts = planner.plan_chapter(_chapter())
    texts = [u.text for u in utts]
    assert texts[:2] == ["Capítulo uno.", "La llegada."]
    assert utts[1].pause_ms == p.heading[0]
    q = texts.index("¿Quién eres?")
    assert utts[q].role == "dialogue" and utts[q].pause_ms == p.aside
    assert utts[q + 1].role == "aside" and utts[q + 1].rate == p.rate_aside
    assert utts[q + 2].pause_ms >= p.dialogue_turn  # a new speaker follows
    assert utts[texts.index("Un viajero.")].pause_ms >= p.scene_break
    note = next(u for u in utts if u.role == "note")
    assert note.text.startswith("Nota: ")
    assert [u.role for u in utts[-2:]] == ["verse", "verse"]
    assert utts[-1].pause_ms == p.chapter_end


def test_notes_modes():
    for mode, expect in (("skip", 0), ("end", 1), ("inline", 1)):
        planner = Planner(ES, Profile(notes=mode))
        utts = planner.plan_chapter(_chapter())
        assert sum(u.role == "note" for u in utts) == expect
    planner = Planner(ES, Profile(notes="end"))
    assert planner.plan_chapter(_chapter())[-1].role == "note"


def test_lexicon_overrides_pronunciation():
    planner = Planner(ES, Profile(), {"Clairvaux": "Clervó"})
    utts = planner.plan_chapter(Chapter("c", [Block(PARAGRAPH, "Fue a clairvaux y a Clairvaux.")]))
    assert utts[0].text == "Fue a Clervó y a Clervó."


def test_profile_from_dict_rejects_typos():
    assert Profile.from_dict({"paragraph": 900}).paragraph == 900
    with pytest.raises(ValueError):
        Profile.from_dict({"paragrah": 900})


# ---------------------------------------------------------------- EPUB parsing
def test_parse_xhtml_semantics():
    doc = parse_xhtml("""<html xmlns:epub="http://www.idpf.org/2007/ops" lang="es"><body>
      <h2>EL VIEJO<br/>GUERRERO</h2><p class="epigraph">"...su honradez."</p>
      <p>Texto con nota<a epub:type="noteref" href="#n1">1</a> y <em>énfasis</em>.</p>
      <hr/><blockquote class="verse"><p>Verso uno<br/>verso dos</p></blockquote>
      <aside epub:type="footnote" id="n1"><a class="back" href="#r1">1</a> La nota.</aside></body></html>""")
    kinds = [b.kind for b in doc.blocks]
    assert kinds == ["heading", "quote", "paragraph", "scene_break", "verse"]
    assert doc.blocks[0].text == "EL VIEJO\nGUERRERO" and doc.blocks[0].level == 2
    assert doc.blocks[2].text == "Texto con nota y énfasis." and doc.blocks[2].notes == ["n1"]
    assert doc.blocks[2].emphasis == ["énfasis"]
    assert doc.notes == {"n1": "La nota."}


def _make_epub(path, files):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:'
                   'xmlns:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        items = "".join(f'<item id="i{i}" href="{n}" media-type="application/xhtml+xml"/>' for i, n in enumerate(files))
        spine = "".join(f'<itemref idref="i{i}"/>' for i in range(len(files)))
        z.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
                   'version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Libro</dc:title>'
                   f'<dc:creator>Autora</dc:creator><dc:language>es</dc:language></metadata><manifest>{items}'
                   f'</manifest><spine>{spine}</spine></package>')
        for n, body in files.items():
            z.writestr(f"OEBPS/{n}", f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>')


def test_read_epub_folds_part_pages_skips_toc_and_splits(tmp_path):
    toc = "<h1>Índice</h1>" + "".join(f'<p><a href="c{i}.xhtml">Capítulo {i}</a></p>' for i in range(6))
    p = tmp_path / "b.epub"
    _make_epub(p, {"toc.xhtml": toc, "part.xhtml": "<h1>PRIMERA PARTE</h1>",
                   "c1.xhtml": "<h2>Uno</h2><p>Texto uno.</p><h2>Dos</h2><p>Texto dos.</p>"})
    book = load_book(str(p))
    assert (book.title, book.author, book.language) == ("Libro", "Autora", "es")
    assert [c.title for c in book.chapters] == ["PRIMERA PARTE — Uno", "Dos"]
    assert book.chapters[0].blocks[0].text == "PRIMERA PARTE"


@pytest.fixture(scope="module")
def sample_pdf(tmp_path_factory):
    d = tmp_path_factory.mktemp("ra")
    pdf = d / "sample.pdf"
    build_sample(str(pdf))
    return pdf


def test_pdf_source_uses_pdf2epub_structure(sample_pdf):
    book = load_book(str(sample_pdf))
    assert book.language == "es"
    titles = [c.title for c in book.chapters]
    assert "CAPÍTULO I. La llegada" in titles and "CAPÍTULO II. El regreso" in titles
    blocks = [b for c in book.chapters for b in c.blocks]
    assert any(b.kind == SCENE_BREAK for b in blocks)
    assert any(b.kind == VERSE and "se hace camino" in b.text for b in blocks)
    assert any("1950" in n for b in blocks for n in b.notes)
    # running heads and page numbers never reach the listener
    assert not any(b.text.strip().isdigit() for b in blocks if b.text != "2024")


# ---------------------------------------------------------------- audio
class FakeEngine:
    """A tone whose length is proportional to the text, padded with silence like a real voice."""

    sample_rate = 16000
    name = "fake"

    def synthesize(self, text, rate=1.0):
        n = int(self.sample_rate * 0.05 * len(text.split()) / rate)
        t = np.arange(n) / self.sample_rate
        tone = 0.3 * np.sin(2 * np.pi * 220 * t).astype(np.float32)
        pad = np.zeros(self.sample_rate // 5, dtype=np.float32)
        return np.concatenate([pad, tone, pad])


def test_trim_and_leveller():
    sr = 16000
    x = np.concatenate([np.zeros(sr), 0.5 * np.ones(sr // 2), np.zeros(sr)]).astype(np.float32)
    y = audio.trim(x, sr)
    assert abs(y.size - sr // 2) < sr * 0.1
    lev = audio.Leveller(target_rms=0.1)
    out = lev(0.02 * np.ones(1000, dtype=np.float32))
    assert abs(float(np.sqrt(np.mean(out ** 2))) - 0.1) < 0.01


def test_render_durations_match_plan(tmp_path):
    planner = Planner(ES, Profile())
    book = Book("Libro", "Autora", "es", [_chapter(), Chapter("Dos", [Block(PARAGRAPH, "Fin del libro.")])])
    plan = planner.plan(book)
    tracks = organize(book, plan, Layout(min_minutes=0))
    res = render(tracks, Voices(FakeEngine()), tmp_path, "wav", lead_ms=0, log=lambda m: None)
    assert [r.path.name for r in res.tracks] == ["01 - Uno.wav", "02 - Dos.wav"]
    assert (tmp_path / "playlist.m3u8").read_text().splitlines()[2] == "01 - Uno.wav"
    with wave.open(str(res.tracks[0].path)) as w:
        seconds = w.getnframes() / w.getframerate()
    pauses = sum(u.pause_ms for u in plan.chapters[0]) / 1000
    speech = sum(0.05 * len(u.text.split()) / u.rate for u in plan.chapters[0])
    assert abs(seconds - (pauses + speech)) < 0.1 * len(plan.chapters[0])  # silences were trimmed, pauses exact
    # a second run resumes instead of rendering again
    again = render(tracks, Voices(FakeEngine()), tmp_path, "wav", log=lambda m: None)
    assert all(r.skipped for r in again.tracks)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_m4b_has_chapters(tmp_path):
    import json
    import subprocess
    book = Book("Libro", "Autora", "es", [_chapter(), Chapter("Dos", [Block(PARAGRAPH, "Fin.")])])
    plan = Planner(ES, Profile()).plan(book)
    tracks = organize(book, plan, Layout(min_minutes=0))
    res = render(tracks, Voices(FakeEngine()), tmp_path, "m4b", title="Libro", author="Autora", log=lambda m: None)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(res.audiobook)],
                           capture_output=True, text=True)
    assert [c["tags"]["title"] for c in json.loads(probe.stdout)["chapters"]] == ["Uno", "Dos"]


def test_cli_analyze_writes_report(sample_pdf, tmp_path, capsys):
    assert cli_main(["analyze", str(sample_pdf), "-o", str(tmp_path)]) == 0
    report = (tmp_path / "report" / "report.md").read_text(encoding="utf-8")
    assert "Read-aloud report" in report and "dash" in report
    plan = (tmp_path / "report" / "plan.tsv").read_text(encoding="utf-8")
    assert "Capítulo uno." in plan and "Nota: La posada del Cuervo, cerrada desde mil novecientos cincuenta." in plan


# ---------------------------------------------------------------- organisation into files
def test_heading_phrases():
    assert heading_phrases("SEGUNDA PARTE\nLOS HERMANOS\nMAYORES") == ["SEGUNDA PARTE", "LOS HERMANOS MAYORES"]
    assert heading_phrases("II\nLA MADRE\n(BEATA ALICE)") == ["II", "LA MADRE", "(BEATA ALICE)"]
    assert heading_title("II\nLA MADRE\n(BEATA ALICE)") == "II. LA MADRE (BEATA ALICE)"


def _long_book():
    """Two parts; the first chapter is long with sections and a scene break; tiny front matter."""
    para = "Era una mañana fría cuando el viajero llegó al pueblo y nadie salió a recibirlo. " * 6
    ch1 = [Block(HEADING, "PRIMERA PARTE", level=1), Block(HEADING, "EL VIAJE", level=2)]
    for s in range(4):
        ch1 += [Block(HEADING, f"Sección {s + 1}", level=3)] + [Block(PARAGRAPH, para) for _ in range(8)]
        if s == 1:
            ch1 += [Block(SCENE_BREAK)] + [Block(PARAGRAPH, para) for _ in range(8)]
    return Book("El libro", "Autora", "es", [
        Chapter("EL LIBRO", [Block(VERSE, "EL LIBRO\nAutora")]),
        Chapter("DEDICATORIA", [Block(PARAGRAPH, "A mi madre.")]),
        Chapter("Prólogo", [Block(HEADING, "Prólogo", level=2)] + [Block(PARAGRAPH, para) for _ in range(4)]),
        Chapter("PRIMERA PARTE — EL VIAJE", ch1),
        Chapter("SEGUNDA PARTE — LA VUELTA", [Block(HEADING, "SEGUNDA PARTE", level=1),
                                               Block(HEADING, "LA VUELTA", level=2), Block(PARAGRAPH, para)]),
        Chapter("EL FINAL", [Block(HEADING, "EL FINAL", level=2), Block(PARAGRAPH, para)]),
    ])


def test_find_parts():
    assert find_parts(_long_book()) == [None, None, None, "PRIMERA PARTE", "SEGUNDA PARTE", None]


def test_organize_folders_splits_and_merges():
    book = _long_book()
    plan = Planner(ES, Profile()).plan(book)
    tracks = organize(book, plan, Layout(max_minutes=8, min_minutes=1))
    folders = [t.folder for t in tracks]
    assert folders[0] == "00 - El libro"
    assert {"01 - Primera parte", "02 - Segunda parte"} <= set(folders)
    # the title page and dedication are merged into the prologue's track
    assert tracks[0].chapters == [0, 1, 2] and tracks[0].title == "El libro"
    # the long chapter is split, each piece starts at a section heading or the scene break
    pieces = [t for t in tracks if t.chapters == [3]]
    assert len(pieces) >= 3 and all(t.seconds <= 8 * 60 * 1.05 for t in pieces)
    for t in pieces[1:]:
        first = book.chapters[3].blocks[t.utterances[0].block]
        prev = book.chapters[3].blocks[t.utterances[0].block - 1]
        assert first.kind == HEADING or prev.kind == SCENE_BREAK
    assert pieces[0].filename.endswith(f"El viaje (1-{len(pieces)})")
    # the two short chapters of part two stay in their own folder
    assert all(t.folder == "02 - Segunda parte" for t in tracks if 4 in t.chapters or 5 in t.chapters)
    numbers = [t.filename.split(" - ")[0] for t in tracks]
    assert numbers == sorted(numbers) and len(set(numbers)) == len(numbers)


def test_split_never_cuts_inside_a_paragraph():
    book = Book("b", "a", "es", [Chapter("c", [Block(PARAGRAPH, "Una frase corta aquí. " * 40) for _ in range(20)])])
    plan = Planner(ES, Profile()).plan(book)
    pieces = split_chapter(book, 0, plan.chapters[0], 120)
    assert len(pieces) > 1
    for a, b in zip(pieces, pieces[1:]):
        assert a[-1].block != b[0].block


def _voice_ready(voice):
    from readaloud import voices
    try:
        import piper  # noqa: F401  (only checking availability)
    except ImportError:
        return False
    return voices.is_installed(voice)


@pytest.mark.skipif(not _voice_ready("es_ES-davefx-medium"), reason="Piper or the default Spanish voice is not installed")
def test_real_piper_voice(tmp_path):
    from readaloud.voices import load_engine
    engine = load_engine("es_ES-davefx-medium", "es", auto_download=False)
    normal = audio.trim(engine.synthesize("¿Adónde vas tan temprano, Gerardo?"), engine.sample_rate)
    fast = audio.trim(engine.synthesize("¿Adónde vas tan temprano, Gerardo?", rate=1.5), engine.sample_rate)
    assert normal.size > engine.sample_rate  # more than a second of speech
    assert fast.size < normal.size * 0.8  # the rate reaches the voice


def test_default_spanish_voice_uses_expressive_settings():
    from readaloud.voices import DEFAULTS, find, resolve
    v = find(DEFAULTS["es"])
    assert resolve(DEFAULTS["es"]) == ("es_ES-davefx-medium", None)
    assert (v.noise_scale, v.noise_w) == (0.8, 1.0)
