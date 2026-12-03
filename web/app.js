// Reading Tools Reader: an offline, installable web app that reads EPUB books aloud.
//
// The book is parsed and planned by readaloud's Python code running in Pyodide
// (the same rules as the command line tool). Speech comes either from a Piper
// voice running inside the browser (the same voices as the command line tool,
// downloaded once and kept for offline use, played as ordinary audio so it
// continues with the screen locked) or from the device's own voices through
// the Web Speech API. Books and reading positions are stored on the device.

const $ = (id) => document.getElementById(id);
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};

// ------------------------------------------------------------------ book storage (IndexedDB)
const db = new Promise((resolve, reject) => {
  const req = indexedDB.open("reading-tools", 1);
  req.onupgradeneeded = () => req.result.createObjectStore("books", { keyPath: "id" });
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => reject(req.error);
});
async function tx(mode, fn) {
  const d = await db;
  return new Promise((resolve, reject) => {
    const t = d.transaction("books", mode);
    const r = fn(t.objectStore("books"));
    t.oncomplete = () => resolve(r && r.result);
    t.onerror = () => reject(t.error);
  });
}
const books = {
  all: () => tx("readonly", (s) => s.getAll()),
  get: (id) => tx("readonly", (s) => s.get(id)),
  put: (b) => tx("readwrite", (s) => s.put(b)),
  del: (id) => tx("readwrite", (s) => s.delete(id)),
};

// ------------------------------------------------------------------ Python (Pyodide)
let py = null;
async function startPython() {
  const pyodide = await loadPyodide({ indexURL: "pyodide/" });
  const files = await (await fetch("py/manifest.json")).json();
  for (const f of files) {
    const src = await (await fetch("py/" + f)).text();
    const dir = f.split("/").slice(0, -1).join("/");
    if (dir) pyodide.FS.mkdirTree("/home/pyodide/" + dir);
    pyodide.FS.writeFile("/home/pyodide/" + f, src);
  }
  pyodide.runPython("import sys; sys.path.insert(0, '/home/pyodide')");
  return { pyodide, bridge: pyodide.pyimport("bridge") };
}

// ------------------------------------------------------------------ speech
const synth = window.speechSynthesis;
const TEST = new URLSearchParams(location.search).has("test");

function voicesFor(lang) {
  const all = synth ? synth.getVoices() : [];
  const exact = all.filter((v) => v.lang.toLowerCase().startsWith(lang));
  return exact.length ? exact : all;
}

function rankVoice(v) {
  // offline voices first; then voices that sound better (names used by Android, iOS and desktops)
  let s = v.localService ? 10 : 0;
  if (/natural|neural|enhanced|premium|siri/i.test(v.name)) s += 5;
  if (/google/i.test(v.name)) s += 2;
  return s;
}

class Speaker {
  constructor() { this.generation = 0; }
  cancel() { this.generation++; if (synth) synth.cancel(); clearTimeout(this.timer); }
  // speak one utterance, then wait its planned pause; resolves false if cancelled
  say(u, opts) {
    const gen = this.generation;
    const [text, role, pause, rate, , gain = 0] = u;
    return new Promise((resolve) => {
      const after = () => {
        if (gen !== this.generation) return resolve(false);
        this.timer = setTimeout(() => resolve(gen === this.generation), pause * opts.pauses);
      };
      if (TEST || !synth) {  // automated tests: no audio device, keep the timing logic
        this.timer = setTimeout(after, TEST ? 5 : text.length * 60);
        return;
      }
      const ut = new SpeechSynthesisUtterance(text);
      ut.lang = opts.lang;
      if (opts.voice) ut.voice = opts.voice;
      ut.rate = Math.max(0.3, Math.min(3, rate * opts.speed));
      ut.volume = Math.min(1, Math.pow(10, gain / 20));  // system voices can only get softer
      ut.pitch = role === "aside" || role === "note" ? 0.92 : role === "heading" ? 0.97 : 1;
      let done = false;
      const finish = () => { if (!done) { done = true; clearTimeout(watchdog); after(); } };
      ut.onend = finish;
      ut.onerror = finish;
      // some engines never fire onend: give up after a generous estimate
      const watchdog = setTimeout(finish, (text.length / (8 * opts.speed) + 6) * 1000);
      synth.speak(ut);
    });
  }
}

