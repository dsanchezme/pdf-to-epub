"""Offline review page for proofreading findings.

`build_review_html(rep)` returns one self-contained HTML file (no network, no
external scripts) where the user accepts, rejects or edits each proposed
correction and then downloads the settings file for the next conversion.
Decisions are kept in the browser's local storage so a long review can be
done in several sittings.
"""

from __future__ import annotations

import hashlib
import html
import json


def build_review_html(rep: dict) -> str:
    pr = rep["proofreading"]
    config = rep["suggested_config"]
    # corrections already in the settings (approved or rejected on earlier runs)
    previous = {c["find"]: c for c in config.get("corrections", []) if c.get("find")}
    items = []
    for f in pr["findings"]:
        prev = previous.get(f["find"], {})
        status = "accepted" if prev.get("apply") else "rejected" if prev.get("rejected") else ""
        items.append({
            "id": f["id"], "rule": f["rule"], "category": f["category"], "message": f["message"],
            "chapter": f["chapter"], "context": f["context"], "find": f["find"],
            "replace": prev.get("replace", f["replace"]), "proposal": f["replace"],
            "suggestions": f.get("suggestions", [])[:5], "source": f.get("source", ""), "status": status,
        })
    title = config.get("metadata", {}).get("title") or "Book"
    key = hashlib.sha1(json.dumps([title, [i["find"] for i in items]], ensure_ascii=False).encode()).hexdigest()[:16]
    data = {"title": title, "key": key, "items": items, "config": config}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("__TITLE__", html.escape(title)).replace("__DATA__", payload)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Proofreading review</title>
