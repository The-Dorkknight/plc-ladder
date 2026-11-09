"use strict";
/* PLC Ladder - browser app. Three sections share one local server:
     Ladder  - draw rungs, compile live (the main program)
     Monitor - connect to a PLC, watch/force devices, read its program (formerly PLC Panel)
     Probe   - find serial settings, decode captured bytes, tap GX traffic (formerly PLC Probe)
   Reverse-engineered FX opcode scheme; see the project docs. No framework, no external libraries. */

const $ = (id) => document.getElementById(id);
const store = {
  get(k) { try { const s = localStorage.getItem(k); return s ? JSON.parse(s) : null; } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};
async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" },
                                                           body: JSON.stringify(body) });
  const j = await res.json();
  if (j && j.error) throw new Error(j.error);
  return j;
}
function toast(msg, bad) {
  let t = $("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.textContent = msg; t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.className = ""), 3800);
}

/* =====================================================================================================
   LADDER
   ===================================================================================================== */
const FNC = {   // instruction -> operand labels (mirrors ladder.py)
  CMP: ["compare A", "compare B", "result bit (3 used)"], ZCP: ["low", "high", "source", "result bit (3 used)"],
  MOV: ["source", "destination"], BMOV: ["source", "destination", "count"], FMOV: ["source", "destination", "count"],
  XCH: ["first", "second"], ADD: ["A", "B", "result"], SUB: ["A", "B", "result"], MUL: ["A", "B", "result"],
  DIV: ["A", "B", "result"], INC: ["register"], DEC: ["register"], WAND: ["A", "B", "result"],
  WOR: ["A", "B", "result"], WXOR: ["A", "B", "result"], ZRST: ["first", "last"],
};
const OUT_TYPES = [["out", "( ) OUT"], ["set", "(S) SET"], ["rst", "(R) RST"], ["timer", "Timer"],
                   ["counter", "Counter"], ["fnc", "Instruction"]];

const FLASHER = {
  name: "flasher",
  rungs: [
    { groups: [{ parallel: [{ t: "nc", dev: "T1" }] }], outputs: [{ t: "timer", dev: "T0", preset: "K5" }] },
    { groups: [{ parallel: [{ t: "no", dev: "T0" }] }], outputs: [{ t: "timer", dev: "T1", preset: "K5" }] },
    { groups: [{ parallel: [{ t: "no", dev: "T0" }] }], outputs: [{ t: "out", dev: "Y0" }] },
  ],
};
const CLOCK = { name: "clock", rungs: [{ groups: [{ parallel: [{ t: "no", dev: "M8013" }] }], outputs: [{ t: "out", dev: "Y0" }] }] };

const BLANK_RUNG = () => ({ groups: [{ parallel: [{ t: "no", dev: "X0" }] }], outputs: [{ t: "out", dev: "Y0" }] });
const EXAMPLE = {
  name: "example",
  rungs: [
    { groups: [{ parallel: [{ t: "no", dev: "X0" }, { t: "no", dev: "Y0" }] }, { parallel: [{ t: "nc", dev: "X1" }] }],
      outputs: [{ t: "out", dev: "Y0" }] },
    { groups: [{ parallel: [{ t: "no", dev: "X2" }] }],
      outputs: [{ t: "timer", dev: "T0", preset: "K50" }] },
    { groups: [{ parallel: [{ t: "no", dev: "T0" }] }],
      outputs: [{ t: "out", dev: "Y1" }, { t: "fnc", op: "MOV", args: ["K10", "D0"] }] },
    { groups: [{ parallel: [{ t: "no", dev: "X3" }] }], outputs: [{ t: "counter", dev: "C0", preset: "K5" }] },
  ],
};

let model = store.get("plc-ladder") || { name: "ladder", rungs: [BLANK_RUNG()] };
let sel = null;           // {ri, kind:'contact'|'output', gi, pi | oi}
const sheet = $("sheet");

function save() { store.set("plc-ladder", model); }

/* ---------- helpers ---------- */
function nextDev(kind) {
  const octal = kind === "X" || kind === "Y";
  let max = -1;
  const scan = (d) => { d = (d || "").toUpperCase();
    if (d[0] === kind && /^\d+$/.test(d.slice(1))) max = Math.max(max, parseInt(d.slice(1), octal ? 8 : 10)); };
  model.rungs.forEach((r) => { r.groups.forEach((g) => g.parallel.forEach((c) => scan(c.dev))); r.outputs.forEach((o) => scan(o.dev)); });
  return kind + (max + 1).toString(octal ? 8 : 10);
}
function newOutput(t) {
  if (t === "timer") return { t, dev: nextDev("T"), preset: "K10" };
  if (t === "counter") return { t, dev: nextDev("C"), preset: "K10" };
  if (t === "fnc") return { t, op: "MOV", args: ["K10", "D0"] };
  return { t, dev: t === "out" ? nextDev("Y") : "Y0" };
}
function fncText(o) { return (o.args || []).map((a) => (a || "").toUpperCase()).join("  "); }
function timeHint(preset) {
  const m = /^K?(\d+)$/i.exec((preset || "").trim());
  return m ? ` · ${(parseInt(m[1], 10) / 10).toFixed(1)} s` : "";
}

/* ---------- rendering ---------- */
function mk(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html) e.innerHTML = html; return e; }
function wire(cls) { return mk("div", "wire" + (cls ? " " + cls : "")); }