// ------------------------------------------------------------------ Piper voices (in the browser)
// The engine and the voices are downloaded once into their own cache and then work offline.
// Audio is generated ahead in a worker and played through an <audio> element in chunks of a
// few sentences, so it keeps playing with the screen locked and shows the lock-screen controls.
const PIPER_CACHE = "piper-files";
const piper = { info: null, worker: null, voiceId: null, ready: null, sampleRate: 22050, jobs: new Map(), nextJob: 0 };

async function piperInfo() {
  if (!piper.info) {
    try { piper.info = await (await fetch("voices.json")).json(); } catch { piper.info = { engine: [], voices: [], sizes: {} }; }
  }
  return piper.info;
}
const piperFiles = (v) => [...piper.info.engine, ...v.files];
const piperBytes = (v) => piperFiles(v).reduce((n, f) => n + (piper.info.sizes[f] || 0), 0);
const mb = (bytes) => `${Math.round(bytes / 1e6)} MB`;

async function piperInstalled(v) {
  if (!("caches" in window)) return false;
  const c = await caches.open(PIPER_CACHE);
  for (const f of piperFiles(v)) if (!(await c.match(new URL(f, location.href).href))) return false;
  return true;
}

async function downloadPiper(v, onProgress) {
  if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
  const c = await caches.open(PIPER_CACHE);
  const total = piperBytes(v);
  let done = 0;
  for (const f of piperFiles(v)) {
    const url = new URL(f, location.href).href;
    if (await c.match(url)) { done += piper.info.sizes[f] || 0; onProgress(done / total); continue; }
    const r = await fetch(url, { cache: "no-store" });
    if (!r.ok) throw new Error(`${f}: HTTP ${r.status}`);
    const reader = r.body.getReader();
    const chunks = [];
    for (;;) {
      const { done: end, value } = await reader.read();
      if (end) break;
      chunks.push(value);
      done += value.length;
      onProgress(Math.min(1, done / total));
    }
    const type = r.headers.get("Content-Type") || "application/octet-stream";
    await c.put(url, new Response(new Blob(chunks, { type }), { headers: { "Content-Type": type } }));
  }
}

function piperEngine(v) {
  if (piper.voiceId === v.id) return piper.ready;
  if (!piper.worker) {
    piper.worker = new Worker("piper-worker.js");
    piper.worker.onmessage = (e) => {
      const m = e.data;
      if (m.type === "loaded") { piper.sampleRate = m.sampleRate; piper.threads = m.threads; piper.onReady.resolve(); }
      else if (m.type === "audio" || m.type === "skipped") {
        const job = piper.jobs.get(m.id);
        piper.jobs.delete(m.id);
        if (job) job.resolve(m.type === "audio" ? m.samples : null);
      } else if (m.type === "error") {
        const job = piper.jobs.get(m.id);
        if (job) { piper.jobs.delete(m.id); job.reject(new Error(m.message)); }
        else { piper.voiceId = null; piper.onReady.reject(new Error(m.message)); }
      }
    };
  }
  piper.voiceId = v.id;
  piper.ready = new Promise((resolve, reject) => { piper.onReady = { resolve, reject }; });
  piper.worker.postMessage({ type: "load", voice: { model: v.files[0], config: v.config,
                                                    noise_scale: v.noise_scale, noise_w: v.noise_w } });
  return piper.ready;
}

function piperSynth(text, rate) {
  const id = ++piper.nextJob;
  const promise = new Promise((resolve, reject) => piper.jobs.set(id, { resolve, reject }));
  piper.worker.postMessage({ type: "speak", id, text, rate });
  promise.jobId = id;
  return promise;
}

