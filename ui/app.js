/* Site Progress UI - vanilla JS, reads data.json written by scripts/progress_counts.py */
"use strict";
let DATA = null, sel = 0;
const SHOW = ["columns", "walls", "floors"];
let layer = { annotated: true, boxes: false, masks: true };
const $ = id => document.getElementById(id);

function fmtDelta(d) {
  if (d === null || d === undefined) return '<span class="d flat">—</span>';
  if (d > 0) return `<span class="d up">+${d}</span>`;
  if (d < 0) return `<span class="d down">${d}</span>`;
  return '<span class="d flat">±0</span>';
}
function pctOf(cap, g) {
  if (DATA.mode === "plan" && cap.pct_plan[g] !== null && cap.pct_plan[g] !== undefined)
    return { v: cap.pct_plan[g], tag: "plan" };
  return { v: cap.pct_relative[g], tag: "rel" };
}
function esc(s) { return String(s).replace(/[&<>"]/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[m])); }

let PENDING = [];
let HEALTH = null;
let POLL = null;

async function api(path, opts) {
  const r = await fetch(path, opts);
  const t = await r.text();
  try { return { status: r.status, body: JSON.parse(t) }; }
  catch (e) { return { status: r.status, body: { error: t.slice(0, 200) } }; }
}

async function boot() {
  const res = await fetch("data.json");
  DATA = await res.json();
  sel = DATA.captures.length - 1;
  $("modeBadge").textContent = DATA.mode === "plan"
    ? "% vs plan (expected totals)" : "% vs best-observed capture";
  renderRail(); renderAll();
  wireUpload(); checkHealth(); loadPending();
}

function renderRail() {
  const list = $("captureList");
  list.innerHTML = "";
  const staged = PENDING.filter(p => !p.analyzed);
  $("pendCount").textContent = staged.length ? `· ${staged.length} staged` : "";
  staged.forEach(p => list.appendChild(pendRow(p)));
  DATA.captures.forEach((c, i) => {
    const d = document.createElement("div");
    d.className = "cap" + (i === sel ? " active" : "");
    const tot = i === 0 ? "baseline"
      : ((c.delta_total >= 0 ? "+" : "") + (c.delta_total ?? 0) + " vs prev");
    d.innerHTML = `<div class="body"><div class="t">${esc(c.label)}</div>
      <div class="s">${esc(c.date)} · ${c.n_detections} elements · ${c.levels} levels</div>
      <span class="b">${tot}</span></div>`;
    d.onclick = () => { sel = i; renderRail(); renderAll(); };
    list.appendChild(d);
  });
  const lb = $("layerBox");
  lb.innerHTML = "";
  ["annotated", "boxes", "masks"].forEach(k => {
    const lab = document.createElement("label");
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = layer[k];
    cb.onchange = () => { layer[k] = cb.checked; drawViewer(); };
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(" " + k[0].toUpperCase() + k.slice(1)));
    lb.appendChild(lab);
  });
  $("alpha").oninput = e => { $("alphaVal").textContent = e.target.value + "%"; drawViewer(); };
}

function renderAll() {
  const cap = DATA.captures[sel];
  renderCards(cap); drawViewer(); drawLegend(cap); drawTable(cap);
  drawCountsChart(); drawPctChart(); drawTimeline();
}


function renderCards(cap) {
  const box = $("cards");
  box.innerHTML = "";
  const card = (label, n, d, pct, color) => `
    <div class="card" style="border-left-color:${color || "var(--accent)"}">
      <div class="n">${n}</div><div class="l">${label}</div>
      <div>${fmtDelta(d)}</div><div class="p">${pct}</div>
    </div>`;
  SHOW.filter(g => DATA.groups.includes(g)).forEach(g => {
    const n = cap.by_group[g] || 0;
    const p = pctOf(cap, g);
    box.innerHTML += card(
      `${DATA.group_meta[g].label} <span style="color:var(--muted)">${p.tag === "plan" ? "(plan %)" : "(rel %)"}</span>`,
      n, cap.delta[g], `${p.v}%`, DATA.group_meta[g].color);
  });
  box.innerHTML += card("Levels (floors)", cap.levels, cap.delta_levels, "vertical bands", null);
  const prev = sel > 0 ? DATA.captures[sel - 1].n_detections : null;
  const tot = prev === null ? "baseline"
    : `${cap.n_detections >= prev ? "+" : ""}${cap.n_detections - prev} vs prev`;
  box.innerHTML += card("Total elements", cap.n_detections, cap.delta_total, tot, null);
}

function drawViewer() {
  const cap = DATA.captures[sel];
  const v = $("viewer");
  v.innerHTML = "";
  const mk = (src, on, op) => {
    const img = document.createElement("img");
    img.className = "layer" + (on ? " on" : "");
    img.src = src;
    if (op !== undefined) img.style.opacity = op;
    v.appendChild(img);
  };
  mk(cap.files.annotated, layer.annotated);
  mk(cap.files.boxes, layer.boxes);
  mk(cap.files.masks, layer.masks, document.getElementById("alpha").value / 100);
  if (cap.width && cap.height) v.style.aspectRatio = `${cap.width} / ${cap.height}`;
}

function colorFor(cls) {
  return (DATA.group_meta[mapGroup(cls)] || {}).color || "#8b949e";
}
function mapGroup(cls) {
  const low = String(cls).toLowerCase();
  if (DATA.groups.includes(low)) return low;
  const t = { "concrete wall": "walls", "masonry wall": "walls", "precast panel": "walls",
    "beam": "frame", "column": "columns", "wall": "walls", "slab": "floors",
    "formwork": "temporary", "shoring props": "temporary", "rebar": "temporary",
    "curing sheet": "temporary", "scaffolding": "temporary" };
  return t[low] || low;
}
function drawLegend(cap) {
  $("legend").innerHTML = Object.entries(cap.by_class)
    .map(([c, n]) => `<span><span class="sw" style="background:${colorFor(c)}"></span> ${esc(c)} ×${n}</span>`)
    .join("");
}

function drawTable(cap) {
  const prev = sel > 0 ? DATA.captures[sel - 1] : null;
  $("thPrev").textContent = prev ? `Prev (${prev.label})` : "Prev";
  $("thCur").textContent = `Current (${cap.label})`;
  const tb = $("deltaTable").querySelector("tbody");
  tb.innerHTML = "";
  DATA.groups.forEach(g => {
    const n = cap.by_group[g] || 0;
    const p = pctOf(cap, g);
    const tr = document.createElement("tr");
    tr.innerHTML = `<td><span class="sw" style="background:${DATA.group_meta[g].color}"></span> ` +
      `${esc(DATA.group_meta[g].label)}</td>` +
      `<td>${prev ? (prev.by_group[g] || 0) : "—"}</td><td><b>${n}</b></td>` +
      `<td>${fmtDelta(cap.delta[g])}</td><td>${p.v}% <span style="color:var(--muted)">${p.tag}</span></td>`;
    tb.appendChild(tr);
  });
}


function lineChart(svgId, series, fmt) {
  const svg = $(svgId);
  const W = 640, H = 240, L = 38, R = 8, T = 10, B = 30;
  const all = series.flatMap(s => s.vals);
  const max = Math.max(1, ...all);
  const n = DATA.captures.length;
  const x = i => L + (W - L - R) * (n === 1 ? 0.5 : i / (n - 1));
  const y = v => H - B - (H - T - B) * (v / max);
  let s = "";
  for (let g = 0; g <= 4; g++) {
    const v = max * g / 4, yy = y(v).toFixed(1);
    s += `<line x1="${L}" y1="${yy}" x2="${W - R}" y2="${yy}" stroke="#2a3342"/>` +
         `<text x="${L - 4}" y="${(+yy + 4).toFixed(1)}" fill="#8b949e" font-size="10" text-anchor="end">${fmt(v)}</text>`;
  }
  DATA.captures.forEach((c, i) => {
    s += `<text x="${x(i).toFixed(1)}" y="${H - 8}" fill="#8b949e" font-size="10" text-anchor="middle">${esc(c.label)}</text>`;
  });
  series.forEach(sr => {
    s += `<polyline points="${sr.vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}" ` +
         `fill="none" stroke="${sr.color}" stroke-width="2"/>`;
    sr.vals.forEach((v, i) => {
      s += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3.5" fill="${sr.color}">` +
           `<title>${esc(sr.name)} · ${esc(DATA.captures[i].label)}: ${fmt(v)}</title></circle>`;
    });
  });
  svg.innerHTML = s;
  svg.parentElement.querySelector(".slegend")?.remove();
  const div = document.createElement("div");
  div.className = "slegend"; div.style.cssText = "font-size:12px;color:var(--muted);margin-top:4px";
  div.innerHTML = series.map(sr => `<span style="color:${sr.color}">■</span> ${esc(sr.name)}`).join("  ");
  svg.parentElement.appendChild(div);
}
function drawCountsChart() {
  const series = SHOW.filter(g => DATA.groups.includes(g)).map(g => ({
    name: DATA.group_meta[g].label, color: DATA.group_meta[g].color,
    vals: DATA.captures.map(c => c.by_group[g] || 0),
  }));
  series.push({ name: "Levels", color: "#8b949e", vals: DATA.captures.map(c => c.levels) });
  lineChart("chartCounts", series, v => Math.round(v));
}
function drawPctChart() {
  const series = SHOW.filter(g => DATA.groups.includes(g)).map(g => ({
    name: DATA.group_meta[g].label, color: DATA.group_meta[g].color,
    vals: DATA.captures.map(c => pctOf(c, g).v),
  }));
  lineChart("chartPct", series, v => Math.round(v) + "%");
}
function pctAvg(c) {
  const gs = SHOW.filter(g => DATA.groups.includes(g));
  if (!gs.length) return 0;
  return Math.round(gs.reduce((a, g) => a + pctOf(c, g).v, 0) / gs.length);
}
function drawTimeline() {
  const t = $("timeline");
  t.innerHTML = "";
  DATA.captures.forEach((c, i) => {
    const tot = SHOW.filter(g => DATA.groups.includes(g))
      .reduce((a, g) => a + (c.by_group[g] || 0), 0);
    const d = document.createElement("div");
    d.className = "tdot" + (i === sel ? " active" : "");
    d.innerHTML = `<div class="d1">${esc(c.date)}</div><div class="d2">${esc(c.label)} · ${tot} el</div>` +
      `<div class="bar"><i style="width:${pctAvg(c)}%"></i></div>`;
    d.onclick = () => { sel = i; renderRail(); renderAll(); };
    t.appendChild(d);
  });
}

/* ---------------- upload + analyze ---------------- */

function wireUpload() {
  const dz = $("dropZone"), fp = $("filePick");
  dz.onclick = e => { if (e.target !== fp) fp.click(); };
  fp.onchange = () => { sendFiles(fp.files); fp.value = ""; };
  ["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => {
    e.preventDefault(); dz.classList.add("over");
  }));
  ["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => {
    e.preventDefault(); dz.classList.remove("over");
  }));
  dz.addEventListener("drop", e => {
    const fs = [...(e.dataTransfer.files || [])].filter(f =>
      /^image\//.test(f.type) || /\.(jpe?g|png|webp|bmp)$/i.test(f.name));
    sendFiles(fs);
  });
  $("analyzeBtn").onclick = startAnalyze;
  $("cancelBtn").onclick = async () => { await api("/api/cancel", { method: "POST" }); };
}