function elContact(c, ri, gi, pi) {
  const e = mk("div", "elem contact " + (c.t === "nc" ? "nc" : "no"),
    `<span class="lbl"></span><span class="stub-l"></span><span class="sym"></span><span class="stub-r"></span>`);
  e.querySelector(".lbl").textContent = (c.dev || "?").toUpperCase();
  e.dataset.dev = (c.dev || "").toUpperCase(); e.dataset.t = c.t;
  if (sel && sel.kind === "contact" && sel.ri === ri && sel.gi === gi && sel.pi === pi) e.classList.add("sel");
  e.onclick = (ev) => { ev.stopPropagation(); select({ ri, kind: "contact", gi, pi }); };
  return e;
}
function elOutput(o, ri, oi) {
  let e;
  if (o.t === "timer" || o.t === "counter" || o.t === "fnc") {
    e = mk("div", "elem fbox-wrap", `<span class="stub-l"></span><div class="box"><b></b><span></span></div>`);
    const [b, s] = e.querySelectorAll(".box b, .box span");
    if (o.t === "fnc") { b.textContent = o.op || "?"; s.textContent = fncText(o); }
    else { b.textContent = `${(o.dev || "?").toUpperCase()}`; s.textContent = `${(o.preset || "").toUpperCase()}${o.t === "timer" ? timeHint(o.preset) : ""}`; }
  } else {
    const tag = o.t === "set" ? "S" : o.t === "rst" ? "R" : "";
    e = mk("div", "elem coil", `<span class="lbl"></span><span class="stub-l"></span><span class="sym"><span class="tag">${tag}</span></span>`);
    e.querySelector(".lbl").textContent = (o.dev || "?").toUpperCase();
  }
  e.dataset.dev = (o.dev || "").toUpperCase(); e.dataset.t = "out";
  if (sel && sel.kind === "output" && sel.ri === ri && sel.oi === oi) e.classList.add("sel");
  e.onclick = (ev) => { ev.stopPropagation(); select({ ri, kind: "output", oi }); };
  return e;
}

function renderRung(rung, ri) {
  const open = !rung.outputs.length;
  const card = mk("div", "rung" + (open ? " open" : ""));
  card.appendChild(mk("div", "rung-no", "rung " + (ri + 1)));
  const body = mk("div", "rung-body");
  body.appendChild(mk("div", "rail"));

  rung.groups.forEach((g, gi) => {
    body.appendChild(wire());
    const group = mk("div", "group" + (g.parallel.length > 1 ? " multi" : ""));
    g.parallel.forEach((c, pi) => { const br = mk("div", "branch"); br.appendChild(elContact(c, ri, gi, pi)); group.appendChild(br); });
    body.appendChild(group);
  });
  body.appendChild(wire());
  const addS = mk("button", "icon-btn ghost", "+"); addS.title = "Add a contact in series";
  addS.onclick = (ev) => { ev.stopPropagation(); rung.groups.push({ parallel: [{ t: "no", dev: "X0" }] });
                           changed(); select({ ri, kind: "contact", gi: rung.groups.length - 1, pi: 0 }); };
  body.appendChild(addS);

  // the run of wire that carries power from the last contact to the coils / load
  body.appendChild(wire("grow" + (open ? " dangling" : "")));

  const outs = mk("div", "outs" + (rung.outputs.length > 1 ? " multi" : ""));
  rung.outputs.forEach((o, oi) => {
    const row = mk("div", "outrow");
    row.appendChild(elOutput(o, ri, oi));
    row.appendChild(wire("fill"));
    outs.appendChild(row);
  });
  body.appendChild(outs);

  // right-hand power rail with the "terminate rung" button on it
  const rail = mk("div", "rail-wrap" + (open ? " pulse" : ""));
  rail.appendChild(mk("div", "rail"));
  const term = mk("button", "term", "⇥");
  term.title = open ? "Terminate rung: connect it to a coil, timer, counter or instruction"
                    : "Terminate rung: add another coil / timer / counter / instruction to this rung";
  term.setAttribute("aria-label", "Terminate rung");
  term.onclick = (ev) => { ev.stopPropagation(); openTermMenu(term, ri); };
  rail.appendChild(term);
  body.appendChild(rail);

  const tools = mk("div", "rung-tools");
  const del = mk("button", "icon-btn", "🗑"); del.title = "Delete rung";
  del.onclick = (ev) => { ev.stopPropagation(); model.rungs.splice(ri, 1); sel = null; changed(); };
  tools.appendChild(del);
  body.appendChild(tools);

  card.appendChild(body);
  return card;
}