function piperCancel(ids) { if (piper.worker && ids.length) piper.worker.postMessage({ type: "cancel", ids }); }

// 16-bit WAV with the planned silence after each piece
function toWav(pieces, rate) {
  const n = pieces.reduce((k, p) => k + p.samples.length + Math.round((p.pause / 1000) * rate), 0);
  const view = new DataView(new ArrayBuffer(44 + n * 2));
  const str = (o, t) => { for (let i = 0; i < t.length; i++) view.setUint8(o + i, t.charCodeAt(i)); };
  str(0, "RIFF"); view.setUint32(4, 36 + n * 2, true); str(8, "WAVE"); str(12, "fmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); str(36, "data"); view.setUint32(40, n * 2, true);
  let o = 44;
  for (const p of pieces) {
    const g = Math.pow(10, (p.gain || 0) / 20);  // shouted lines louder, whispered ones softer
    for (const x of p.samples) {
      let y = x * g;
      if (Math.abs(y) > 0.9) y = Math.tanh(y * 1.1) / Math.tanh(1.1);  // soft limit instead of clipping
      view.setInt16(o, Math.max(-1, Math.min(1, y)) * 32767, true); o += 2;
    }
    o += Math.round((p.pause / 1000) * rate) * 2;  // silence (already zero)
  }
  return new Blob([view.buffer], { type: "audio/wav" });
}

class PiperPlayer {
  constructor() {
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.generation = 0;
    this.pending = new Map();  // key → promise of samples
  }
  key(u, opts) { return `${u[0]}|${(u[3] * opts.speed).toFixed(3)}`; }
  get(u, opts) {
    const k = this.key(u, opts);
    if (!this.pending.has(k)) {
      const p = piperSynth(u[0], u[3] * opts.speed);
      p.then(() => { p.settled = true; }, () => this.pending.delete(k));
      this.pending.set(k, p);
    }
    return this.pending.get(k);
  }
  // keep the worker busy with the next sentences; forget audio that is no longer near
  ahead(utts, from, opts, count = 14) {
    const keep = new Set();
    for (let i = from; i < Math.min(utts.length, from + count); i++) { keep.add(this.key(utts[i], opts)); this.get(utts[i], opts); }
    const drop = [];
    for (const [k, p] of this.pending) if (!keep.has(k)) { this.pending.delete(k); if (p.jobId) drop.push(p.jobId); }
    piperCancel(drop);
  }
  // iPhones only let audio start from a tap: start the element (silently) inside the tap itself
  unlock() {
    if (!this.silence) this.silence = URL.createObjectURL(toWav([{ samples: new Float32Array(1), pause: 50 }], 22050));
    if (!this.audio.paused) return;
    this.audio.src = this.silence;
    this.audio.play().catch(() => {});
  }
  cancel() {
    this.generation++;
    this.cancelling = true;
    this.audio.pause();
    this.cancelling = false;
    if (this.finish) this.finish(false);
  }
  // Play utterances from `from` as one audio file: the first one, plus the following ones that are
  // already generated (up to about 20 seconds). Calls onUtterance(i) as each one starts.
  async playChunk(utts, from, opts, onUtterance) {
    const gen = this.generation;
    this.ahead(utts, from, opts);
    const pieces = [];
    let seconds = 0;
    for (let i = from; i < utts.length; i++) {
      const p = this.get(utts[i], opts);
      if (i > from && (!p.settled || seconds > 20 || pieces.length >= 12)) break;
      const samples = await p;
      if (gen !== this.generation) return { ok: false, count: 0 };
      const pause = utts[i][2] * opts.pauses;
      pieces.push({ samples: samples || new Float32Array(0), pause, gain: utts[i][5] || 0, start: seconds });
      seconds += (samples ? samples.length : 0) / piper.sampleRate + pause / 1000;
    }
    const url = URL.createObjectURL(toWav(pieces, piper.sampleRate));
    const a = this.audio;
    let external = false;
    const ok = await new Promise((resolve) => {
      let shown = -1;
      const show = () => {
        let k = 0;
        while (k + 1 < pieces.length && a.currentTime >= pieces[k + 1].start) k++;
        if (k !== shown) { shown = k; onUtterance(from + k); }
      };
      let started = false;
      this.finish = (result) => {
        this.finish = null;
        a.ontimeupdate = a.onended = a.onerror = a.onpause = null;
        resolve(result);
      };
      a.ontimeupdate = show;
      a.onended = () => this.finish && this.finish(gen === this.generation);
      a.onerror = () => this.finish && this.finish(false);
      a.src = url;
      // paused by the phone, not by the app (a call, another app's sound, headphones unplugged)
      a.onpause = () => {
        if (started && !this.cancelling && !a.ended && this.finish) { external = true; this.finish(false); }
      };
      show();
      a.play().then(() => { started = true; }, (err) => {
        // AbortError: the app itself paused or moved on before playback started, which is normal
        if (err.name === "NotAllowedError") { external = true; setStatus("Press play to continue."); }
        if (this.finish) this.finish(false);
      });
    });
    URL.revokeObjectURL(url);
    return { ok, count: pieces.length, external };
  }
}

// ------------------------------------------------------------------ app state
const state = {
  book: null,        // {id, title, author, language, chapters}
  chapter: null,     // {index, blocks, utterances}
  pos: 0,            // utterance index
  playing: false,
  speaker: new Speaker(),   // device voices
  player: new PiperPlayer(),  // Piper voices
  wakeLock: null,
  settings: store.get("settings", { speed: 1, pauses: 1, notes: true, wake: true, voice: "" }),
};

function setStatus(msg) { $("status").textContent = msg; $("notice").textContent = msg; }

// ------------------------------------------------------------------ library
async function showLibrary() {
  stop();
  $("reader").hidden = true;
  $("player").hidden = true;
  $("library").hidden = false;
  $("back").hidden = true;
  $("heading").textContent = "Reader";
  const list = await books.all();
  const ul = $("books");
  ul.innerHTML = "";
  for (const b of list.sort((a, c) => (c.opened || 0) - (a.opened || 0))) {
    const li = document.createElement("li");
    const open = document.createElement("button");
    open.className = "book";
    const pct = b.position ? ` · ${b.position.chapter + 1}/${b.chapters || "?"}` : "";
    open.innerHTML = `<strong></strong><span></span>`;
    open.querySelector("strong").textContent = b.title;
    open.querySelector("span").textContent = (b.author || "") + pct;
    open.onclick = () => openBook(b.id);
    const del = document.createElement("button");
    del.className = "icon del";
    del.setAttribute("aria-label", "Remove " + b.title);
    del.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
    del.onclick = async () => { if (confirm(`Remove “${b.title}” from this device?`)) { await books.del(b.id); showLibrary(); } };
    li.append(open, del);
    ul.append(li);
  }
  if (!list.length && py) setStatus("Add an EPUB to start.");
}

async function addFile(file) {
  const data = new Uint8Array(await file.arrayBuffer());
  const info = parseBook(data);
  const id = `${info.title}|${info.author}|${data.length}`;
  const existing = await books.get(id);
  await books.put({ ...(existing || {}), id, title: info.title, author: info.author, data,
                    chapters: info.chapters.length, added: Date.now() });
  openBook(id);
}

function parseBook(data) {
  py.pyodide.FS.writeFile("/tmp/book.epub", data);
  const settings = { notes: state.settings.notes ? "inline" : "skip" };
  return JSON.parse(py.bridge.open_book("/tmp/book.epub", JSON.stringify(settings), "{}"));
}

// ------------------------------------------------------------------ reader
async function openBook(id) {
  const rec = await books.get(id);
  setStatus("Opening…");
  const info = parseBook(rec.data);
  state.book = { ...info, id };
  rec.opened = Date.now();
  await books.put(rec);
  $("library").hidden = true;
  $("reader").hidden = false;
  $("player").hidden = false;
  $("back").hidden = false;
  $("heading").textContent = info.title;
  $("text").lang = info.language;
  const sel = $("chapter");
  sel.innerHTML = "";
  info.chapters.forEach((c, i) => sel.add(new Option(`${i + 1}. ${c.title}`, i)));
  const p = rec.position || { chapter: 0, utt: 0 };
  loadChapter(Math.min(p.chapter, info.chapters.length - 1), p.utt);
  fillVoices();
  setStatus("");
}

function loadChapter(index, utt = 0) {
  const data = JSON.parse(py.bridge.chapter(index));
  state.chapter = { index, ...data };
  state.pos = Math.min(utt, Math.max(0, data.utterances.length - 1));
  $("chapter").value = index;
  const art = $("text");
  art.innerHTML = "";
  data.blocks.forEach((b, i) => {
    let el;
    if (b.kind === "heading") el = document.createElement(`h${Math.min(6, (b.level || 1) + 1)}`);
    else if (b.kind === "scene_break") { el = document.createElement("hr"); }
    else el = document.createElement(b.kind === "quote" || b.kind === "verse" ? "blockquote" : "p");
    if (b.kind !== "scene_break") el.textContent = b.text;
    if (b.kind === "verse" || b.kind === "heading") el.style.whiteSpace = "pre-line";
    el.dataset.block = i;
    el.onclick = () => jumpToBlock(i);
    art.append(el);
    for (const n of b.notes || []) {
      const note = document.createElement("aside");
      note.textContent = n;
      art.append(note);
    }
  });
  highlight();
  savePosition();
}

function jumpToBlock(i) {
  const k = state.chapter.utterances.findIndex((u) => u[4] >= i);
  if (k < 0) return;
  const wasPlaying = state.playing;
  stop();
  state.pos = k;
  highlight();
  savePosition();
  if (wasPlaying) play();
}

function highlight() {
  const u = state.chapter.utterances[state.pos];
  document.querySelectorAll("#text .current").forEach((e) => e.classList.remove("current"));
  if (!u) return;
  const el = document.querySelector(`#text [data-block="${u[4]}"]`);
  if (el) {
    el.classList.add("current");
    el.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  const total = state.chapter.utterances.length;
  $("where").textContent = `${state.chapter.index + 1}/${state.book.chapters.length} · ${Math.round((state.pos / Math.max(1, total)) * 100)}%`;
  if ("mediaSession" in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: state.chapter.title, artist: state.book.author, album: state.book.title,
      artwork: [{ src: "icon-192.png", sizes: "192x192", type: "image/png" },
                { src: "icon-512.png", sizes: "512x512", type: "image/png" }],
    });
  }
}

