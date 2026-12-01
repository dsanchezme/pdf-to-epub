// Piper text-to-speech inside the browser, in a worker so the page stays responsive.
//
// The same two steps as the desktop readaloud: eSpeak NG turns text into phonemes
// (piper-phonemize compiled to WebAssembly), and the Piper voice model turns them into
// audio (ONNX Runtime Web). Everything is loaded from this site and cached for offline use.
//
// Messages in:  {type: "load", voice: {model, config, noise_scale, noise_w}}
//               {type: "speak", id, text, rate} | {type: "cancel", ids}
// Messages out: {type: "loaded", sampleRate, threads} | {type: "audio", id, samples, compute}
//               {type: "skipped", id} | {type: "error", id?, message}

/* global ort, createPiperPhonemize */
importScripts("piper/ort.wasm.min.js", "piper/piper_phonemize.js");

let phonemizer = null;   // the eSpeak NG module, created once
let pending = null;      // resolves with the phoneme ids printed by the current call
let session = null;
let voice = null;        // {config, noise_scale, noise_w}

async function getPhonemizer() {
  if (phonemizer) return phonemizer;
  phonemizer = await createPiperPhonemize({
    print: (line) => { if (pending) { const p = pending; pending = null; p.resolve(JSON.parse(line).phoneme_ids); } },
    printErr: (line) => { if (pending && /error/i.test(line)) { const p = pending; pending = null; p.reject(new Error(line)); } },
    locateFile: (name) => "piper/" + name,
  });
  return phonemizer;
}

async function phonemeIds(text) {
  const mod = await getPhonemizer();
  return new Promise((resolve, reject) => {
    pending = { resolve, reject };
    mod.callMain(["-l", voice.config.espeak.voice, "--input", JSON.stringify([{ text }]),
                  "--espeak_data", "/espeak-ng-data"]);
    if (pending) { pending = null; resolve([]); }  // nothing printed: nothing to say
  });
}

async function load(v) {
  const threads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 1) : 1;
  ort.env.wasm.wasmPaths = new URL("piper/", self.location.href).href;
  ort.env.wasm.numThreads = threads;
  const config = await (await fetch(v.config)).json();
  const model = await (await fetch(v.model)).arrayBuffer();
  session = await ort.InferenceSession.create(model, { executionProviders: ["wasm"], graphOptimizationLevel: "all" });
  voice = {
    config,
    noise_scale: v.noise_scale ?? config.inference.noise_scale,
    noise_w: v.noise_w ?? config.inference.noise_w,
    length_scale: config.inference.length_scale ?? 1,
  };
  await getPhonemizer();
  return { sampleRate: config.audio.sample_rate, threads };
}

async function speak(text, rate) {
  const ids = await phonemeIds(text);
  if (!ids.length) return new Float32Array(0);
  const feeds = {
    input: new ort.Tensor("int64", BigInt64Array.from(ids, BigInt), [1, ids.length]),
    input_lengths: new ort.Tensor("int64", BigInt64Array.from([BigInt(ids.length)]), [1]),
    scales: new ort.Tensor("float32", Float32Array.from([voice.noise_scale, voice.length_scale / rate, voice.noise_w]), [3]),
  };
  if (session.inputNames.includes("sid")) feeds.sid = new ort.Tensor("int64", BigInt64Array.from([0n]), [1]);
  const out = await session.run(feeds);
  return out.output.data;
}

// one job at a time, in order; jobs the page no longer needs are skipped
let queue = Promise.resolve();
const cancelled = new Set();
self.onmessage = (e) => {
  const msg = e.data;
  if (msg.type === "cancel") { msg.ids.forEach((id) => cancelled.add(id)); return; }
  queue = queue.then(async () => {
    try {
      if (msg.type === "speak" && cancelled.delete(msg.id)) {
        self.postMessage({ type: "skipped", id: msg.id });
      } else if (msg.type === "load") {
        self.postMessage({ type: "loaded", ...(await load(msg.voice)) });
      } else if (msg.type === "speak") {
        const t0 = performance.now();
        const samples = await speak(msg.text, msg.rate || 1);
        self.postMessage({ type: "audio", id: msg.id, samples, compute: (performance.now() - t0) / 1000 },
                         [samples.buffer]);
      }
    } catch (err) {
      self.postMessage({ type: "error", id: msg.id, message: String(err && err.message || err) });
    }
  });
};
