"""How a line of dialogue is said, read from the words around it.

Punctuation already shapes a voice's intonation (¿…?, ¡…!). What it can't say is
*how* a line is delivered: "—susurró", "con la voz quebrada, murmuró:", "rugió
Rodrigo". Those cues are in the narrator's words: the aside inside the
paragraph ("—dijo, entre lágrimas—") and a narration paragraph ending in a colon
that introduces the speech ("Después, casi en un susurro, dijo:").

Each cue maps to a *manner*, and each manner to a change in pace, loudness and
the pause before the line. The changes are bounded so the listener never has
to reach for the volume, but a shout stays louder and a whisper softer than
ordinary speech: the narrator voice is levelled once, and these changes are
applied on top of that level.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Manner:
    name: str
    rate: float      # relative speaking rate (>1 faster)
    gain_db: float   # loudness change against ordinary speech
    pause_ms: int    # extra silence before the line


MANNERS = {m.name: m for m in [
    Manner("shout", 1.05, 3.0, 0),
    Manner("angry", 1.06, 2.0, 0),
    Manner("urgent", 1.08, 1.0, 0),
    Manner("joyful", 1.04, 1.0, 0),
    Manner("afraid", 1.05, -1.5, 100),
    Manner("murmur", 0.94, -3.0, 100),
    Manner("whisper", 0.9, -6.0, 200),
    Manner("sad", 0.9, -2.5, 300),
    Manner("tender", 0.93, -2.0, 150),
    Manner("solemn", 0.9, 0.0, 300),
]}

# cues, without accents and separated by commas; a cue is a word or a phrase
CUES = {
    "es": {
        "whisper": "susurro, susurra, susurraba, susurraron, susurrando, en voz baja, en voz muy baja, en un susurro, "
                   "al oido, bajando la voz, musito, musita, casi sin voz, con un hilo de voz",
        "murmur": "murmuro, murmura, murmuraba, murmuraron, entre dientes, mascullo, masculla, farfullo",
        "shout": "grito, grita, gritaba, gritaron, gritando, chillo, chilla, vocifero, vociferando, bramo, clamo, "
                 "a gritos, a voz en grito, alzando la voz, levantando la voz, en voz alta, exclamo, exclama",
        "angry": "rugio, ruge, gruno, grune, espeto, increpo, airado, airada, con ira, con rabia, con furia, furioso, "
                 "furiosa, enfadado, enfadada, indignado, indignada, colerico, colerica, iracundo, iracunda, enojado, "
                 "enojada, con dureza, con aspereza, secamente",
        "sad": "sollozo, solloza, sollozando, gimio, gime, suspiro, suspira, lloro, llora, llorando, entre lagrimas, "
               "entre sollozos, voz quebrada, voz rota, tristemente, con tristeza, apenado, apenada, abatido, abatida, "
               "desconsolado, desconsolada, con pena, con amargura, amargamente",
        "afraid": "balbuceo, balbucea, tartamudeo, tartamudea, temblando, temblorosa, tembloroso, con miedo, aterrado, "
                  "aterrada, asustado, asustada, con temor, espantado, espantada",
        "tender": "con dulzura, con ternura, dulcemente, tiernamente, suavemente, con carino, carinosamente, "
                  "con suavidad, con afecto",
        "solemn": "solemnemente, con solemnidad, gravemente, con gravedad, pausadamente",
        "urgent": "apresuradamente, con prisa, rapidamente, impaciente, impacientemente, con urgencia, "
                  "precipitadamente",
        "joyful": "rio, rie, riendo, entre risas, alegremente, con alegria, jubiloso, jubilosa, sonriendo",
    },
    "en": {
        "whisper": "whispered, whispers, whispering, in a low voice, under his breath, under her breath, "
                   "in a whisper, barely audible",
        "murmur": "murmured, murmurs, muttered, mutters, mumbled",
        "shout": "shouted, shouts, yelled, yells, cried out, screamed, bellowed, roared, at the top of",
        "angry": "snapped, growled, snarled, angrily, furiously, in anger, fiercely, harshly",
        "sad": "sobbed, sobbing, sighed, tearfully, sadly, in tears, voice breaking, voice broke, mournfully",
        "afraid": "stammered, stuttered, trembling, fearfully, nervously",
        "tender": "gently, tenderly, softly, kindly, sweetly",
        "solemn": "solemnly, gravely",
        "urgent": "hurriedly, urgently, quickly, impatiently",
        "joyful": "laughed, laughing, cheerfully, happily, joyfully",
    },
}
# when several cues appear, the stronger reading wins (a whispered sad line is whispered)
VOICE_CUES = {"whisper", "murmur", "shout"}
PRIORITY = ["whisper", "shout", "murmur", "sad", "angry", "afraid", "tender", "solemn", "urgent", "joyful"]


def fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


class DeliveryReader:
    def __init__(self, language: str):
        cues = CUES.get(language[:2], CUES["en"])
        self.patterns = []
        for manner in PRIORITY:
            alts = [re.escape(c.strip()).replace(r"\ ", r"\s+") for c in cues[manner].split(",") if c.strip()]
            self.patterns.append((manner, re.compile(r"\b(?:" + "|".join(alts) + r")\b")))

    def manner(self, *texts: str) -> Manner | None:
        """The manner described in the narrator's words around a line, or None.

        A voice cue (whisper, murmur, shout) and a feeling (sad, angry…) can come together, as in
        "con la voz quebrada, murmuró": the voice cue sets the loudness, both shape the pace.
        """
        joined = fold(" ".join(t for t in texts if t))
        if not joined:
            return None
        found = [MANNERS[name] for name, pat in self.patterns if pat.search(joined)]
        if not found:
            return None
        voice = next((m for m in found if m.name in VOICE_CUES), None)
        feeling = next((m for m in found if m.name not in VOICE_CUES), None)
        if not (voice and feeling):
            return found[0]
        rate = min(1.12, max(0.88, voice.rate * feeling.rate))
        return Manner(f"{voice.name}+{feeling.name}", round(rate, 3), voice.gain_db,
                      max(voice.pause_ms, feeling.pause_ms))


def scaled(m: Manner, strength: float) -> tuple[float, float, int]:
    """(rate, gain_db, pause_ms) with the change scaled by strength (0 = off, 1 = default)."""
    return 1 + (m.rate - 1) * strength, m.gain_db * strength, int(m.pause_ms * strength)


__all__ = ["DeliveryReader", "Manner", "MANNERS", "scaled"]