async function savePosition() {
  if (!state.book) return;
  const rec = await books.get(state.book.id);
  if (!rec) return;
  rec.position = { chapter: state.chapter.index, utt: state.pos };
  await books.put(rec);
}

// ------------------------------------------------------------------ playback
function currentVoice() {
  const vs = voicesFor((state.book && state.book.language) || "es");
  return vs.find((v) => v.voiceURI === state.settings.voice) || shortList(vs.sort((a, b) => rankVoice(b) - rankVoice(a)))[0] || null;
}

async function play() {
  if (state.playing) return;
  const choice = selectedVoice();
  if (choice.piper) {
    state.player.unlock();
    if (!(await piperInstalled(choice.piper))) { openSettings(); return; }
    return playPiper(choice.piper);
  }
  state.playing = true;
  $("play").classList.add("playing");
  $("play").setAttribute("aria-label", "Pause");
  if (state.settings.wake && "wakeLock" in navigator) {
    try { state.wakeLock = await navigator.wakeLock.request("screen"); } catch { /* not allowed */ }
  }
  const opts = { speed: state.settings.speed, pauses: state.settings.pauses, voice: currentVoice(),
                 lang: state.book.language };
  while (state.playing) {
    const utts = state.chapter.utterances;
    if (state.pos >= utts.length) {
      if (state.chapter.index + 1 >= state.book.chapters.length) { stop(); break; }
      loadChapter(state.chapter.index + 1, 0);
      continue;
    }
    highlight();
    const ok = await state.speaker.say(utts[state.pos], opts);
    if (!ok) break;
    state.pos++;
    if (state.pos % 5 === 0) savePosition();
  }
}