async function sendFiles(fs) {
  for (const f of fs) {
    const url = "/api/upload?name=" + encodeURIComponent(f.name);
    try {
      const r = await api(url, { method: "POST", body: f });
      if (r.status !== 200) { toast(`upload failed for ${f.name}: ${(r.body || {}).error || r.status}`); }
    } catch (e) { toast(`upload failed for ${f.name}: network`); }
  }
  await loadPending();
}

function pendRow(p) {
  const d = document.createElement("div");
  d.className = "pend";
  const st = (window.__jobItems && window.__jobItems[p.stem]) || p.status;
  d.innerHTML = `<img alt=""><div class="meta"><div class="t">${esc(p.label || p.stem)}</div>
    <input data-k="date" value="${esc(p.date || "")}" placeholder="YYYY-MM-DD" title="capture date">
    <input data-k="label" value="${esc(p.label || "")}" placeholder="label" title="label"></div>
    <span class="pill ${esc(st)}">${esc(st)}</span>`;
  const img = d.querySelector("img");
  img.src = p.src === "uploads" ? `../uploads/${p.stem}${p.ext}` : `../sample_images/${p.stem}${p.ext}`;
  d.querySelectorAll("input").forEach(inp => {
    inp.onchange = async () => {
      const date = encodeURIComponent(d.querySelector('[data-k=date]').value.trim());
      const label = encodeURIComponent(d.querySelector('[data-k=label]').value.trim());
      await api(`/api/upload?name=${encodeURIComponent(p.stem + p.ext)}&date=${date}&label=${label}&meta=1`,
        { method: "POST", body: new Blob(["x"]) }).catch(() => {});
      await loadPending();
    };
  });
  return d;
}

function toast(msg) {
  $("jobText").textContent = msg;
  $("jobBar").classList.remove("hidden");
}

document.addEventListener("DOMContentLoaded", boot);
