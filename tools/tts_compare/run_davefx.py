"""Read the passage with readaloud's default Spanish voice (Piper davefx, expressive settings)."""
import json
import subprocess
import sys
import time
from pathlib import Path

here = Path(__file__).parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
ref = (here / "reference.txt").read_text(encoding="utf-8").strip()
# the other voices get the same text with numbers already spelled out, so only the voices differ
from readaloud.lang import get_language  # noqa: E402
es = get_language("es")
passage = (here / "passage.txt").read_text(encoding="utf-8").splitlines()
(out / "passage_spoken.txt").write_text("\n".join(es.normalize(p) for p in passage if p.strip()) + "\n", encoding="utf-8")
subprocess.run(["readaloud", "say", ref, "-o", str(out / "reference.wav"), "--voice", "es-male"], check=True)
t = time.time()
r = subprocess.run(["readaloud", "say", (here / "passage.txt").read_text(encoding="utf-8"), "-o", str(out / "davefx.wav"),
                    "--voice", "es-male"], check=True, capture_output=True, text=True)
compute = time.time() - t
seconds = float(r.stdout.split("(")[1].split(" s")[0])
(out / "davefx.json").write_text(json.dumps({"load": 0, "paragraphs": [{"seconds": seconds, "compute": compute}]}, indent=1))
print(r.stdout)