function renderSheet() {
  sheet.innerHTML = "";
  if (!model.rungs.length) sheet.appendChild(mk("p", "empty", "No rungs yet. Press “+ Add rung” to start, or “Load example”."));
  model.rungs.forEach((r, ri) => sheet.appendChild(renderRung(r, ri)));
  paintLive();
}
function render() { renderSheet(); renderInspector(); }

/* ---------- terminate-rung menu ---------- */
function closeTermMenu() { const m = $("termMenu"); if (m) m.remove(); }
function openTermMenu(btn, ri) {
  closeTermMenu();
  const m = mk("div", "menu"); m.id = "termMenu";
  m.appendChild(mk("div", "menu-title", "Terminate rung with…"));
  [["out", "( )  Output coil", "energises while the rung is true"], ["set", "(S)  Set coil", "latches on"],
   ["rst", "(R)  Reset coil", "latches off"], ["timer", "⏱  Timer", "OUT T… K…  (100 ms ticks)"],
   ["counter", "#  Counter", "OUT C… K…  (counts rising edges)"], ["fnc", "ƒ  Instruction", "MOV, ADD, CMP, INC …"]]
    .forEach(([t, label, sub]) => {
      const b = mk("button", "menu-item", `<span>${label}</span><small>${sub}</small>`);
      b.onclick = (ev) => { ev.stopPropagation(); closeTermMenu();
        model.rungs[ri].outputs.push(newOutput(t)); changed(); select({ ri, kind: "output", oi: model.rungs[ri].outputs.length - 1 }); };
      m.appendChild(b);
    });
  document.body.appendChild(m);
  const r = btn.getBoundingClientRect();
  const w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, r.left - w - 8)) + "px";
  m.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, r.top - h / 2 + 12)) + "px";
}
document.addEventListener("click", closeTermMenu);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeTermMenu(); });

/* ---------- selection + inspector ---------- */
function select(s) { sel = s; render(); const f = document.querySelector("#inspFields input, #inspFields select"); if (f) { f.focus(); if (f.select) f.select(); } }
function currentItem() {
  if (!sel) return null;
  const rung = model.rungs[sel.ri]; if (!rung) return null;
  if (sel.kind === "contact") return rung.groups[sel.gi] && rung.groups[sel.gi].parallel[sel.pi];
  return rung.outputs[sel.oi];
}
function field(label, value, onInput, opts = {}) {
  const l = mk("label", "", ""); l.appendChild(document.createTextNode(label));
  const i = document.createElement("input"); i.type = "text"; i.value = value || ""; i.autocomplete = "off"; i.spellcheck = false;
  if (opts.placeholder) i.placeholder = opts.placeholder;
  i.addEventListener("input", () => { onInput(i.value.toUpperCase()); renderSheet(); save(); scheduleCompile(); syncWatch(); });
  l.appendChild(i); return l;
}