// Piper: audio is generated ahead and played as ordinary audio, so the screen can turn off
async function playPiper(voice) {
  state.playing = true;
  $("play").classList.add("playing");
  $("play").setAttribute("aria-label", "Pause");
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = "playing";
  if (piper.voiceId !== voice.id) setStatus("Loading the voice…");
  try {
    await piperEngine(voice);
  } catch (err) {
    stop();
    setStatus("Could not load the voice: " + err.message);
    return;
  }
  setStatus("");
  const opts = { speed: state.settings.speed, pauses: state.settings.pauses };
  while (state.playing) {
    const utts = state.chapter.utterances;
    if (state.pos >= utts.length) {
      if (state.chapter.index + 1 >= state.book.chapters.length) { stop(); break; }
      loadChapter(state.chapter.index + 1, 0);
      continue;
    }
    const from = state.pos;
    const r = await state.player.playChunk(utts, from, opts, (i) => { state.pos = i; highlight(); });
    if (r.external) { stop(); break; }  // keep the buttons in step with the audio
    if (!r.ok || !state.playing || utts !== state.chapter.utterances) break;
    state.pos = from + r.count;
    savePosition();
  }
}

function stop() {
  state.playing = false;
  state.speaker.cancel();
  state.player.cancel();
  if ("mediaSession" in navigator) navigator.mediaSession.playbackState = "paused";
  $("play").classList.remove("playing");
  $("play").setAttribute("aria-label", "Play");
  if (state.wakeLock) { state.wakeLock.release().catch(() => {}); state.wakeLock = null; }
  savePosition();
}

