"use strict";
/* PLC Ladder - Schematic (electrical circuit) and Logic-gate renderers.
   Both draw the SAME expression tree the ladder editor edits:
     {k:"c",t:"no"|"nc",dev}  contact     {k:"s",c:[..]}  series = AND
     {k:"p",c:[..]}           parallel = OR {k:"n",c:[x]}   NOT
   They only draw; clicks are handed back through ctx.pick / ctx.pickOut. No external libraries. */
const Circuit = (() => {
  const LAY = new WeakMap();   // layout cache, kept off the model so it never gets saved
  const NS = "http://www.w3.org/2000/svg";
  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  const txt = (parent, x, y, s, cls, anchor) => { const t = el("text", { x, y, class: cls || "", "text-anchor": anchor || "middle" }, parent); t.textContent = s; return t; };
  const lvl = (v) => (v === true ? " on" : v === false ? " off" : "");
  const and3 = (a, b) => (a === false || b === false ? false : a === null || b === null ? null : true);
  const or3 = (a, b) => (a === true || b === true ? true : a === null || b === null ? null : false);
  const D = (s) => (s || "?").toUpperCase();

  /* ---------- boolean equation text (also shown on the ladder tab) ---------- */
  function eq(n, top) {
    if (n.k === "c") return (n.t === "nc" ? "¬" : "") + D(n.dev);
    if (n.k === "n") return "¬(" + eq(n.c[0], true) + ")";
    const parts = n.c.map((x) => { const t = eq(x); return (n.k === "s" && x.k === "p") || (n.k === "p" && x.k === "s" && false) ? "(" + t + ")" : t; });
    const s = parts.join(n.k === "s" ? " · " : " + ");
    return top || n.k === "s" ? s : s;   // OR groups inside AND get brackets above
  }
  function outText(o) {
    if (o.t === "timer") return `T ${D(o.dev)} ${D(o.preset)}`;
    if (o.t === "counter") return `C ${D(o.dev)} ${D(o.preset)}`;
    if (o.t === "fnc") return `${o.op || "?"}(${(o.args || []).map(D).join(", ")})`;
    return (o.t === "set" ? "SET " : o.t === "rst" ? "RST " : "") + D(o.dev);
  }
  function equation(rung) {
    const e = rung.expr ? eq(rung.expr, true) : "";
    const outs = rung.outputs.map(outText).join(" ; ");
    if (!e && !outs) return "";
    return (outs || "(no output)") + (e ? "  ⇐  " + e : "");
  }

  function svgBox(host, w, h) {
    const svg = el("svg", { class: "sv", viewBox: `0 0 ${w} ${h}`, width: w, height: h, role: "img" });
    host.appendChild(svg); return svg;
  }
  function hit(svg, x, y, w, h, fn, title) {
    const r = el("rect", { x, y, width: w, height: h, class: "hit" }, svg);
    r.addEventListener("click", (ev) => { ev.stopPropagation(); fn(); });
    if (title) { const t = el("title", {}, r); t.textContent = title; }
    return r;
  }
  function wireSeg(svg, x1, y1, x2, y2, v) { return el("line", { x1, y1, x2, y2, class: "w" + lvl(v) }, svg); }
  function dot(svg, x, y, v) { return el("circle", { cx: x, cy: y, r: 3.6, class: "dotc" + lvl(v) }, svg); }

  /* output (load) symbol, shared by both views. Returns its connection point on the left. */
  function drawLoad(svg, o, x, yb, active, ri, oi, ctx) {
    const s = ctx.sel(), isSel = s && s.kind === "output" && s.ri === ri && s.oi === oi;
    const [a, b] = ctx.outLabel(o);
    const g = el("g", { class: "load" + (active === true ? " lit" : "") + (isSel ? " picked" : "") }, svg);
    let w;
    if (o.t === "out" && /^Y/i.test(o.dev || "")) {                      // lamp
      w = 40; el("circle", { cx: x + 20, cy: yb, r: 15, class: "s" }, g);
      el("path", { d: `M${x + 9.4},${yb - 10.6} L${x + 30.6},${yb + 10.6} M${x + 30.6},${yb - 10.6} L${x + 9.4},${yb + 10.6}`, class: "s" }, g);
      txt(g, x + 20, yb - 22, a, "lab");
    } else if (o.t === "timer" || o.t === "counter" || o.t === "fnc") {  // function box
      w = 96; el("rect", { x, y: yb - 20, width: w, height: 40, rx: 4, class: "s box" }, g);
      txt(g, x + w / 2, yb - 4, o.t === "fnc" ? a : a, "lab strong"); txt(g, x + w / 2, yb + 12, o.t === "fnc" ? b : (o.t === "timer" ? "TIMER " : "COUNT ") + b, "lab small");
    } else {                                                             // relay coil
      w = 50; el("rect", { x, y: yb - 15, width: w, height: 30, rx: 3, class: "s box" }, g);
      txt(g, x + w / 2, yb + 5, o.t === "set" ? "S" : o.t === "rst" ? "R" : "K", "lab strong");
      txt(g, x + w / 2, yb - 22, a, "lab");
    }
    hit(svg, x - 2, yb - 26, w + 4, 52, () => ctx.pickOut(ri, oi), a);
    return w;
  }

  /* =================================================================================================
     SCHEMATIC
     ================================================================================================= */
  function sLay(n) {
    if (n.k === "c") return { w: 88, h: 60, cy: 34 };
    const ks = n.c.map(sLay); LAY.set(n, ks);
    if (n.k === "s") {
      const top = Math.max(...ks.map((k) => k.cy)), bot = Math.max(...ks.map((k) => k.h - k.cy));
      return { w: ks.reduce((a, k) => a + k.w, 0) + 12 * (ks.length - 1), h: top + bot, cy: top };
    }
    if (n.k === "p") {
      const w = Math.max(...ks.map((k) => k.w)) + 28;
      return { w, h: ks.reduce((a, k) => a + k.h, 0) + 6 * (ks.length - 1), cy: ks[0].cy };
    }
    const k = ks[0];
    return { w: k.w + 36, h: k.h + 38, cy: k.cy + 26 };
  }
  function sDraw(svg, n, x, y, pin, ri, ctx, L) {
    L = L || sLay(n);
    const yb = y + L.cy, live = ctx.live, s = ctx.sel();
    const picked = s && s.kind === "node" && s.ri === ri && s.node === n;
    if (n.k === "c") {
      const v = live ? ctx.evalNode(n) : null;
      const closed = live ? v === true : n.t === "nc";
      const x1 = x + 20, x2 = x + 68;
      const pout = live ? and3(pin, v) : null;
      wireSeg(svg, x, yb, x1, yb, live ? pin : null);
      wireSeg(svg, x2, yb, x + 88, yb, pout);
      const g = el("g", { class: "contact" + (picked ? " picked" : "") + (live && v ? " lit" : "") }, svg);
      if (picked) el("rect", { x: x + 2, y: yb - 32, width: 84, height: 54, rx: 6, class: "selbox" }, g);
      el("line", closed ? { x1, y1: yb, x2, y2: yb, class: "s" } : { x1, y1: yb, x2: x2 - 4, y2: yb - 22, class: "s" }, g);
      el("circle", { cx: x1, cy: yb, r: 3.8, class: "term" }, g); el("circle", { cx: x2, cy: yb, r: 3.8, class: "term" }, g);
      if (n.t === "nc") el("line", { x1: x + 40, y1: yb - 8, x2: x + 52, y2: yb + 8, class: "s" }, g);   // NC cross-tick
      txt(g, x + 44, yb - 25, D(n.dev), "lab");
      txt(g, x + 44, yb + 20, n.t === "nc" ? "NC" : "NO", "lab small");
      hit(svg, x + 2, yb - 32, 84, 54, () => ctx.pick(ri, n), `${D(n.dev)} ${n.t === "nc" ? "normally closed" : "normally open"}`);
      return pout;
    }
    if (n.k === "s") {
      let cx = x, p = pin;
      n.c.forEach((k, i) => {
        const kl = LAY.get(n)[i];
        if (i) { wireSeg(svg, cx, yb, cx + 12, yb, live ? p : null); hit(svg, cx, yb - 7, 12, 14, () => ctx.pick(ri, n), "series (AND)"); cx += 12; }
        p = sDraw(svg, k, cx, y + L.cy - kl.cy, p, ri, ctx, kl); cx += kl.w;
      });
      if (picked) el("rect", { x: x - 3, y: y - 3, width: L.w + 6, height: L.h + 6, rx: 8, class: "selgrp" }, svg);
      return p;
    }
    if (n.k === "p") {
      const W = L.w; let yy = y; const outs = [], ys = [];
      n.c.forEach((k, i) => {
        const kl = LAY.get(n)[i], ybk = yy + kl.cy; ys.push(ybk);
        wireSeg(svg, x + 8, ybk, x + 14, ybk, live ? pin : null);
        const po = sDraw(svg, k, x + 14, yy, pin, ri, ctx, kl); outs.push(po);
        wireSeg(svg, x + 14 + kl.w, ybk, x + W - 8, ybk, po);
        yy += kl.h + 6;
      });
      const pout = outs.reduce(or3, false);
      wireSeg(svg, x, yb, x + 8, yb, live ? pin : null); wireSeg(svg, x + W - 8, yb, x + W, yb, pout);
      if (ys.length > 1) {
        wireSeg(svg, x + 8, ys[0], x + 8, ys[ys.length - 1], live ? pin : null);
        wireSeg(svg, x + W - 8, ys[0], x + W - 8, ys[ys.length - 1], pout);
        hit(svg, x + 2, ys[0], 12, ys[ys.length - 1] - ys[0], () => ctx.pick(ri, n), "parallel (OR)");
        hit(svg, x + W - 14, ys[0], 12, ys[ys.length - 1] - ys[0], () => ctx.pick(ri, n), "parallel (OR)");
      }
      ys.forEach((q) => { dot(svg, x + 8, q, live ? pin : null); dot(svg, x + W - 8, q, outs[ys.indexOf(q)]); });
      if (picked) el("rect", { x: x - 3, y: y - 3, width: W + 6, height: L.h + 6, rx: 8, class: "selgrp" }, svg);
      return pout;
    }
    // NOT: drawn as a dashed box around its contents
    const kl = LAY.get(n)[0], inner = live ? ctx.evalNode(n.c[0]) : null;
    el("rect", { x: x + 4, y: y + 4, width: L.w - 8, height: L.h - 8, rx: 8, class: "notrect" + (picked ? " picked" : "") }, svg);
    txt(svg, x + 12, y + 17, "NOT (inverted)", "lab small", "start");
    wireSeg(svg, x, yb, x + 18, yb, live ? pin : null);
    sDraw(svg, n.c[0], x + 18, y + L.cy - kl.cy + 8 - 8 + 0, pin, ri, ctx, kl);
    const pout = live ? and3(pin, inner === null ? null : !inner) : null;
    wireSeg(svg, x + L.w - 18, yb, x + L.w, yb, pout);
    hit(svg, x + 4, y + 4, L.w - 8, 16, () => ctx.pick(ri, n), "NOT");
    return pout;
  }
  function schematic(host, rung, ri, ctx) {
    const live = ctx.live;
    const L = rung.expr ? sLay(rung.expr) : { w: 20, h: 60, cy: 34 };
    const outs = rung.outputs, rowH = 66;
    const exprX = 56, busX = exprX + L.w + 34, loadX = busX + 30;
    const loadW = 100, railX = loadX + loadW + 36;
    const baseY = 38 + L.cy;                                              // baseline of the first output
    const bottomOuts = baseY + Math.max(0, outs.length - 1) * rowH + 40;
    const H = Math.max(38 + L.h + 18, bottomOuts) + 36, W = railX + 40;
    const svg = svgBox(host, W, H);
    // rails
    el("line", { x1: 28, y1: 30, x2: 28, y2: H - 30, class: "rail" }, svg);
    el("line", { x1: railX, y1: 30, x2: railX, y2: H - 30, class: "rail" }, svg);
    txt(svg, 28, 20, "+24 V", "lab strong"); txt(svg, railX, 20, "0 V", "lab strong");
    const gy = H - 30;                                                   // ground symbol under the 0V rail
    [[16, 0], [10, 6], [4, 12]].forEach(([hw, dy]) => el("line", { x1: railX - hw, y1: gy + dy, x2: railX + hw, y2: gy + dy, class: "rail" }, svg));
    // expression
    wireSeg(svg, 28, baseY, exprX, baseY, live ? true : null); dot(svg, 28, baseY, live ? true : null);
    let pout = live ? true : null;
    if (rung.expr) pout = sDraw(svg, rung.expr, exprX, 38, live ? true : null, ri, ctx, L);
    else { wireSeg(svg, exprX, baseY, exprX + L.w, baseY, null); }
    wireSeg(svg, exprX + L.w, baseY, busX, baseY, pout);
    // outputs on a vertical bus
    if (outs.length) {
      const lastY = baseY + (outs.length - 1) * rowH;
      if (outs.length > 1) wireSeg(svg, busX, baseY, busX, lastY, pout);
      outs.forEach((o, oi) => {
        const yb = baseY + oi * rowH;
        wireSeg(svg, busX, yb, loadX, yb, pout); dot(svg, busX, yb, pout);
        const w = drawLoad(svg, o, loadX, yb, live ? pout : false, ri, oi, ctx);
        wireSeg(svg, loadX + w, yb, railX, yb, live ? pout : null); dot(svg, railX, yb, live ? pout : null);
      });
    } else {
      wireSeg(svg, busX, baseY, busX + 40, baseY, pout);
      el("line", { x1: busX + 40, y1: baseY - 10, x2: busX + 40, y2: baseY + 10, class: "w off" }, svg);
      txt(svg, busX + 50, baseY + 4, "open - press Terminate to connect a load", "lab small open", "start");
    }
    return svg;
  }

  /* =================================================================================================
     LOGIC GATES
     ================================================================================================= */
  const GW = 56, BUB = 10;                // gate body width, bubble allowance
  function gateTree(n) {
    if (n.k === "c") return { type: "IN", ref: n, dev: n.dev, nc: n.t === "nc" };
    if (n.k === "n") {
      const c = n.c[0];
      if (c.k === "s" || c.k === "p") {
        const g = gateTree(c), inv = { AND: "NAND", NAND: "AND", OR: "NOR", NOR: "OR", XOR: "XNOR", XNOR: "XOR" }[g.type];
        if (inv) { g.type = inv; g.ref = n; return g; }
      }
      return { type: "NOT", kids: [gateTree(c)], ref: n };
    }
    const x = xorOf(n); if (x) return x;
    return { type: n.k === "s" ? "AND" : "OR", kids: n.c.map(gateTree), ref: n };
  }
  function xorOf(n) {                       // (a·¬b)+(¬a·b) = XOR,  (a·b)+(¬a·¬b) = XNOR  (two inputs)
    if (n.k !== "p" || n.c.length !== 2) return null;
    const [A, B] = n.c;
    if (A.k !== "s" || B.k !== "s" || A.c.length !== 2 || B.c.length !== 2) return null;
    const all = [...A.c, ...B.c]; if (!all.every((c) => c.k === "c")) return null;
    const d1 = D(A.c[0].dev), d2 = D(A.c[1].dev);
    if (d1 === d2) return null;
    const b = B.c.find((c) => D(c.dev) === d1), b2 = B.c.find((c) => D(c.dev) === d2);
    if (!b || !b2 || b === b2) return null;
    const a1 = A.c[0], a2 = A.c[1];
    const xor = a1.t !== a2.t && b.t !== b2.t && a1.t !== b.t;
    const xnor = a1.t === a2.t && b.t === b2.t && a1.t !== b.t;
    if (!xor && !xnor) return null;
    const pos = (d) => all.find((c) => D(c.dev) === d && c.t === "no");
    return { type: xor ? "XOR" : "XNOR", ref: n, kids: [{ type: "IN", ref: pos(d1), dev: pos(d1).dev, nc: false }, { type: "IN", ref: pos(d2), dev: pos(d2).dev, nc: false }] };
  }
  const gH = (k) => Math.max(46, 18 * k + 10);
  function gLay(g) {
    if (g.type === "IN") { g.w = 112; g.h = 34; return g; }
    g.kids.forEach(gLay);
    const kh = g.kids.reduce((a, k) => a + k.h, 0) + 8 * (g.kids.length - 1);
    g.gh = g.type === "NOT" ? 40 : gH(g.kids.length);
    g.h = Math.max(kh, g.gh) + 4; g.kh = kh;
    g.w = Math.max(...g.kids.map((k) => k.w)) + 34 + GW + BUB;
    return g;
  }
  const SYMBOL = { AND: "&", NAND: "&", OR: "≥1", NOR: "≥1", XOR: "=1", XNOR: "=1", NOT: "1" };
  const BUBBLED = { NAND: 1, NOR: 1, XNOR: 1, NOT: 1 };
  function gVal(g, ctx) { return ctx.live ? ctx.evalNode(g.ref) : null; }
  function gDraw(svg, g, x, y, ri, ctx) {          // returns {x,y,v} of the output pin
    const live = ctx.live, s = ctx.sel(), picked = s && s.kind === "node" && s.ri === ri && s.node === g.ref;
    if (g.type === "IN") {
      const yb = y + g.h / 2, raw = live ? ctx.devVal(g.dev) : null, grp = el("g", { class: "gin" + (picked ? " picked" : "") + (raw ? " lit" : "") }, svg);
      if (picked) el("rect", { x: x - 2, y: yb - 15, width: g.w + 2, height: 30, rx: 5, class: "selbox" }, grp);
      txt(grp, x + 4, yb + 4, D(g.dev), "lab strong", "start");
      let out = x + 56;
      wireSeg(svg, x + 46, yb, out, yb, raw);
      if (g.nc) {                                   // normally-closed contact = inverter on the input
        wireSeg(svg, out, yb, out, yb, raw);
        el("path", { d: `M${out},${yb - 10} L${out + 20},${yb} L${out},${yb + 10} Z`, class: "s" }, grp);
        el("circle", { cx: out + 25, cy: yb, r: 4.5, class: "s" }, grp);
        const v = live ? ctx.evalNode(g.ref) : null; out += 30;
        wireSeg(svg, out, yb, x + g.w, yb, v);
        hit(svg, x - 2, yb - 15, g.w + 2, 30, () => ctx.pick(ri, g.ref), `${D(g.dev)} (NC)`);
        return { x: x + g.w, y: yb, v };
      }
      wireSeg(svg, out, yb, x + g.w, yb, raw);
      hit(svg, x - 2, yb - 15, g.w + 2, 30, () => ctx.pick(ri, g.ref), D(g.dev));
      return { x: x + g.w, y: yb, v: raw };
    }
    const kidW = Math.max(...g.kids.map((k) => k.w));
    let yy = y + 2 + (g.h - 4 - g.kh) / 2;
    const pins = g.kids.map((k) => { const p = gDraw(svg, k, x + (kidW - k.w), yy, ri, ctx); yy += k.h + 8; return p; });
    const gx = x + kidW + 34, cy = y + g.h / 2, top = cy - g.gh / 2, bot = cy + g.gh / 2;
    const v = gVal(g, ctx), n = g.kids.length;
    pins.forEach((p, i) => {
      const py = n === 1 ? cy : top + g.gh * (i + 0.5) / n, mx = gx - 18 + (i % 2) * 0;
      el("path", { d: `M${p.x},${p.y} H${mx} V${py} H${gx}`, class: "w" + lvl(p.v) }, svg);
    });
    const grp = el("g", { class: "gate" + (v === true ? " lit" : "") + (picked ? " picked" : "") }, svg);
    const t = g.type;
    if (picked) el("rect", { x: gx - 10, y: top - 6, width: GW + BUB + 20, height: g.gh + 12, rx: 8, class: "selbox" }, grp);
    if (t === "AND" || t === "NAND") el("path", { d: `M${gx},${top} H${gx + GW / 2} A${GW / 2},${g.gh / 2} 0 0 1 ${gx + GW / 2},${bot} H${gx} Z`, class: "s fillp" }, grp);
    else if (t === "NOT") el("path", { d: `M${gx},${cy - 18} L${gx + GW - 6},${cy} L${gx},${cy + 18} Z`, class: "s fillp" }, grp);
    else {
      el("path", { d: `M${gx},${top} Q${gx + GW * .55},${top} ${gx + GW},${cy} Q${gx + GW * .55},${bot} ${gx},${bot} Q${gx + GW * .3},${cy} ${gx},${top} Z`, class: "s fillp" }, grp);
      if (t === "XOR" || t === "XNOR") el("path", { d: `M${gx - 7},${top} Q${gx + GW * .23},${cy} ${gx - 7},${bot}`, class: "s" }, grp);
    }
    txt(grp, gx + (t === "NOT" ? 14 : 22), cy + 4, SYMBOL[t], "lab small");
    txt(grp, gx + GW / 2 + 4, bot + 14, t, "lab tiny");
    let ox = gx + GW; if (BUBBLED[t]) { el("circle", { cx: ox + 5, cy, r: 5, class: "s fillp" }, grp); ox += 10; }
    wireSeg(svg, ox, cy, x + g.w, cy, v);
    hit(svg, gx - 8, top - 4, GW + BUB + 16, g.gh + 8, () => ctx.pick(ri, g.ref), t + " gate");
    return { x: x + g.w, y: cy, v };
  }
  function gates(host, rung, ri, ctx) {
    const live = ctx.live, outs = rung.outputs, rowH = 58;
    let G = null; if (rung.expr) G = gLay(gateTree(rung.expr));
    const gw = G ? G.w : 40, gh = G ? G.h : 40;
    const x0 = 16, loadX = x0 + gw + 44;
    const H = Math.max(gh, outs.length * rowH, 40) + 28, W = loadX + 130;
    const svg = svgBox(host, W, H);
    const cy = H / 2;
    let pin;
    if (G) pin = gDraw(svg, G, x0, (H - gh) / 2, ri, ctx); else pin = { x: x0 + gw, y: cy, v: null };
    if (!outs.length) { wireSeg(svg, pin.x, pin.y, loadX, pin.y, pin.v); txt(svg, loadX + 6, pin.y + 4, "open - press Terminate", "lab small open", "start"); return svg; }
    const total = outs.length * rowH, top = cy - total / 2 + rowH / 2, busX = pin.x + 20;
    wireSeg(svg, pin.x, pin.y, busX, pin.y, pin.v);
    if (outs.length > 1) wireSeg(svg, busX, top, busX, top + (outs.length - 1) * rowH, pin.v);
    else if (Math.abs(top - pin.y) > 1) wireSeg(svg, busX, pin.y, busX, top, pin.v);
    outs.forEach((o, oi) => {
      const yb = top + oi * rowH;
      wireSeg(svg, busX, yb, loadX, yb, pin.v);
      drawLoad(svg, o, loadX, yb, live ? pin.v : false, ri, oi, ctx);
    });
    return svg;
  }

  return { schematic, gates, equation, eq };
})();