function renderInspector() {
  const insp = $("inspector"), item = currentItem();
  if (!item) { insp.hidden = true; return; }
  insp.hidden = false;
  const isContact = sel.kind === "contact";
  $("inspTitle").textContent = isContact ? "Contact" : item.t === "timer" ? "Timer" : item.t === "counter" ? "Counter"
                              : item.t === "fnc" ? "Instruction" : "Output coil";
  const row = $("inspTypeRow"); row.innerHTML = "";
  const types = isContact ? [["no", "— | | —  NO"], ["nc", "— |/| —  NC"]] : OUT_TYPES;
  types.forEach(([val, label]) => {
    const b = mk("button", item.t === val ? "on" : "", label);
    b.onclick = () => {
      if (isContact) item.t = val;
      else { const rung = model.rungs[sel.ri]; const keep = (val === "out" || val === "set" || val === "rst") &&
                                                      (item.t === "out" || item.t === "set" || item.t === "rst");
        rung.outputs[sel.oi] = keep ? { t: val, dev: item.dev } : newOutput(val); }
      changed();
    };
    row.appendChild(b);
  });
  const f = $("inspFields"); f.innerHTML = "";
  if (item.t === "fnc") {
    const l = mk("label", "", "Instruction"); const s = document.createElement("select");
    Object.keys(FNC).forEach((k) => { const o = document.createElement("option"); o.value = o.textContent = k; if (k === item.op) o.selected = true; s.appendChild(o); });
    s.onchange = () => { item.op = s.value; item.args = FNC[s.value].map((_, i) => (item.args && item.args[i]) || (i === FNC[s.value].length - 1 ? "D0" : "K10")); changed(); };
    l.appendChild(s); f.appendChild(l);
    FNC[item.op].forEach((lab, i) => f.appendChild(field(lab, (item.args || [])[i], (v) => { item.args = item.args || []; item.args[i] = v; }, { placeholder: "K10 / D0" })));
  } else {
    f.appendChild(field("Device", item.dev, (v) => { item.dev = v; }, { placeholder: "X0" }));
    if (item.t === "timer" || item.t === "counter")
      f.appendChild(field(item.t === "timer" ? "Preset (K = 100 ms ticks)" : "Preset (count)", item.preset, (v) => { item.preset = v; }, { placeholder: "K10 or D0" }));
  }
  $("inspParallel").style.display = isContact ? "" : "none";
  $("inspHint").textContent = isContact
    ? "Devices: X/Y inputs and outputs (octal), M relays, S states, T timers, C counters. A parallel branch is an OR."
    : item.t === "timer" ? "Timer runs while the rung is true; its contact (e.g. T0) closes when the time is up. Preset K10 = 1.0 s on a 100 ms timer. Encoding is a best guess."
    : item.t === "counter" ? "Counts each time the rung goes true; contact C0 closes at the preset. Reset it with a RST C0 coil. Encoding is a best guess."
    : item.t === "fnc" ? "Applied instruction: operands are K123 (constant), D0-D255 (data register) or a device. Encoding is a best guess."
    : "OUT energises while the rung is true. SET latches on; RST latches off.";
}
$("inspClose").onclick = () => { sel = null; render(); };
$("inspDelete").onclick = () => {
  if (!sel) return; const rung = model.rungs[sel.ri];
  if (sel.kind === "contact") { const g = rung.groups[sel.gi]; g.parallel.splice(sel.pi, 1); if (!g.parallel.length) rung.groups.splice(sel.gi, 1); }
  else rung.outputs.splice(sel.oi, 1);
  sel = null; changed();
};
$("inspParallel").onclick = () => {
  if (!sel || sel.kind !== "contact") return;
  const g = model.rungs[sel.ri].groups[sel.gi]; g.parallel.push({ t: "no", dev: "X0" });
  changed(); select({ ri: sel.ri, kind: "contact", gi: sel.gi, pi: g.parallel.length - 1 });
};

/* ---------- compile (server is the source of truth) ---------- */
let timer = null;
function scheduleCompile() { clearTimeout(timer); timer = setTimeout(compile, 180); }
function changed() { save(); render(); scheduleCompile(); syncWatch(); }

let lastResult = { il: ["END"], words: ["000F"], bytes: "0f 00", errors: [], warnings: [] };
async function compile() {
  setStatus("compiling…", false);
  try {
    const r = await api("/api/compile", model);
    lastResult = r;
    $("pane-il").textContent = r.il.join("\n");
    $("pane-hex").textContent = `program words (16-bit, little-endian):\n${r.words.join(" ")}\n\nraw bytes (what goes on the wire):\n${r.bytes}`;
    showMessages(r.errors, r.warnings || []);
    setStatus(`${r.words.length} word${r.words.length === 1 ? "" : "s"} · ${r.bytes.split(" ").filter(Boolean).length} bytes`, true);
  } catch (e) { showMessages([String(e.message || e)], []); setStatus("server not reachable", false); }
}
function showMessages(errs, warns) {
  const pane = $("pane-errors"); pane.innerHTML = ""; const badge = $("errBadge");
  errs.forEach((m) => pane.appendChild(mk("div", "msg err", "")).textContent = m);
  warns.forEach((m) => pane.appendChild(mk("div", "msg warn", "")).textContent = "⚠ " + m);
  if (!errs.length) pane.appendChild(mk("div", "msg ok", "")).textContent = "✓ compiles cleanly — but these bytes are unverified on real hardware.";
  const n = errs.length + warns.length;
  badge.hidden = !n; badge.textContent = n; badge.classList.toggle("amber", !errs.length);
}
function setStatus(text, live) { const s = $("status"); s.textContent = text; s.classList.toggle("live", !!live); }

document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".pane").forEach((p) => (p.hidden = true));
    t.classList.add("active"); $("pane-" + t.dataset.tab).hidden = false;
  };
});

$("addRung").onclick = () => { model.rungs.push(BLANK_RUNG()); sel = null; changed(); };
$("loadExample").onclick = () => { model = JSON.parse(JSON.stringify(EXAMPLE)); sel = null; changed(); };
$("loadFlasher").onclick = () => { model = JSON.parse(JSON.stringify(FLASHER)); sel = null; changed(); };
$("loadClock").onclick = () => { model = JSON.parse(JSON.stringify(CLOCK)); sel = null; changed(); };
$("clearAll").onclick = () => { model = { name: "ladder", rungs: [] }; sel = null; changed(); };

