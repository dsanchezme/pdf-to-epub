// Reading Tools Reader: an offline, installable web app that reads EPUB books aloud.
//
// The book is parsed and planned by readaloud's Python code running in Pyodide
// (the same rules as the command line tool). Speech uses the device's own
// voices through the Web Speech API, which work offline once installed in
// the phone's settings. Books and reading positions are stored on the device.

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
    const [text, role, pause, rate] = u;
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

// ------------------------------------------------------------------ app state
const state = {
  book: null,        // {id, title, author, language, chapters}
  chapter: null,     // {index, blocks, utterances}
  pos: 0,            // utterance index
  playing: false,
  speaker: new Speaker(),
  wakeLock: null,
  settings: store.get("settings", { speed: 1, pauses: 1, notes: true, wake: true, voice: "" }),
};

function setStatus(msg) { $("status").textContent = msg; }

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

function stop() {
  state.playing = false;
  state.speaker.cancel();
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

function fillVoices() {
  const sel = $("voice");
  sel.innerHTML = "";
  const lang = (state.book && state.book.language) || "es";
  const all = voicesFor(lang).sort((a, b) => rankVoice(b) - rankVoice(a));
  const cur = currentVoice();
  let vs = state.settings.allVoices ? all : shortList(all);
  if (cur && !vs.includes(cur)) vs = [cur, ...vs];
  for (const v of vs) sel.add(new Option(voiceLabel(v), v.voiceURI));
  if (cur) sel.value = cur.voiceURI;
  $("all-voices").checked = !!state.settings.allVoices;
  $("voice-hint").textContent = all.length
    ? "Voices marked “online” need internet. For more offline voices, install them in your phone's text-to-speech settings."
    : "This browser has no voices for this language. Install them in your phone's text-to-speech settings (Android: Settings → Accessibility → Text-to-speech; iPhone: Settings → Accessibility → Spoken Content → Voices).";
}

async function preview() {
  const v = currentVoice();
  if (!synth || !v) return;
  synth.cancel();
  const sample = v.lang.toLowerCase().startsWith("es")
    ? "—¿Adónde vas tan temprano? —preguntó su madre, mientras encendía el fuego."
    : "\"Where are you going so early?\" asked his mother, as she lit the fire.";
  const ut = new SpeechSynthesisUtterance(sample);
  ut.voice = v; ut.lang = v.lang; ut.rate = state.settings.speed;
  synth.speak(ut);
}

function bindSettings() {
  const s = state.settings;
  $("speed").value = s.speed; $("speed-out").value = `${Number(s.speed).toFixed(2)}×`;
  $("pauses").value = s.pauses; $("pauses-out").value = `${Number(s.pauses).toFixed(1)}×`;
  $("notes").checked = s.notes; $("wake").checked = s.wake;
  const save = () => store.set("settings", s);
  $("speed").oninput = (e) => { s.speed = +e.target.value; $("speed-out").value = `${s.speed.toFixed(2)}×`; save(); };
  $("pauses").oninput = (e) => { s.pauses = +e.target.value; $("pauses-out").value = `${s.pauses.toFixed(1)}×`; save(); };
  $("wake").onchange = (e) => { s.wake = e.target.checked; save(); };
  $("voice").onchange = (e) => { s.voice = e.target.value; save(); preview(); };
  $("all-voices").onchange = (e) => { s.allVoices = e.target.checked; save(); fillVoices(); };
  $("preview").onclick = (e) => { e.preventDefault(); preview(); };
  $("notes").onchange = async (e) => {
    s.notes = e.target.checked; save();
    if (state.book) { const ch = state.chapter.index; const pos = state.pos; stop(); await openBook(state.book.id); loadChapter(ch, pos); }
  };
  $("settings-btn").onclick = () => { fillVoices(); $("settings").showModal(); };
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
  if (synth) synth.onvoiceschanged = fillVoices;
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
  window.__reader = { state, play, stop, step, addFile, openBook };  // used by the automated tests
}

main();