<style>
:root {
  --bg: #f7f6f3; --card: #ffffff; --text: #1f1f1c; --muted: #6b6a64; --line: #e3e1da;
  --accent: #2f6fdb; --ok: #1d7f4e; --ok-bg: #e5f4ec; --no: #b3261e; --no-bg: #fbe9e7;
  --mark: #fff0b3; --del: #fbe0dd; --ins: #d9f2e2; --chip: #f0efe9;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #161614; --card: #21211e; --text: #ecebe6; --muted: #a3a29b; --line: #34332f;
    --accent: #7aa7ff; --ok: #6fd3a0; --ok-bg: #1c3328; --no: #ff8a80; --no-bg: #3a2120;
    --mark: #5a4a12; --del: #5a2723; --ins: #1f4a32; --chip: #2c2b27;
  }
}
:root[data-theme="dark"] {
  --bg: #161614; --card: #21211e; --text: #ecebe6; --muted: #a3a29b; --line: #34332f;
  --accent: #7aa7ff; --ok: #6fd3a0; --ok-bg: #1c3328; --no: #ff8a80; --no-bg: #3a2120;
  --mark: #5a4a12; --del: #5a2723; --ins: #1f4a32; --chip: #2c2b27;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
header { position: sticky; top: 0; z-index: 2; background: var(--bg); border-bottom: 1px solid var(--line);
  padding: 12px 16px; }
.wrap { max-width: 860px; margin: 0 auto; }
h1 { font-size: 1.15rem; margin: 0 0 2px; }
.sub { color: var(--muted); font-size: .9rem; }
.bar { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; align-items: center; }
.progress { height: 6px; background: var(--line); border-radius: 3px; overflow: hidden; margin-top: 10px; }
.progress > div { height: 100%; background: var(--accent); width: 0; transition: width .2s; }
select, input[type=search], input[type=text] { font: inherit; color: var(--text); background: var(--card);
  border: 1px solid var(--line); border-radius: 8px; padding: 6px 10px; min-width: 0; }
input[type=search] { flex: 1 1 160px; }
button { font: inherit; border: 1px solid var(--line); background: var(--card); color: var(--text);
  border-radius: 8px; padding: 6px 12px; cursor: pointer; }
button:hover { border-color: var(--accent); }
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
main { padding: 12px 16px 80px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 14px;
  margin-bottom: 12px; }
.card.accepted { border-left: 5px solid var(--ok); }
.card.rejected { border-left: 5px solid var(--no); opacity: .75; }
.card.focus { outline: 2px solid var(--accent); outline-offset: 2px; }
.meta { display: flex; flex-wrap: wrap; gap: 6px 10px; font-size: .82rem; color: var(--muted); }
.tag { background: var(--chip); border-radius: 999px; padding: 1px 8px; }
.ctx { margin: 10px 0; font-family: Georgia, "Times New Roman", serif; font-size: 1.02rem; overflow-wrap: anywhere; }
.ctx mark { background: var(--mark); color: inherit; border-radius: 3px; padding: 0 2px; }
.msg { font-size: .9rem; color: var(--muted); margin-bottom: 10px; }
.diff { font-family: Georgia, "Times New Roman", serif; overflow-wrap: anywhere; margin-bottom: 8px; }
.diff del { background: var(--del); text-decoration: line-through; }
.diff ins { background: var(--ins); text-decoration: none; }
.edit { display: flex; gap: 8px; align-items: center; }
.edit input { flex: 1; font-family: Georgia, "Times New Roman", serif; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.chips button { padding: 2px 10px; font-size: .85rem; background: var(--chip); }
.actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.actions .ok.on { background: var(--ok-bg); border-color: var(--ok); color: var(--ok); }
.actions .no.on { background: var(--no-bg); border-color: var(--no); color: var(--no); }
.empty { text-align: center; color: var(--muted); padding: 40px 0; }
.help { font-size: .85rem; color: var(--muted); }
dialog { background: var(--card); color: var(--text); border: 1px solid var(--line); border-radius: 12px;
  max-width: min(680px, calc(100vw - 32px)); width: 100%; }
dialog textarea { width: 100%; height: 50vh; font: 12px/1.4 ui-monospace, monospace; color: var(--text);
  background: var(--bg); border: 1px solid var(--line); border-radius: 8px; }
kbd { font: .8rem ui-monospace, monospace; border: 1px solid var(--line); border-radius: 4px; padding: 0 4px; }
</style>
</head>
<body>
<header>
  <div class="wrap">
    <h1>Proofreading review: __TITLE__</h1>
    <div class="sub" id="summary"></div>
    <div class="progress"><div id="prog"></div></div>
    <div class="bar">
      <select id="fStatus" aria-label="Status">
        <option value="pending">Pending</option>
        <option value="accepted">Accepted</option>
        <option value="rejected">Rejected</option>
        <option value="all">All</option>
      </select>
      <select id="fRule" aria-label="Type"><option value="">All types</option></select>
      <input type="search" id="fText" placeholder="Search text or chapter" aria-label="Search">
    </div>
    <div class="bar">
      <button id="bulkOk" title="Accept every finding currently listed">Accept all listed</button>
      <button id="bulkNo" title="Reject every finding currently listed">Reject all listed</button>
      <button class="primary" id="export">Download settings</button>
      <button id="copy">Show settings JSON</button>
    </div>
  </div>
</header>
<main><div class="wrap">
  <p class="help">Accept, reject or edit each proposal, then press <b>Download settings</b> and convert again with
  <code>pdf2epub book.pdf --config suggested-config.json</code>. Only accepted corrections change the book.
  Rejected ones won't be proposed again. Your decisions are saved in this browser, so you can stop and continue later.
  Keys: <kbd>j</kbd>/<kbd>k</kbd> move, <kbd>a</kbd> accept, <kbd>r</kbd> reject, <kbd>u</kbd> undo.</p>
  <div id="list"></div>
</div></main>
<dialog id="dlg">
  <p>Copy this into <code>suggested-config.json</code>:</p>
  <textarea id="json" readonly></textarea>
  <div class="bar"><button id="copyBtn">Copy</button><button id="close">Close</button></div>
</dialog>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const STORE = "pdf2epub-review-" + DATA.key;
const items = DATA.items;
let saved = {};
try { saved = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) { saved = {}; }
for (const it of items) {
  const s = saved[it.id];
  if (s) { it.status = s.status; it.replace = s.replace; }
}
let focusIdx = 0;
let shown = [];

function persist() {
  const out = {};
  for (const it of items) if (it.status || it.replace !== it.proposal) out[it.id] = { status: it.status, replace: it.replace };
  try { localStorage.setItem(STORE, JSON.stringify(out)); } catch (e) { /* storage unavailable: decisions live until the tab closes */ }
}

const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function ctxHtml(ctx) {
  const a = ctx.indexOf("⟦"), b = ctx.indexOf("⟧");
  if (a < 0 || b < a) return esc(ctx);
  return esc(ctx.slice(0, a)) + "<mark>" + esc(ctx.slice(a + 1, b)) + "</mark>" + esc(ctx.slice(b + 1));
}

function diffHtml(a, b) {
  let p = 0;
  while (p < a.length && p < b.length && a[p] === b[p]) p++;
  let s = 0;
  while (s < a.length - p && s < b.length - p && a[a.length - 1 - s] === b[b.length - 1 - s]) s++;
  const head = a.slice(0, p), tail = a.slice(a.length - s);
  const del = a.slice(p, a.length - s), ins = b.slice(p, b.length - s);
  return esc(head) + (del ? "<del>" + esc(del) + "</del>" : "") + (ins ? "<ins>" + esc(ins) + "</ins>" : "") + esc(tail);
}

// suggestions are replacements for the flagged words only; turn one into a full `replace` string
function withSuggestion(it, sug) {
  const ctx = it.context, a = ctx.indexOf("⟦"), b = ctx.indexOf("⟧");
  if (a < 0) return it.replace;
  const flagged = ctx.slice(a + 1, b);
  const at = it.find.indexOf(flagged);
  if (at < 0) return it.replace;
  return it.find.slice(0, at) + sug + it.find.slice(at + flagged.length);
}

function fillRules() {
  const counts = {};
  for (const it of items) counts[it.rule] = (counts[it.rule] || 0) + 1;
  const sel = document.getElementById("fRule");
  Object.entries(counts).sort((x, y) => y[1] - x[1]).forEach(([r, n]) => {
    const o = document.createElement("option"); o.value = r; o.textContent = r + " (" + n + ")"; sel.appendChild(o);
  });
}

function filtered() {
  const st = document.getElementById("fStatus").value;
  const rule = document.getElementById("fRule").value;
  const q = document.getElementById("fText").value.trim().toLowerCase();
  return items.filter(it =>
    (st === "all" || (st === "pending" ? !it.status : it.status === st)) &&
    (!rule || it.rule === rule) &&
    (!q || (it.context.replace(/[⟦⟧]/g, "") + " " + it.chapter + " " + it.find + " " + it.replace)
      .toLowerCase().includes(q)));
}

function summary() {
  const acc = items.filter(i => i.status === "accepted").length;
  const rej = items.filter(i => i.status === "rejected").length;
  const done = acc + rej;
  document.getElementById("summary").textContent =
    items.length + " findings · " + acc + " accepted · " + rej + " rejected · " + (items.length - done) + " pending";
  document.getElementById("prog").style.width = (items.length ? 100 * done / items.length : 100) + "%";
}

function card(it, idx) {
  const el = document.createElement("div");
  el.className = "card " + (it.status || "") + (idx === focusIdx ? " focus" : "");
  el.dataset.id = it.id;
  const changed = it.replace !== it.find;
  el.innerHTML =
    '<div class="meta"><span class="tag">' + esc(it.id) + '</span><span class="tag">' + esc(it.rule) +
    '</span><span>' + esc(it.chapter) + '</span></div>' +
    '<div class="ctx">' + ctxHtml(it.context) + '</div>' +
    '<div class="msg">' + esc(it.message) + '</div>' +
    '<div class="diff">' + (changed ? diffHtml(it.find, it.replace) : '<i>No proposal: type the fix below.</i>') + '</div>' +
    '<div class="edit"><input type="text" aria-label="Replacement" value="' + esc(it.replace) + '"></div>' +
    (it.suggestions.length ? '<div class="chips">' + it.suggestions.map(s =>
      '<button data-s="' + esc(s) + '">' + esc(s) + '</button>').join("") + '</div>' : "") +
    '<div class="actions"><button class="ok' + (it.status === "accepted" ? " on" : "") + '">Accept</button>' +
    '<button class="no' + (it.status === "rejected" ? " on" : "") + '">Reject</button>' +
    (it.replace !== it.proposal ? '<button class="reset">Restore proposal</button>' : "") + '</div>';
  const input = el.querySelector("input");
  input.addEventListener("change", () => { it.replace = input.value; persist(); render(); });
  el.querySelectorAll(".chips button").forEach(b => b.addEventListener("click", () => {
    it.replace = withSuggestion(it, b.dataset.s); persist(); render();
  }));
  el.querySelector(".ok").addEventListener("click", () => decide(it, "accepted"));
  el.querySelector(".no").addEventListener("click", () => decide(it, "rejected"));
  const reset = el.querySelector(".reset");
  if (reset) reset.addEventListener("click", () => { it.replace = it.proposal; persist(); render(); });
  return el;
}

function decide(it, status) {
  if (status === "accepted" && it.replace === it.find) {
    alertInline(it, "Edit the replacement first: it is identical to the original text.");
    return;
  }
  it.status = it.status === status ? "" : status;
  persist(); render();
}

function alertInline(it, msg) {
  const el = document.querySelector('.card[data-id="' + it.id + '"] .msg');
  if (el) { el.textContent = msg; el.style.color = "var(--no)"; }
}

function render() {
  shown = filtered();
  if (focusIdx >= shown.length) focusIdx = Math.max(0, shown.length - 1);
  const list = document.getElementById("list");
  list.innerHTML = "";
  const MAX = 200;
  shown.slice(0, MAX).forEach((it, i) => list.appendChild(card(it, i)));
  if (!shown.length) list.innerHTML = '<div class="empty">Nothing to show with these filters.</div>';
  else if (shown.length > MAX) {
    const more = document.createElement("div"); more.className = "empty";
    more.textContent = "Showing " + MAX + " of " + shown.length + ". Decide these or narrow the filters to see the rest.";
    list.appendChild(more);
  }
  summary();
}

function settings() {
  const cfg = JSON.parse(JSON.stringify(DATA.config));
  const byFind = new Map();
  for (const c of cfg.corrections || []) byFind.set(c.find, c);
  for (const it of items) {
    if (!it.status) {
      if (!byFind.has(it.find) && it.replace !== it.find)
        byFind.set(it.find, { id: it.id, find: it.find, replace: it.replace, apply: false, why: it.rule });
      continue;
    }
    const c = { id: it.id, find: it.find, replace: it.replace, apply: it.status === "accepted",
      why: it.rule + ": " + it.message.slice(0, 160) };
    if (it.status === "rejected") c.rejected = true;
    byFind.set(it.find, c);
  }
  cfg.corrections = Array.from(byFind.values());
  return JSON.stringify(cfg, null, 2);
}

document.getElementById("export").addEventListener("click", () => {
  const blob = new Blob([settings()], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "suggested-config.json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
const dlg = document.getElementById("dlg");
document.getElementById("copy").addEventListener("click", () => {
  document.getElementById("json").value = settings();
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
});
document.getElementById("close").addEventListener("click", () => dlg.close ? dlg.close() : dlg.removeAttribute("open"));
document.getElementById("copyBtn").addEventListener("click", () => {
  const t = document.getElementById("json");
  t.select();
  if (navigator.clipboard) navigator.clipboard.writeText(t.value).catch(() => document.execCommand("copy"));
  else document.execCommand("copy");
});
function bulk(status) {
  for (const it of shown) {
    if (status === "accepted" && it.replace === it.find) continue;
    it.status = status;
  }
  persist(); render();
}
document.getElementById("bulkOk").addEventListener("click", () => bulk("accepted"));
document.getElementById("bulkNo").addEventListener("click", () => bulk("rejected"));
["fStatus", "fRule"].forEach(id => document.getElementById(id).addEventListener("change", () => { focusIdx = 0; render(); }));
document.getElementById("fText").addEventListener("input", () => { focusIdx = 0; render(); });

document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
  const it = shown[focusIdx];
  if (e.key === "j") focusIdx = Math.min(shown.length - 1, focusIdx + 1);
  else if (e.key === "k") focusIdx = Math.max(0, focusIdx - 1);
  else if (e.key === "a" && it) { decide(it, "accepted"); return; }
  else if (e.key === "r" && it) { decide(it, "rejected"); return; }
  else if (e.key === "u" && it) { it.status = ""; persist(); render(); return; }
  else return;
  render();
  const el = document.querySelector(".card.focus");
  if (el) el.scrollIntoView({ block: "center" });
});

fillRules();
render();
</script>
</body>
</html>
"""