function step(delta) {
  const wasPlaying = state.playing;
  stop();
  const n = state.chapter.utterances.length;
  state.pos = Math.max(0, Math.min(n - 1, state.pos + delta));
  highlight();
  if (wasPlaying) play();
}

function stepChapter(delta) {
  const i = state.chapter.index + delta;
  if (i < 0 || i >= state.book.chapters.length) return;
  const wasPlaying = state.playing;
  stop();
  loadChapter(i, 0);
  if (wasPlaying) play();
}

// ------------------------------------------------------------------ settings
// A short list: the best voice for each regional variant of the book's language (Spain, Mexico,
// United States…), with the reader's own region first. "Show all voices" lists everything the device has.
function regionName(tag) {
  const region = tag.split(/[-_]/)[1];
  if (!region) return "";
  try { return new Intl.DisplayNames([navigator.language || "en"], { type: "region" }).of(region.toUpperCase()); }
  catch { return region.toUpperCase(); }
}

function shortList(vs) {
  const prefs = (navigator.languages || [navigator.language || ""]).map((l) => l.toLowerCase().replace("_", "-"));
  const best = new Map();  // locale → best voice (vs is already sorted best first)
  for (const v of vs) {
    const loc = v.lang.toLowerCase().replace("_", "-");
    if (!best.has(loc)) best.set(loc, v);
  }
  const rank = (loc) => { const i = prefs.indexOf(loc); return i < 0 ? prefs.length : i; };
  return [...best.entries()].sort((a, b) => rank(a[0]) - rank(b[0])).map(([, v]) => v).slice(0, 6);
}

function voiceLabel(v) {
  const region = regionName(v.lang);
  return `${v.name}${region && !v.name.includes(region) ? " — " + region : ""}${v.localService ? "" : " · online"}`;
}

const bookLanguage = () => (state.book && state.book.language) || "es";
const piperVoices = () => ((piper.info && piper.info.voices) || []).filter((v) => v.language === bookLanguage());

