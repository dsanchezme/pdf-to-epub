"""Ask a small open LLM (local, CPU, llama.cpp) who speaks each line, what each character is like,
and how each line should be delivered. Writes cast.json next to timing stats.

usage: run_cast.py OUT_DIR REPO FILE_PATTERN
"""
import json
import re
import sys
import time
from pathlib import Path

from huggingface_hub import hf_hub_download, list_repo_files
from llama_cpp import Llama

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from readaloud.prosody import split_dash_dialogue  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
repo, pattern = sys.argv[2], sys.argv[3]
fname = next(f for f in list_repo_files(repo) if re.search(pattern, f, re.I))
path = hf_hub_download(repo, fname)
print("model", repo, fname, flush=True)

paras = [p for p in (Path(__file__).parents[1] / "tts_compare" / "passage.txt").read_text(encoding="utf-8").splitlines() if p.strip()]

# number the dialogue lines; the model sees the narration around them
lines, shown = [], []
for p in paras:
    parts = split_dash_dialogue(p)
    if not any(r == "dialogue" for r, _ in parts):
        shown.append(p)
        continue
    n = len(lines) + 1
    lines.append(" ".join(t for r, t in parts if r == "dialogue"))
    shown.append(f"[L{n}] {p}")
text = "\n".join(shown)

EMOTIONS = ["neutral", "calm", "angry", "furious", "worried", "afraid", "sad", "ashamed", "pleading", "tender",
            "joyful", "surprised", "impatient", "solemn", "whispering"]
schema = {
    "type": "object",
    "properties": {
        "characters": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "aliases": {"type": "array", "items": {"type": "string"}},
            "gender": {"type": "string", "enum": ["male", "female", "unknown"]},
            "age": {"type": "string", "enum": ["child", "young", "adult", "old"]},
            "voice": {"type": "string"}}, "required": ["name", "aliases", "gender", "age", "voice"]}},
        "lines": {"type": "array", "items": {"type": "object", "properties": {
            "line": {"type": "integer"}, "speaker": {"type": "string"},
            "emotion": {"type": "string", "enum": EMOTIONS}, "intensity": {"type": "integer", "enum": [1, 2, 3]},
            "evidence": {"type": "string"}}, "required": ["line", "speaker", "emotion", "intensity", "evidence"]}},
    },
    "required": ["characters", "lines"],
}
prompt = f"""Eres un analista literario. Lee este fragmento de una novela en español. Las líneas de diálogo están marcadas [L1], [L2], …

{text}

Tareas:
1. Lista los personajes que hablan. Une los apodos o descripciones que se refieren a la misma persona (por ejemplo "el viejo", "el anciano", "padre" pueden ser el mismo personaje). Indica género, edad aproximada y una breve descripción de su voz y forma de hablar según el texto.
2. Para cada línea [Ln] indica quién habla (nombre del personaje), la emoción con que lo dice según el contexto (no solo por los signos), la intensidad de 1 a 3 y la pista del texto que lo justifica.
Responde solo en JSON. /no_think"""

t = time.time()
llm = Llama(model_path=path, n_ctx=8192, n_threads=4, verbose=False)
load = time.time() - t
t = time.time()
res = llm.create_chat_completion(messages=[{"role": "user", "content": prompt}], temperature=0.2, max_tokens=3000,
                                 response_format={"type": "json_object", "schema": schema})
gen = time.time() - t
content = res["choices"][0]["message"]["content"]
content = re.sub(r"<think>.*?</think>", "", content, flags=re.S)
cast = json.loads(content)
cast["dialogue"] = lines
cast["model"] = f"{repo}/{fname}"
cast["timing"] = {"load": round(load, 1), "analysis": round(gen, 1), "usage": res.get("usage")}
tag = re.sub(r"\W+", "-", fname.rsplit(".", 1)[0]).lower()
(out / f"cast-{tag}.json").write_text(json.dumps(cast, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(cast, ensure_ascii=False, indent=1))
