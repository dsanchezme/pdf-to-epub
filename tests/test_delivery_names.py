"""How lines are delivered (from the narrator's cues) and how foreign names are said."""
import json

import numpy as np

from readaloud.cli import main as cli_main
from readaloud.delivery import DeliveryReader
from readaloud.document import PARAGRAPH, Block, Book, Chapter
from readaloud.lang import get_language
from readaloud.names import find_names, origin, propose, respell
from readaloud.prosody import Planner, Profile
from readaloud.render import Voices, synthesize_utterances


def _plan(paragraphs, profile=None):
    book = Book("t", "a", "es", [Chapter("c", [Block(PARAGRAPH, p) for p in paragraphs])])
    return Planner(get_language("es"), profile).plan(book).chapters[0]


def test_cues_give_manner():
    d = DeliveryReader("es")
    assert d.manner("gritó, golpeando la puerta").name == "shout"
    assert d.manner("Después, casi en un susurro, dijo:").name == "whisper"
    assert d.manner("rugió Rodrigo").name == "angry"
    assert d.manner("dijo con dulzura su madre").name == "tender"
    assert d.manner("luego, con la voz quebrada, murmuró:").name == "murmur+sad"
    assert d.manner("respondió el muchacho") is None
    assert DeliveryReader("en").manner("she whispered").name == "whisper"


def test_planner_applies_delivery_to_speech_only():
    utts = _plan(["—¡Martín! ¿Dónde estás? —gritó, golpeando la puerta.",
                  "El viejo miró la torre. Después, casi en un susurro, dijo:",
                  "—Que Dios nos ayude.",
                  "—Aquí estoy, padre —respondió el muchacho."])
    speech = [u for u in utts if u.role == "dialogue"]
    assert speech[0].gain_db > 0 and speech[0].rate > 1          # shouted
    assert speech[-2].gain_db < 0 and speech[-2].rate < 1        # whispered, from the colon intro
    assert speech[-1].gain_db == 0 and speech[-1].rate == 1      # no cue: unchanged
    assert all(u.gain_db == 0 for u in utts if u.role != "dialogue")  # the narrator keeps his level


def test_delivery_can_be_turned_off():
    utts = _plan(["—¡Fuera! —gritó."], Profile(delivery=0))
    assert all(u.gain_db == 0 and u.rate == 1 for u in utts if u.role == "dialogue")


class Flat:
    sample_rate = 16000
    name = "flat"

    def synthesize(self, text, rate=1.0):
        return np.full(1600, 0.1, dtype=np.float32)


def test_gain_is_applied_after_levelling():
    utts = _plan(["Narración tranquila.", "—¡Fuera de aquí! —gritó.", "Más narración.",
                  "Después, en voz baja, dijo:", "—Vete."])
    chunks = []
    synthesize_utterances(utts, Voices(Flat()), chunks.append)
    levels = [float(np.max(np.abs(c))) for c in chunks if c.size and np.max(np.abs(c)) > 0]
    narr, shout = levels[0], max(levels)
    assert shout > narr * 1.2           # the shout stays louder
    assert min(levels) < narr * 0.7     # the whisper softer


def test_origin_and_respelling():
    assert origin("Citeaux") == "fr" and respell("Citeaux", "fr") == "Sitó"
    assert respell("Clairvaux", "fr") == "Clervó"
    assert respell("Pontigny", "fr") == "Pontiñí"
    assert respell("Guy", "fr").lower().startswith("gu")   # Spanish "gui" keeps the hard g
    assert origin("Geoffrey") == "en"
    for spanish in ["Bernardo", "Andrés", "Guillermo", "Dijón", "Eugenio", "Isabel", "Castilla", "Moisés"]:
        assert origin(spanish) == "", spanish


def _book():
    text = ("Bernardo salió de Citeaux con Guy. Entonces llegaron a Citeaux y vieron a Bernardo. "
            "Guy dijo que entonces irían a Clairvaux, y Bernardo fue a Clairvaux.")
    return Book("t", "a", "es", [Chapter("c", [Block(PARAGRAPH, text)])])


def test_find_names_skips_ordinary_words():
    names = find_names(_book())
    assert {"Citeaux", "Clairvaux", "Bernardo"} <= set(names)
    assert "Entonces" not in names  # also written in lower case: an ordinary word


def test_propose_and_cli_keeps_corrections(tmp_path, monkeypatch):
    found = {p["name"]: p["say"] for p in propose(_book())}
    assert found["Citeaux"] == "Sitó" and "Bernardo" not in found
    import readaloud.sources as sources
    monkeypatch.setattr(sources, "load_book", lambda path, lang=None, cfg=None: _book())
    lex = tmp_path / "book.lexicon.json"
    lex.write_text(json.dumps({"Citeaux": "Cîteaux-corregido"}), encoding="utf-8")
    assert cli_main(["names", str(tmp_path / "book.epub")]) == 0
    data = json.loads(lex.read_text(encoding="utf-8"))
    assert data["Citeaux"] == "Cîteaux-corregido"   # a correction made by hand survives
    assert data["Clairvaux"] == "Clervó"
