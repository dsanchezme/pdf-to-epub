"""Ask the local LLM which names a Spanish voice would misread and how to respell them, then let the
narrator voice say each name as written and as respelled, so a reader can check them by ear.

usage: run_names.py OUT_DIR REPO FILE_PATTERN
"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from huggingface_hub import hf_hub_download, list_repo_files
from llama_cpp import Llama

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from readaloud import audio  # noqa: E402
from readaloud.voices import load_engine  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
repo, pattern = sys.argv[2], sys.argv[3]
fname = next(f for f in list_repo_files(repo) if re.search(pattern, f, re.I))
llm = Llama(model_path=hf_hub_download(repo, fname), n_ctx=8192, n_threads=4, verbose=False)
names = [n for n in (Path(__file__).parent / "names.txt").read_text(encoding="utf-8").split() if n]

schema = {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "object", "properties": {
    "name": {"type": "string"}, "kind": {"type": "string", "enum": ["person", "place", "other"]},
    "origin": {"type": "string", "enum": ["spanish", "french", "english", "latin", "german", "italian", "other"]},
    "spanish_reader_says": {"type": "string"}, "needs_respelling": {"type": "boolean"}},
    "required": ["name", "kind", "origin", "spanish_reader_says", "needs_respelling"]}}}, "required": ["names"]}
prompt = f"""Estos nombres propios aparecen en una novela en español sobre San Bernardo de Claraval (Francia, siglo XII).
Un sintetizador de voz en español (castellano) los leerá letra por letra como si fueran palabras españolas.
Para cada nombre indica si es persona o lugar, su idioma de origen, y cómo lo diría un buen narrador español
(escrito con ortografía española para que el sintetizador lo pronuncie bien, con tilde en la sílaba tónica;
por ejemplo "Bordeaux" -> "Bordó"). Marca needs_respelling=false si el sintetizador ya lo leería bien tal como está.

Nombres: {", ".join(names)}

Responde solo en JSON. /no_think"""
t = time.time()
res = llm.create_chat_completion(messages=[{"role": "user", "content": prompt}], temperature=0.1, max_tokens=6000,
                                 response_format={"type": "json_object", "schema": schema})
gen = time.time() - t
data = json.loads(re.sub(r"<think>.*?</think>", "", res["choices"][0]["message"]["content"], flags=re.S))
data["model"], data["seconds"] = f"{repo}/{fname}", round(gen, 1)
(out / "names.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(data, ensure_ascii=False, indent=1))

# by ear: each respelled name as written, then as respelled
voice = load_engine("es-male", "es")
sr = voice.sample_rate
pieces = []
for n in data["names"]:
    if not n.get("needs_respelling"):
        continue
    for text in (n["name"], n["spanish_reader_says"]):
        pieces += [audio.fade(audio.trim(voice.synthesize(text + "."), sr), sr), audio.silence(500, sr)]
    pieces.append(audio.silence(700, sr))
if pieces:
    sf.write(out / "names.wav", np.concatenate(pieces), sr)
