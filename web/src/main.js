// Viewer for recorded Quoinstone output. Data comes from gallery.js (window.GALLERY).
(function () {
  "use strict";
  const gallery = window.GALLERY || [];
  const $ = (id) => document.getElementById(id);
  const exampleSel = $("example"), fnSel = $("function"), code = $("code"), readout = $("type-readout");
  let current = null, fn = null, blockIndex = 0, order = [];

  function el(tag, attrs, text) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v; else e.setAttribute(k, v);
    }
    if (text !== undefined) e.textContent = text;
    return e;
  }

  gallery.forEach((g, i) => exampleSel.append(el("option", { value: String(i) }, g.title)));
  exampleSel.addEventListener("change", () => load(Number(exampleSel.value)));
  fnSel.addEventListener("change", () => selectFunction(Number(fnSel.value)));
  $("prev").addEventListener("click", () => step(-1));
  $("next").addEventListener("click", () => step(1));

  function load(i) {
    current = gallery[i];
    $("command").textContent = "$ " + current.command;
    renderSource();
    renderDiagnostics();
    fnSel.replaceChildren();
    current.functions.forEach((f, j) => fnSel.append(el("option", { value: String(j) }, f.name === "<module>" ? "module level" : f.name + " (line " + f.line + ")")));
    const firstFn = current.functions.findIndex((f) => f.name !== "<module>");
    fnSel.value = String(Math.max(0, firstFn));
    selectFunction(Math.max(0, firstFn));
    readout.textContent = "Hover a name in the source.";
  }

  function renderSource() {
    const lines = current.source.replace(/\n$/, "").split("\n");
    const byLine = new Map();
    for (const h of current.hovers) {
      if (h.line !== h.end_line) continue;
      if (!byLine.has(h.line)) byLine.set(h.line, []);
      byLine.get(h.line).push(h);
    }
    const errs = new Map();
    for (const d of current.diagnostics) if (d.severity === "error") {
      if (!errs.has(d.line)) errs.set(d.line, []);
      errs.get(d.line).push(d);
    }
    code.replaceChildren();
    lines.forEach((text, idx) => {
      const n = idx + 1;
      const row = el("div", { class: "line", "data-line": String(n) });
      row.append(el("span", { class: "ln", "aria-hidden": "true" }, String(n)));
      const body = el("span", { class: "text" });
      const hs = (byLine.get(n) || []).slice().sort((a, b) => a.column - b.column);
      const lineErrs = errs.get(n) || [];
      let col = 1;
      const plain = (from, to) => {
        if (to <= from) return;
        const s = el("span", {}, text.slice(from - 1, to - 1));
        if (lineErrs.some((d) => d.column < to && (d.end_line > n || d.end_column > from))) {
          s.className = "err";
          s.title = lineErrs.map((d) => d.message).join("\n");
        }
        body.append(s);
      };
      for (const h of hs) {
        if (h.column < col) continue;
        plain(col, h.column);
        const label = h.name + ": " + h.type + " (line " + n + ")";
        const hit = lineErrs.some((d) => d.column < h.end_column && (d.end_line > n || d.end_column > h.column));
        const b = el("button", { type: "button", class: hit ? "tok err" : "tok", "aria-label": label, "data-type": h.type }, text.slice(h.column - 1, h.end_column - 1));
        b.addEventListener("mouseenter", () => show(b, h, n));
        b.addEventListener("focus", () => show(b, h, n));
        b.addEventListener("click", () => show(b, h, n));
        body.append(b);
        col = h.end_column;
      }
      plain(col, text.length + 1);
      row.append(body);
      code.append(row);
    });
  }

  function show(button, h, line) {
    for (const t of code.querySelectorAll(".tok.on")) t.classList.remove("on");
    button.classList.add("on");
    readout.textContent = h.name + ": " + h.type + "   (line " + line + ", column " + h.column + ")";
  }

  function renderDiagnostics() {
    const ul = $("diagnostics");
    ul.replaceChildren();
    if (!current.diagnostics.length) ul.append(el("li", { class: "diag note" }, "No diagnostics."));
    for (const d of current.diagnostics) {
      const li = el("li", { class: "diag " + (d.severity === "note" ? "note" : "error") });
      li.append(el("span", { class: "where" }, d.line + ":" + d.column + " " + d.severity + (d.severity === "error" ? " [" + d.code + "]" : "")));
      li.append(document.createTextNode(" " + d.message));
      if (d.suggestion) li.append(el("span", { class: "suggest" }, d.suggestion));
      li.addEventListener("click", () => highlightLines([d.line, d.end_line]));
      ul.append(li);
    }
  }

  function selectFunction(j) {
    fn = current.functions[j];
    const blocks = fn.blocks.filter((b) => b.state !== null || b.items.length);
    const key = (b) => (b.id === fn.entry ? -1 : b.lines ? b.lines[0] : 1e9 + b.id);
    order = blocks.slice().sort((a, b) => key(a) - key(b) || a.id - b.id);
    blockIndex = 0;
    renderBlock();
  }

  function step(d) {
    if (!order.length) return;
    blockIndex = (blockIndex + d + order.length) % order.length;
    renderBlock();
  }

  function highlightLines(range) {
    for (const r of code.querySelectorAll(".line.active")) r.classList.remove("active");
    if (!range) return;
    for (let n = range[0]; n <= range[1]; n++) {
      const r = code.querySelector('.line[data-line="' + n + '"]');
      if (r) r.classList.add("active");
    }
  }

  function renderBlock() {
    const b = order[blockIndex];
    if (!b) return;
    $("block-title").textContent = "Block " + (blockIndex + 1) + " of " + order.length + ": " + b.label + (b.state === null ? " (unreachable)" : "");
    const items = $("block-items");
    items.replaceChildren();
    if (!b.items.length) items.append(el("li", {}, "(no statements)"));
    for (const it of b.items) items.append(el("li", { class: "mono" }, (it.line ? it.line + ": " : "") + it.text));
    const rows = $("state-rows");
    rows.replaceChildren();
    const st = b.state || {};
    const names = Object.keys(st);
    if (!names.length) {
      const tr = el("tr");
      tr.append(el("td", { colspan: "2" }, b.state === null ? "never reached" : "no variables yet"));
      rows.append(tr);
    }
    for (const k of names) {
      const tr = el("tr");
      tr.append(el("td", {}, k), el("td", {}, st[k]));
      rows.append(tr);
    }
    const edges = $("edges");
    edges.replaceChildren();
    const outs = fn.edges.filter((e) => e.from === b.id);
    if (!outs.length) edges.append(el("li", {}, "(none)"));
    for (const e of outs) {
      const target = fn.blocks.find((x) => x.id === e.to);
      let text = "to " + (target ? target.label : e.to);
      if (e.cond) text = "when " + (e.positive ? "" : "not ") + "(" + e.cond + ") " + text;
      else if (e.kind !== "normal") text = e.kind + " " + text;
      if (e.state) {
        const changed = Object.keys(e.state).filter((k) => st[k] !== e.state[k]);
        if (changed.length) text += ": " + changed.map((k) => k + " becomes " + e.state[k]).join(", ");
      } else if (e.cond) text += ": impossible";
      edges.append(el("li", {}, text));
    }
    highlightLines(b.lines);
    drawCfg();
  }

  function drawCfg() {
    const canvas = $("cfg-canvas");
    const ctx = canvas.getContext("2d");
    const n = order.length, rowH = 34, w = 320;
    const h = Math.max(120, n * rowH + 20);
    canvas.height = h;
    canvas.width = w;
    ctx.clearRect(0, 0, w, h);
    const pos = new Map();
    order.forEach((b, i) => pos.set(b.id, { x: 40 + (i % 2) * 120, y: 10 + i * rowH }));
    ctx.lineWidth = 1.2;
    for (const e of fn.edges) {
      const a = pos.get(e.from), c = pos.get(e.to);
      if (!a || !c) continue;
      ctx.strokeStyle = e.kind === "false" ? "#a5432c" : e.kind === "true" ? "#3f6b4f" : "#8a8273";
      ctx.beginPath();
      ctx.moveTo(a.x + 70, a.y + 22);
      const back = c.y <= a.y;
      if (back) ctx.bezierCurveTo(a.x + 200, a.y + 22, c.x + 200, c.y, c.x + 70, c.y);
      else ctx.lineTo(c.x + 70, c.y);
      ctx.stroke();
    }
    order.forEach((b, i) => {
      const p = pos.get(b.id);
      const active = i === blockIndex;
      ctx.fillStyle = b.state === null ? "#efeadf" : active ? "#b9ad95" : "#d9d0bd";
      ctx.fillRect(p.x, p.y, i % 2 ? 110 : 140, 22);
      ctx.strokeStyle = active ? "#26292e" : "#8a8273";
      ctx.strokeRect(p.x + 0.5, p.y + 0.5, (i % 2 ? 110 : 140) - 1, 21);
      ctx.fillStyle = "#26292e";
      ctx.font = "11px Menlo, Consolas, monospace";
      ctx.fillText(String(i + 1) + " " + b.label.slice(0, 15), p.x + 5, p.y + 15);
    });
  }

  if (gallery.length) load(0);
})();