// The voice to read with: a Piper voice ("piper:<id>", the default when there is one for the
// book's language) or one of the device's voices (its voiceURI).
function selectedVoice() {
  const want = state.settings.voice || "";
  const pv = piperVoices();
  if (want.startsWith("piper:")) {
    const v = pv.find((x) => "piper:" + x.id === want);
    if (v) return { piper: v };
  } else if (want && voicesFor(bookLanguage()).some((v) => v.voiceURI === want)) {
    return { system: currentVoice() };
  }
  return pv.length ? { piper: pv[0] } : { system: currentVoice() };
}

async function fillVoices() {
  const sel = $("voice");
  sel.innerHTML = "";
  const choice = selectedVoice();
  const pv = piperVoices();
  if (pv.length) {
    const g = document.createElement("optgroup");
    g.label = "Natural voices (download once)";
    for (const v of pv) {
      const ready = await piperInstalled(v);
      g.append(new Option(`${v.name} — ${v.description}${ready ? "" : ` · ${mb(piperBytes(v))}`}`, "piper:" + v.id));
    }
    sel.append(g);
  }
  const all = voicesFor(bookLanguage()).sort((a, b) => rankVoice(b) - rankVoice(a));
  const cur = currentVoice();
  let vs = state.settings.allVoices ? all : shortList(all);
  if (cur && !vs.includes(cur)) vs = [cur, ...vs];
  if (vs.length) {
    const g = document.createElement("optgroup");
    g.label = "This device's voices";
    for (const v of vs) g.append(new Option(voiceLabel(v), v.voiceURI));
    sel.append(g);
  }
  sel.value = choice.piper ? "piper:" + choice.piper.id : cur ? cur.voiceURI : "";
  $("all-voices").checked = !!state.settings.allVoices;
  await voiceHint();
}

async function voiceHint() {
  const choice = selectedVoice();
  const hint = $("voice-hint");
  $("dl-row").hidden = true;
  $("preview").disabled = false;
  if (choice.piper) {
    const v = choice.piper;
    if (await piperInstalled(v)) {
      hint.textContent = `${v.name} is downloaded: it works offline and keeps reading with the screen locked.`;
    } else {
      hint.textContent = `${v.name} needs a one-time download of ${mb(piperBytes(v))} (Wi-Fi recommended). `
        + "After that it works offline and keeps reading with the screen locked.";
      $("dl-row").hidden = false;
      $("download").disabled = false;
      $("preview").disabled = true;
    }
    return;
  }
  hint.textContent = voicesFor(bookLanguage()).length
    ? "The device's voices stop when the screen locks, so the screen stays on while reading. Voices marked “online” need internet."
    : "This browser has no voices for this language. Install them in your phone's text-to-speech settings (Android: Settings → Accessibility → Text-to-speech; iPhone: Settings → Accessibility → Spoken Content → Voices).";
}

async function download() {
  const choice = selectedVoice();
  if (!choice.piper) return;
  const bar = $("dl-progress");
  $("download").disabled = true;
  bar.hidden = false;
  try {
    await downloadPiper(choice.piper, (f) => { bar.value = f; $("voice-hint").textContent = `Downloading ${choice.piper.name}… ${Math.round(f * 100)}%`; });
    bar.hidden = true;
    await fillVoices();
  } catch (err) {
    bar.hidden = true;
    $("download").disabled = false;
    $("voice-hint").textContent = "The download failed (" + err.message + "). Check the connection and try again, or pick one of the device's voices.";
  }
}

const SAMPLE = {
  es: "—¿Adónde vas tan temprano? —preguntó su madre, mientras encendía el fuego.",
  en: "\"Where are you going so early?\" asked his mother, as she lit the fire.",
};