function copy(text, label) {
  navigator.clipboard?.writeText(text).then(() => setStatus(label + " copied", true), () => setStatus("copy blocked — select the text manually", false));
}
$("copyIl").onclick = () => copy(lastResult.il.join("\n"), "IL");
$("copyHex").onclick = () => copy(lastResult.bytes, "bytes");
function download(name, data, type) {
  const url = URL.createObjectURL(new Blob([data], { type })); const a = document.createElement("a");
  a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("dlProg").onclick = () => download("program.txt",
  "; PLC Ladder program (reverse-engineered FX opcodes; UNVERIFIED on real hardware)\n; instruction list\n" + lastResult.il.join("\n") +
  "\n\n; program words\n" + lastResult.words.join(" ") + "\n", "text/plain");
$("dlBin").onclick = () => download("program.bin",
  new Uint8Array(lastResult.bytes.split(/\s+/).filter(Boolean).map((h) => parseInt(h, 16))), "application/octet-stream");
$("sendProg").onclick = async () => {
  if (lastResult.errors.length) { toast("Fix the compile errors first (Messages tab).", true); return; }
  if (!lastState || !lastState.connected) { toast("Connect to the PLC first (Monitor tab).", true); setMode("monitor"); return; }
  const n = lastResult.bytes.split(/\s+/).filter(Boolean).length;
  if (!confirm(`Send this program (${n} bytes) to the PLC?\n\n` +
      "- This OVERWRITES the program in the PLC. The old one is backed up to ~/PLCProbe/backups first.\n" +
      "- The PLC must be in STOP.\n- The new program is read back and checked; the backup is restored if it does not match.\n" +
      "- The compiled bytes are UNVERIFIED beyond the one captured sample (timers/counters/instructions are guesses).\n\nContinue?")) return;
  try {
    if (!lastState.allow_write) await api("/api/allow_write", { on: true });
    setStatus("sending…", false);
    const r = await api("/api/sendprog", { hex: lastResult.bytes.replace(/\s+/g, "") });
    toast(`Sent ${r.bytes} bytes and verified. Backup: ${r.backup}`); setStatus("sent + verified", true);
    pollState(true);
  } catch (e) { toast(e.message, true); setStatus("send failed", false); }
};
$("checkDec").onclick = () => { setMode("probe"); setSub("decode"); $("decIn").value = lastResult.bytes; $("disGo").click(); };

/* ---------- compare with the PLC's real program ---------- */
let cmpReport = "";
async function compareWithPlc() {
  document.querySelector('.tab[data-tab="compare"]').click();
  if (!lastState || !lastState.connected) { $("cmpOut").textContent = "Connect to the PLC in the Monitor tab first."; return; }
  const ours = lastResult.bytes.split(/\s+/).filter(Boolean).map((h) => parseInt(h, 16));
  $("cmpOut").textContent = "Reading the PLC…";
  let r;
  try { r = await api("/api/readprog", { nbytes: ours.length + 4 }); } catch (e) { $("cmpOut").textContent = "! " + e.message; return; }
  const plc = r.raw.split(/\s+/).filter(Boolean).map((h) => parseInt(h, 16));
  const word = (b, i) => (b[2 * i] === undefined ? null : b[2 * i] | ((b[2 * i + 1] || 0) << 8));
  const hex = (w) => (w === null ? "----" : w.toString(16).toUpperCase().padStart(4, "0"));
  let wi = 0, good = 0, total = 0, lines = [], html = "<table class='cmp-t'><tr><th>Instruction</th><th>This app</th><th>PLC</th><th></th></tr>";
  lastResult.il.forEach((txt, k) => {
    const n = (lastResult.spans || [])[k] || 1; const o = [], p = [];
    for (let j = 0; j < n; j++) { o.push(word(ours, wi + j)); p.push(word(plc, wi + j)); }
    wi += n;
    const same = o.every((w, j) => w === p[j]); total += n; if (same) good += n;
    const os = o.map(hex).join(" "), ps = p.map(hex).join(" ");
    lines.push(`${txt.padEnd(14)} ours ${os.padEnd(10)} plc ${ps.padEnd(10)} ${same ? "OK" : "DIFF"}`);
    html += `<tr class="${same ? "ok" : "bad"}"><td class="mono">${txt}</td><td class="mono">${os}</td><td class="mono">${ps}</td><td>${same ? "✓" : "✗"}</td></tr>`;
  });
  html += "</table>";
  const verdict = good === total ? "✓ Identical: the PLC holds exactly the bytes this app compiles."
                                 : `${good} of ${total} words match. The differences above show the real encoding.`;
  cmpReport = `PLC Ladder compare (${new Date().toISOString().slice(0, 16)})\n${lines.join("\n")}\n${verdict}\nPLC raw: ${r.raw.slice(0, 3 * (ours.length + 4))}\n`;
  $("cmpOut").innerHTML = `<p class="${good === total ? "okmsg" : "badmsg"}">${verdict}</p>` + html +
    `<p class="hint">PLC bytes: <code>${r.raw.slice(0, 3 * (ours.length + 4))}</code></p>`;
}
$("cmpGo").onclick = compareWithPlc;
$("cmpCopy").onclick = () => copy(cmpReport || "(nothing compared yet)", "report");

/* ---------- live view: colour the diagram from the real PLC ---------- */
let values = {};
function ladderDevices() {
  const set = new Set();
  const add = (d) => { d = (d || "").toUpperCase();
    if (/^[XY][0-7]+$/.test(d) || /^[MST]\d+$/.test(d) || /^C\d+$/.test(d)) set.add(d); };
  model.rungs.forEach((r) => { r.groups.forEach((g) => g.parallel.forEach((c) => add(c.dev)));
                               r.outputs.forEach((o) => { if (o.t !== "fnc") add(o.dev); }); });
  return [...set];
}
function paintLive() {
  const on = $("liveView").checked && lastState && lastState.connected;
  document.querySelectorAll("#sheet .elem").forEach((e) => {
    const v = values[e.dataset.dev];
    let lit = false;
    if (on && v !== undefined && v !== "?") { const isOn = v === "ON"; lit = e.classList.contains("contact") && e.dataset.t === "nc" ? !isOn : isOn; }
    e.classList.toggle("lit", lit);
    e.classList.toggle("dark", !!on && !lit);
  });
}
$("liveView").onchange = () => { store.set("plc-live", $("liveView").checked); syncWatch(); paintLive(); };

/* =====================================================================================================
   MONITOR
   ===================================================================================================== */
let lastState = null;
let monWatch = store.get("plc-watch") || [];

async function loadPorts() {
  try {
    const p = await api("/api/ports");
    const showAll = $("showAll").checked, last = store.get("plc-conn") || {};
    const shown = p.ports.filter((x) => x.active || showAll || x.port === last.port);
    const hidden = p.ports.length - shown.length;
    ["portSel", "pPort", "tPlc"].forEach((id) => {
      const s = $(id), keep = s.value; s.innerHTML = "";
      if (!shown.length) s.appendChild(new Option("(no active serial ports - plug in the cable, or tick “show inactive”)", ""));
      shown.forEach((x) => s.appendChild(new Option((x.usb ? "USB  " : "") + (x.desc ? `${x.port} — ${x.desc}` : x.port) + (x.active ? "" : "  (inactive)"), x.port)));
      const want = keep || last.port; if (want && shown.some((x) => x.port === want)) s.value = want;
    });
    const tc = p.tapcfg || {}, bn = $("tapBanner");
    if (tc.gx_port) {
      if (!$("tGx").value) $("tGx").value = tc.tap_port;
      bn.hidden = false; bn.className = "banner ok";
      bn.innerHTML = `<b>Virtual COM pair ready:</b> in GX Developer choose <b>${tc.gx_port}</b> (Online → Transfer setup, 9600). ` +
        `The tap listens on <b>${tc.tap_port}</b> (filled in below) and talks to your real PLC port. ` +
        (tc.pair_tested === false ? "<br>⚠ The loop-back test did not pass at setup; a reboot often fixes it." : "");
    } else if (!p.posix) {
      bn.hidden = false; bn.className = "banner";
      bn.innerHTML = "No virtual COM pair yet. Close this and double-click <b>Install-Windows-with-Tap.bat</b> once (one admin prompt)."; 
    } else bn.hidden = true;
    $("showAll").title = hidden > 0 ? `${hidden} inactive port${hidden === 1 ? "" : "s"} hidden` : "nothing hidden";
    ["setSel", "pSet", "tSet", "tGxSet"].forEach((id) => { const s = $(id); if (!s.options.length) p.settings.forEach((x) => s.appendChild(new Option(x, x))); });
    if (!$("tGxSet").dataset.init) { $("tGxSet").value = "9600 7E1"; $("tGxSet").dataset.init = "1"; }
    if (last.settings) ["setSel", "pSet", "tSet"].forEach((id) => ($(id).value = last.settings));
  } catch (e) { toast("Could not list ports: " + e.message, true); }
}
$("showAll").checked = !!store.get("plc-showall");
$("showAll").onchange = () => { store.set("plc-showall", $("showAll").checked); loadPorts(); };
$("portRefresh").onclick = loadPorts;

$("btnConnect").onclick = async () => {
  store.set("plc-conn", { port: $("portSel").value, settings: $("setSel").value });
  try { await api("/api/connect", { port: $("portSel").value, settings: $("setSel").value }); await pollState(true); }
  catch (e) { toast(e.message, true); }
};
$("btnDemo").onclick = async () => { try { await api("/api/connect", { demo: true, settings: $("setSel").value }); await pollState(true); } catch (e) { toast(e.message, true); } };
$("btnDisconnect").onclick = async () => { try { await api("/api/disconnect", {}); await pollState(true); } catch (e) { toast(e.message, true); } };

$("allowWrite").onchange = async () => {
  const want = $("allowWrite").checked;
  if (want && !confirm("Enable writing?\n\nForcing devices, writing D registers and RUN/STOP change the real PLC. " +
                       "Do you have a backup of its program?")) { $("allowWrite").checked = false; return; }
  try { await api("/api/allow_write", { on: want }); await pollState(true); } catch (e) { toast(e.message, true); }
};
$("btnRun").onclick = () => api("/api/runstop", { run: true }).catch((e) => toast(e.message, true));
$("btnStop").onclick = () => api("/api/runstop", { run: false }).catch((e) => toast(e.message, true));

function addWatch(text) {
  text.split(/[\s,;]+/).map((s) => s.trim().toUpperCase()).filter(Boolean).forEach((l) => { if (!monWatch.includes(l)) monWatch.push(l); });
  store.set("plc-watch", monWatch); buildWatchTable(); syncWatch();
}
$("watchAdd").onclick = () => { addWatch($("watchIn").value); $("watchIn").value = ""; };
$("watchIn").addEventListener("keydown", (e) => { if (e.key === "Enter") $("watchAdd").click(); });
$("watchIO").onclick = () => addWatch("X0 X1 X2 X3 X4 X5 X6 X7 Y0 Y1 Y2 Y3 Y4 Y5 Y6 Y7");
$("watchClear").onclick = () => { monWatch = []; store.set("plc-watch", monWatch); buildWatchTable(); syncWatch(); };

function buildWatchTable() {
  const tb = $("watchBody"); tb.innerHTML = "";
  $("watchEmpty").hidden = monWatch.length > 0;
  monWatch.forEach((lab) => {
    const isD = lab[0] === "D";
    const tr = mk("tr", "", `<td class="mono">${lab}</td><td><span class="val" data-lab="${lab}">–</span></td><td class="ctl"></td><td></td>`);
    const ctl = tr.querySelector(".ctl");
    if (isD) {
      const inp = mk("input", "num"); inp.type = "text"; inp.placeholder = "value"; inp.size = 7;
      const go = mk("button", "ghost small", "Set");
      go.onclick = () => api("/api/write_d", { dev: lab, value: parseInt(inp.value, 10) }).catch((e) => toast(e.message, true));
      ctl.append(inp, go);
    } else {
      const on = mk("button", "ghost small", "Force ON"), off = mk("button", "ghost small", "Force OFF");
      on.onclick = () => api("/api/force", { dev: lab, on: true }).catch((e) => toast(e.message, true));
      off.onclick = () => api("/api/force", { dev: lab, on: false }).catch((e) => toast(e.message, true));
      ctl.append(on, off);
    }
    const rm = mk("button", "icon-btn ghost", "×"); rm.title = "Remove";
    rm.onclick = () => { monWatch = monWatch.filter((x) => x !== lab); store.set("plc-watch", monWatch); buildWatchTable(); syncWatch(); };
    tr.lastElementChild.appendChild(rm);
    tb.appendChild(tr);
  });
}

let syncTimer = null;
function syncWatch() {
  clearTimeout(syncTimer);
  syncTimer = setTimeout(() => {
    const labs = new Set(monWatch.filter((l) => /^[XYMSTCD]\d+$/.test(l)));
    if ($("liveView").checked) ladderDevices().forEach((d) => labs.add(d));
    api("/api/watch", { items: [...labs] }).catch(() => {});
  }, 150);
}

$("btnReadProg").onclick = async () => {
  try { const p = await api("/api/readprog", { nbytes: 256 });
        $("progOut").textContent = p.lines.join("\n") + "\n\nraw bytes:\n" + p.raw; }
  catch (e) { toast(e.message, true); }
};

function setConsole(pre, text) {
  if (pre.dataset.text === text) return;
  const stick = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 24;
  pre.dataset.text = text; pre.textContent = text; if (stick) pre.scrollTop = pre.scrollHeight;
}

let polling = false;
async function pollState(once) {
  if (polling && !once) return;
  polling = true;
  let wait = 2000;
  try {
    const s = await api("/api/state");
    lastState = s; values = s.values || {};
    const chip = $("liveChip");
    if (s.connected) {
      chip.textContent = `● ${s.demo ? "Demo · " : ""}${s.status.split("  ")[0]} · ${s.running === null ? "?" : s.running ? "RUN" : "STOP"}`;
      chip.className = "chip " + (s.running ? "run" : "stop");
    } else { chip.textContent = "● Not connected"; chip.className = "chip off"; }
    $("btnConnect").hidden = $("btnDemo").hidden = s.connected;
    $("btnDisconnect").hidden = !s.connected;
    $("mStatus").textContent = s.connected ? `${s.demo ? "Demo PLC" : s.port} — ${s.status}` : "Not connected";
    const run = $("mRun"); run.hidden = !s.connected || s.running === null;
    run.textContent = s.running ? "RUN" : "STOP"; run.className = "pill " + (s.running ? "run" : "stop");
    if ($("allowWrite").checked !== s.allow_write) $("allowWrite").checked = s.allow_write;
    $("btnRun").disabled = $("btnStop").disabled = !(s.connected && s.allow_write);
    $("watchBody").classList.toggle("writable", s.allow_write && s.connected);
    document.querySelectorAll(".val").forEach((v) => { const x = values[v.dataset.lab];
      v.textContent = x === undefined ? "–" : x; v.className = "val" + (x === "ON" ? " on" : x === "?" ? " bad" : ""); });
    setConsole($("monLog"), (s.log || []).join("\n"));
    paintLive();
    wait = s.connected ? 700 : 2000;
  } catch (e) { /* server briefly busy */ }
  polling = false;
  if (!once) setTimeout(pollState, wait);
}

/* =====================================================================================================
   PROBE
   ===================================================================================================== */
function setSub(name) {
  document.querySelectorAll(".subtabs button").forEach((b) => b.classList.toggle("on", b.dataset.sub === name));
  ["find", "tap", "decode"].forEach((n) => ($("sub-" + n).hidden = n !== name));
  $("jobBox").hidden = name === "decode";
}
document.querySelectorAll(".subtabs button").forEach((b) => (b.onclick = () => setSub(b.dataset.sub)));

$("pRun").onclick = () => startJob({ kind: "probe", port: $("pPort").value, settings: $("pSet").value,
  search: $("pSearch").checked, sweep: $("pSweep").checked, demo: $("pDemo").checked });
$("tRun").onclick = () => {
  if ($("tWrites").checked && !confirm("Let GX writes through to the real PLC?\n\nA program download will overwrite the PLC. Only do this with a backup.")) { $("tWrites").checked = false; return; }
  startJob({ kind: "tap", plc: $("tPlc").value, gx: $("tGx").value.trim(), settings: $("tSet").value, gx_settings: $("tGxSet").value, demo: $("tDemo").checked, pass_writes: $("tWrites").checked });
};
async function startJob(a) {
  try { await api("/api/job/start", a); jobWatch(); pollState(true); } catch (e) { toast(e.message, true); }
}
$("jobStop").onclick = () => api("/api/job/stop", {}).catch((e) => toast(e.message, true));

let jobTimer = null;
async function jobWatch() {
  clearTimeout(jobTimer);
  try {
    const j = await api("/api/job");
    if (j.lines.length) setConsole($("jobLog"), j.lines.join("\n"));
    $("jobStop").disabled = !j.running;
    $("pRun").disabled = $("tRun").disabled = j.running;
    if (j.found && !j.running && jobWatch.adopted !== j.outdir) {
      jobWatch.adopted = j.outdir;
      ["setSel", "pSet", "tSet"].forEach((id) => ($(id).value = j.found));
      store.set("plc-conn", { port: $("pPort").value || $("portSel").value, settings: j.found });
      $("portSel").value = $("pPort").value || $("portSel").value;
      toast(`PLC answers at ${j.found} - Monitor will use it.`);
    }
    $("jobState").textContent = j.running ? `${j.kind} running…` : (j.kind ? `${j.kind} finished` : "");
    if (j.running || !$("view-probe").hidden) jobTimer = setTimeout(jobWatch, j.running ? 500 : 2500);
  } catch (e) { jobTimer = setTimeout(jobWatch, 2500); }
}

async function decode(path) {
  try { const r = await api(path, { text: $("decIn").value }); setConsole($("decOut"), r.lines.join("\n")); }
  catch (e) { setConsole($("decOut"), "! " + e.message); }
}
$("decGo").onclick = () => decode("/api/decode");
$("disGo").onclick = () => decode("/api/disasm");
$("decFile").onchange = (e) => { const f = e.target.files[0]; if (!f) return;
  const fr = new FileReader(); fr.onload = () => { $("decIn").value = fr.result; $("decGo").click(); }; fr.readAsText(f); };

/* =====================================================================================================
   SECTIONS + boot
   ===================================================================================================== */
function setMode(m) {
  document.querySelectorAll(".mode").forEach((b) => b.classList.toggle("active", b.dataset.mode === m));
  ["ladder", "monitor", "probe"].forEach((n) => ($("view-" + n).hidden = n !== m));
  store.set("plc-mode", m); closeTermMenu();
  if (m === "monitor") loadPorts();
  if (m === "probe") { loadPorts(); jobWatch(); }
}
document.querySelectorAll(".mode").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
$("liveChip").onclick = () => setMode("monitor");

api("/api/version").then((v) => { $("ver").textContent = `v${v.version} · built ${v.build} · ladder designer, monitor and probe for FX-style PLCs`; }).catch(() => {});

$("liveView").checked = !!store.get("plc-live");
buildWatchTable();
render();
compile();
loadPorts();
pollState();
setSub("find");
setMode(store.get("plc-mode") || "ladder");
syncWatch();