async function preview() {
  const choice = selectedVoice();
  if (choice.piper) {
    if (!(await piperInstalled(choice.piper))) return;
    stop();
    const planned = JSON.parse(py.bridge.plan_text(SAMPLE[bookLanguage()] || SAMPLE.es, bookLanguage()));
    state.player.unlock();
    $("voice-hint").textContent = "Loading the voice…";
    try { await piperEngine(choice.piper); } catch (err) { $("voice-hint").textContent = err.message; return; }
    voiceHint();
    state.player.playChunk(planned, 0, { speed: state.settings.speed, pauses: state.settings.pauses }, () => {});
    return;
  }
  const v = choice.system;
  if (!synth || !v) return;
  synth.cancel();
  const ut = new SpeechSynthesisUtterance(SAMPLE[v.lang.slice(0, 2).toLowerCase()] || SAMPLE.es);
  ut.voice = v; ut.lang = v.lang; ut.rate = state.settings.speed;
  synth.speak(ut);
}

function openSettings() { fillVoices(); $("settings").showModal(); }

function bindSettings() {
  const s = state.settings;
  $("speed").value = s.speed; $("speed-out").value = `${Number(s.speed).toFixed(2)}×`;
  $("pauses").value = s.pauses; $("pauses-out").value = `${Number(s.pauses).toFixed(1)}×`;
  $("notes").checked = s.notes; $("wake").checked = s.wake;
  const save = () => store.set("settings", s);
  $("speed").oninput = (e) => { s.speed = +e.target.value; $("speed-out").value = `${s.speed.toFixed(2)}×`; save(); };
  $("pauses").oninput = (e) => { s.pauses = +e.target.value; $("pauses-out").value = `${s.pauses.toFixed(1)}×`; save(); };
  $("wake").onchange = (e) => { s.wake = e.target.checked; save(); };
  $("voice").onchange = async (e) => { s.voice = e.target.value; save(); await voiceHint(); preview(); };
  $("download").onclick = (e) => { e.preventDefault(); download(); };
  $("all-voices").onchange = (e) => { s.allVoices = e.target.checked; save(); fillVoices(); };
  $("preview").onclick = (e) => { e.preventDefault(); preview(); };
  $("notes").onchange = async (e) => {
    s.notes = e.target.checked; save();
    if (state.book) { const ch = state.chapter.index; const pos = state.pos; stop(); await openBook(state.book.id); loadChapter(ch, pos); }
  };
  $("settings-btn").onclick = openSettings;
  // changes to speed and voice take effect at the next sentence
  $("settings").addEventListener("close", () => { if (state.playing) { stop(); play(); } });
}

// ------------------------------------------------------------------ start
async function main() {
  if ("serviceWorker" in navigator && !TEST) navigator.serviceWorker.register("sw.js").catch(() => {});
  bindSettings();
  $("file").onchange = (e) => e.target.files[0] && addFile(e.target.files[0]).catch((err) => setStatus("Could not open this book: " + err.message));
  $("back").onclick = showLibrary;
  $("play").onclick = () => (state.playing ? stop() : play());
  $("prev").onclick = () => step(-1);
  $("next").onclick = () => step(1);
  $("prev-ch").onclick = () => stepChapter(-1);
  $("next-ch").onclick = () => stepChapter(1);
  $("chapter").onchange = (e) => { const w = state.playing; stop(); loadChapter(+e.target.value, 0); if (w) play(); };
  if ("mediaSession" in navigator) {
    navigator.mediaSession.setActionHandler("play", play);
    navigator.mediaSession.setActionHandler("pause", stop);
    navigator.mediaSession.setActionHandler("nexttrack", () => stepChapter(1));
    navigator.mediaSession.setActionHandler("previoustrack", () => stepChapter(-1));
  }
  if (synth) synth.onvoiceschanged = () => { if ($("settings").open) fillVoices(); };
  await piperInfo();
  await showLibrary();
  setStatus("Preparing the reader (first time only takes a few seconds)…");
  try {
    py = await startPython();
  } catch (err) {
    setStatus("Could not start: " + err.message);
    return;
  }
  setStatus("");
  await showLibrary();
  window.__reader = { state, play, stop, step, addFile, openBook, piper, selectedVoice, piperInstalled };  // used by the automated tests
}

main();
