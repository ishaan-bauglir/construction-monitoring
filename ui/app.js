/* Site Progress UI - vanilla JS, reads data.json written by scripts/progress_counts.py */
"use strict";
let DATA = null, sel = 0;
const SHOW = ["columns", "walls", "floors"];
let layer = { original: false, annotated: true, boxes: false, masks: true };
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

async function checkHealth() {
  try {
    const r = await api("/api/health");
    const el = $("engineBadge");
    const bn = $("engineBanner");
    if (r.status === 200 && r.body && r.body.ok) {
      el.textContent = "Engine ready (" + (r.body.device || "cpu") + ")";
      el.className = "mode";
      if (bn) bn.classList.add("hidden");
    } else {
      el.textContent = "Engine blocked";
      el.className = "mode error";
      if (bn) {
        bn.textContent = (r.body && r.body.hint) || "Detection engine unavailable.";
        bn.classList.remove("hidden");
      }
    }
  } catch (e) {
    const el = $("engineBadge");
    el.textContent = "Engine unreachable";
    el.className = "mode error";
  }
}

async function loadPending() {
  const url = ACTIVE_PROJECT_ID ? `/api/projects/${ACTIVE_PROJECT_ID}/pending?refresh=1` : "/api/pending?refresh=1";
  const r = await api(url);
  if (r.status !== 200) return;
  window.PENDING = (r.body && r.body.items) || r.body || [];
  renderRail();
}

function pollJob() {
  if (POLL) clearInterval(POLL);
  POLL = setInterval(async () => {
    const r = await api("/api/job?refresh=1");
    if (r.status !== 200) return;
    const j = r.body || {};
    if (j.state === "running" || j.state === "queued") {
      $("jobBar").classList.remove("hidden");
      $("jobText").textContent = j.stage || (j.current ? "Analyzing " + j.current : "Queued…");
      if (j.total && j.done != null) {
        $("jobFill").style.width = Math.max(5, Math.round((j.done / j.total) * 100)) + "%";
      }
      window.__jobItems = j.items || {};
      renderRail();
    } else {
      $("jobBar").classList.add("hidden");
      const ab = $("analyzeBtn");
      if (ab) { ab.disabled = false; ab.textContent = "Run Detection"; }
      $("cancelBtn")?.classList.add("hidden");
      if (j.state === "completed" || j.state === "done" || j.state === "idle") {
        clearInterval(POLL);
        POLL = null;
        refreshData();
        loadPending();
      }
    }
  }, 2000);
}

async function refreshData() {
  try {
    const url = ACTIVE_PROJECT_ID ? `/api/projects/${ACTIVE_PROJECT_ID}` : "data.json";
    const r = await api(url, { cache: "no-store" });
    if (r.status !== 200 && r.status !== 404) throw new Error("Results could not be loaded.");
    const previous = DATA?.captures?.[sel]?.stem;
    DATA = r.status === 404 ? { captures: [], groups: [], group_meta: {}, mode: "relative" } : r.body;
    if (!Array.isArray(DATA.captures)) DATA.captures = [];
    const index = DATA.captures.findIndex(c => c.stem === previous);
    sel = index >= 0 ? index : Math.max(0, DATA.captures.length - 1);
    $("modeBadge").textContent = DATA.mode === "plan"
      ? "Detected counts vs expected totals" : "Relative counts · not completion %";
    renderRail(); renderAll();
  } catch (e) { toast(e.message); }
}

function renderRail() {
  const list = $("captureList");
  list.innerHTML = "";
  const staged = PENDING.filter(p => !p.analyzed);
  $("pendCount").textContent = staged.length ? `· ${staged.length} staged` : "";
  staged.forEach(p => list.appendChild(pendRow(p)));
  (DATA?.captures || []).forEach((c, i) => {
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
  ["original", "annotated", "boxes", "masks"].forEach(k => {
    const lab = document.createElement("label");
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = layer[k];
    cb.onchange = () => { layer[k] = cb.checked; drawViewer(); };
    lab.appendChild(cb);
    lab.appendChild(document.createTextNode(" " + k[0].toUpperCase() + k.slice(1)));
    lb.appendChild(lab);
  });
  $("alpha").oninput = e => { $("alphaVal").textContent = e.target.value + "%"; drawViewer(); };

  // Krug: Synchronize top quick toggle pill buttons on viewer
  const vt = $("viewerQuickToggles");
  if (vt) {
    vt.innerHTML = "";
    ["original", "annotated", "boxes", "masks"].forEach(k => {
      const b = document.createElement("button");
      b.className = "ghost-sm" + (layer[k] ? " active-layer-btn" : "");
      b.style.cssText = "padding:3px 8px;font-size:11px;margin-left:4px;" + (layer[k] ? "background:var(--amber);color:#0b0f15;font-weight:700;" : "");
      b.textContent = k[0].toUpperCase() + k.slice(1);
      b.onclick = () => {
        layer[k] = !layer[k];
        renderRail();
        drawViewer();
      };
      vt.appendChild(b);
    });
  }
}

function renderAll() {
  const cap = DATA.captures[sel];
  if (!cap) {
    // Empty project: clear every panel and show a friendly onboarding state
    $("cards").innerHTML = "";
    $("legend").innerHTML = "";
    $("deltaTable").querySelector("tbody").innerHTML = "";
    $("chartCounts").innerHTML = "";
    $("chartPct").innerHTML = "";
    document.querySelectorAll(".slegend").forEach(el => el.remove());
    drawTimeline();
    const v = $("viewer");
    if (v) {
      v.style.aspectRatio = "";
      v.innerHTML = `<div class="empty-state" style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;height:100%;min-height:220px;color:var(--muted)">
        <div style="font-size:34px">🏗️</div>
        <div style="font-weight:600">No captures in this job site yet</div>
        <div style="font-size:13px">Drop site photos in the upload area, then run detection.</div>
      </div>`;
    }
    const h = $("viewerHeading");
    if (h) h.textContent = "Inspect Capture";
    return;
  }
  renderCards(cap); drawViewer(); drawLegend(cap); drawTable(cap);
  drawCountsChart(); drawPctChart(); drawTimeline();
}


function renderCards(cap) {
  const box = $("cards");
  box.innerHTML = "";
  const groupIcons = {
    columns: "🏛️",
    walls: "🧱",
    floors: "📐",
    levels: "🏢",
    total: "⚡"
  };
  const card = (label, n, d, pct, color, icon) => `
    <div class="card" style="border-left-color:${color || "var(--accent)"}">
      <div style="display:flex;justify-content:space-between;align-items:flex-start">
        <div class="n">${n}</div>
        <span style="font-size:18px;opacity:0.85">${icon || "📦"}</span>
      </div>
      <div class="l">${label}</div>
      <div class="card-footer">
        <div>${fmtDelta(d)}</div>
        <div class="p">${pct}</div>
      </div>
    </div>`;
  SHOW.filter(g => DATA.groups.includes(g)).forEach(g => {
    const n = cap.by_group[g] || 0;
    const p = pctOf(cap, g);
    box.innerHTML += card(
      `${DATA.group_meta[g].label} <span style="color:var(--muted)">${p.tag === "plan" ? "(plan)" : "(rel)"}</span>`,
      n, cap.delta[g], `${p.v}%`, DATA.group_meta[g].color, groupIcons[g]);
  });
  box.innerHTML += card("Vertical Levels", cap.levels, cap.delta_levels, "bands", "#64748b", groupIcons.levels);
  const prev = sel > 0 ? DATA.captures[sel - 1].n_detections : null;
  const tot = prev === null ? "baseline"
    : `${cap.n_detections >= prev ? "+" : ""}${cap.n_detections - prev} vs prev`;
  box.innerHTML += card("Total Elements", cap.n_detections, cap.delta_total, tot, "var(--accent)", groupIcons.total);
}

function drawViewer() {
  if (!DATA?.captures?.length || !DATA.captures[sel]) return;
  const cap = DATA.captures[sel];
  const v = $("viewer");
  v.innerHTML = "";
  
  const heading = $("viewerHeading");
  if (heading) {
    heading.textContent = `${cap.label || "Capture"} — ${cap.date || ""} (${cap.n_detections} elements)`;
  }

  const mk = (src, on, op) => {
    const img = document.createElement("img");
    img.className = "layer" + (on ? " on" : "");
    img.src = src;
    if (op !== undefined) img.style.opacity = op;
    v.appendChild(img);
  };
  if (cap.files.original) mk(cap.files.original, layer.original);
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
  $("cancelBtn").onclick = async () => {
    await api("/api/cancel", { method: "POST" });
    $("cancelBtn").classList.add("hidden");
    toast("Analysis cancelled.");
  };
}

async function startAnalyze() {
  const mode = document.querySelector('input[name="amode"]:checked')?.value || "thorough";
  const btn = $("analyzeBtn");
  const cancelBtn = $("cancelBtn");
  btn.disabled = true;
  btn.textContent = "Running...";
  cancelBtn.classList.remove("hidden");

  try {
    const res = await api((ACTIVE_PROJECT_ID ? `/api/projects/${ACTIVE_PROJECT_ID}` : "") + "/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode })
    });

    if (res.status === 200) {
      toast("Analysis pipeline started (" + mode + " mode)...");
      pollJob();
    } else {
      const err = (res.body && res.body.error) || ("HTTP " + res.status);
      const hint = (res.body && res.body.hint) ? `\n${res.body.hint}` : "";
      alert("Cannot start analysis: " + err + hint);
      btn.disabled = false;
      btn.textContent = "Run Detection";
      cancelBtn.classList.add("hidden");
    }
  } catch (err) {
    alert("Network error starting analysis: " + err.message);
    btn.disabled = false;
    btn.textContent = "Run Detection";
    cancelBtn.classList.add("hidden");
  }
}


async function sendFiles(fs) {
  const base = ACTIVE_PROJECT_ID ? `/api/projects/${ACTIVE_PROJECT_ID}` : "";
  for (const f of fs) {
    const url = base + "/api/upload?name=" + encodeURIComponent(f.name);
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
  img.src = p.src === "uploads"
    ? (ACTIVE_PROJECT_ID
        ? `/projects/${ACTIVE_PROJECT_ID}/uploads/${p.stem}${p.ext}`
        : `../uploads/${p.stem}${p.ext}`)
    : `../sample_images/${p.stem}${p.ext}`;
  d.querySelectorAll("input").forEach(inp => {
    inp.onchange = async () => {
      const v_date = d.querySelector('[data-k=date]').value.trim();
      const v_label = d.querySelector('[data-k=label]').value.trim();
      const patch = {};
      if (v_date) patch.date = v_date;
      if (v_label) patch.label = v_label;
      if (Object.keys(patch).length) {
        await api(`/api/captures/${encodeURIComponent(p.stem)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch)
        });
      }
      await loadPending();
    };
  });
  return d;
}

function toast(msg) {
  $("jobText").textContent = msg;
  $("jobBar").classList.remove("hidden");
}

/* ---------------- Home / Projects Portal (Tidwell & Cooper) ---------------- */

let ACTIVE_PROJECT_ID = null;

async function loadProjects() {
  const r = await api("/api/projects");
  const list = (r.status === 200 && r.body && r.body.projects) || [];
  renderProjectsGrid(list);
  renderHomeGrid(list);
}

function renderProjectsGrid(projects) {
  const grid = $("projectsGrid");
  if (!grid) return;
  grid.innerHTML = "";

  // Always include the default legacy/root site if none or alongside
  const all = [
    {
      id: "root",
      name: "construction-monitoring (Main)",
      images: DATA?.captures?.length || 0,
      analyzed: DATA?.captures?.length || 0,
      created: "Default site",
      last_modified: DATA?.captures?.[0]?.date || "Active"
    },
    ...projects
  ];

  const siteIcons = ["🏗️", "🏢", "🏛️", "🔨", "📐", "🧱"];

  all.forEach((p, idx) => {
    const card = document.createElement("div");
    const isActive = (ACTIVE_PROJECT_ID === null && p.id === "root") || ACTIVE_PROJECT_ID === p.id;
    card.className = "project-card" + (isActive ? " active-site" : "");
    const icon = siteIcons[idx % siteIcons.length];

    // Build title element separately for event handling and optimistic rename
    const titleHTML = `<h4 class="editable-title" contenteditable="true" data-id="${p.id}">${esc(p.name)}</h4>`;
    card.innerHTML = `
      <div>
        <div class="project-card-header">
          <div class="site-icon-avatar">${icon}</div>
          <div class="project-card-meta">
            ${titleHTML}
            <p>${p.created ? `Created ${esc(p.created)}` : "Active job site"}</p>
          </div>
        </div>
      </div>
      <div class="project-card-footer">
        <span>📸 ${p.analyzed ?? 0} captures analyzed</span>
        ${isActive ? '<span class="active-pill">Current</span>' : ''}
      </div>
    `;

    // Prevent click on title from selecting the project
    const titleNode = card.querySelector('.editable-title');
    if (titleNode) {
      titleNode.addEventListener('click', e => e.stopPropagation());
      titleNode.addEventListener('blur', async e => {
        const newName = e.target.textContent.trim();
        const id = e.target.dataset.id;
        if (!newName) {
          e.target.textContent = esc(p.name);
          return;
        }
        const original = p.name;
        p.name = newName; // optimistic UI
        const resp = await api(`/api/project/${id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: newName })
        });
        if (resp.status !== 200) {
          // revert on failure
          p.name = original;
          e.target.textContent = esc(original);
          alert('Failed to rename project');
        }
      });
    }

    // Click on card selects project unless click originated from title
    card.addEventListener('click', e => {
      if (e.target.closest('.editable-title')) return;
      selectProject(p);
    });
    grid.appendChild(card);
  });
}

function renderHomeGrid(projects) {
  const grid = $("homeProjectsGrid");
  if (!grid) return;
  grid.innerHTML = "";

  const all = [
    {
      id: "root",
      name: "construction-monitoring (Main)",
      images: DATA?.captures?.length || 0,
      analyzed: DATA?.captures?.length || 0,
      created: "Default site",
      last_modified: DATA?.captures?.[0]?.date || "Active"
    },
    ...projects
  ];

  const countEl = $("homeProjectCount");
  if (countEl) countEl.textContent = all.length;

  const siteIcons = ["🏗️", "🏢", "🏛️", "🔨", "📐", "🧱"];

  all.forEach((p, idx) => {
    const card = document.createElement("div");
    const isActive = (ACTIVE_PROJECT_ID === null && p.id === "root") || ACTIVE_PROJECT_ID === p.id;
    card.className = "project-card" + (isActive ? " active-site" : "");
    const icon = siteIcons[idx % siteIcons.length];

    const titleHTML = `<h4 class="editable-title" contenteditable="true" data-id="${p.id}">${esc(p.name)}</h4>`;

    card.innerHTML = `
      <div>
        <div class="project-card-header">
          <div class="site-icon-avatar">${icon}</div>
          <div class="project-card-meta">
            ${titleHTML}
            <p>${p.created ? `Created ${esc(p.created)}` : "Active job site"}</p>
          </div>
        </div>
      </div>
      <div class="project-card-footer">
        <span>📸 ${p.analyzed ?? 0} captures analyzed</span>
        ${isActive ? '<span class="active-pill">Current</span>' : ''}
      </div>
    `;

    const titleNode = card.querySelector('.editable-title');
    if (titleNode) {
      titleNode.addEventListener('click', e => e.stopPropagation());
      titleNode.addEventListener('blur', async e => {
        const newName = e.target.textContent.trim();
        const id = e.target.dataset.id;
        if (!newName) {
          e.target.textContent = esc(p.name);
          return;
        }
        const original = p.name;
        p.name = newName;
        const resp = await api(`/api/project/${id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: newName })
        });
        if (resp.status !== 200) {
          p.name = original;
          e.target.textContent = esc(original);
          alert('Failed to rename project');
        } else {
          loadProjects();
        }
      });
    }

    card.addEventListener('click', e => {
      if (e.target.closest('.editable-title')) return;
      selectProject(p);
      // Switch to Inspector view after selecting from Home
      const homeBtn = $("navHomeBtn");
      const inspectorBtn = $("navInspectorBtn");
      const homeView = $("homeView");
      const inspectorView = $("inspectorView");
      if (inspectorBtn && homeBtn && homeView && inspectorView) {
        inspectorBtn.classList.add("active");
        inspectorBtn.setAttribute("aria-selected", "true");
        homeBtn.classList.remove("active");
        homeBtn.setAttribute("aria-selected", "false");
        inspectorView.classList.remove("hidden");
        homeView.classList.add("hidden");
      }
    });
    grid.appendChild(card);
  });
}

function wireHomePage() {
  const newBtn = $("homeNewProjectBtn");
  const panel = $("homeNewProjectPanel");
  const form = $("homeNewProjectForm");
  const cancelBtn = $("homeCancelNewProject");

  if (newBtn && panel) {
    newBtn.onclick = () => {
      panel.classList.toggle("hidden");
      if (!panel.classList.contains("hidden")) {
        $("homeProjName")?.focus();
      }
    };
  }

  if (cancelBtn && panel) {
    cancelBtn.onclick = () => panel.classList.add("hidden");
  }

  if (form) {
    form.onsubmit = async e => {
      e.preventDefault();
      const name = $("homeProjName").value.trim();
      const desc = $("homeProjDesc").value.trim();
      if (!name) return;

      // Optimistic placeholder
      const grid = $("homeProjectsGrid");
      const placeholder = document.createElement("div");
      placeholder.className = "project-card placeholder-card";
      placeholder.innerHTML = `
        <div>
          <div class="project-card-header">
            <div class="site-icon-avatar">🚧</div>
            <div class="project-card-meta">
              <h4>${esc(name)}</h4>
              <p>Creating workspace…</p>
            </div>
          </div>
        </div>
        <div class="project-card-footer">
          <span>Setting up…</span>
        </div>
      `;
      if (grid) grid.appendChild(placeholder);

      const r = await api("/api/project", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description: desc })
      });

      if (r.status === 200 && r.body && r.body.id) {
        form.reset();
        panel.classList.add("hidden");
        await loadProjects();
        selectProject(r.body);
        // Switch to Inspector view
        const homeBtn = $("navHomeBtn");
        const inspectorBtn = $("navInspectorBtn");
        const homeView = $("homeView");
        const inspectorView = $("inspectorView");
        if (inspectorBtn && homeBtn && homeView && inspectorView) {
          inspectorBtn.classList.add("active");
          inspectorBtn.setAttribute("aria-selected", "true");
          homeBtn.classList.remove("active");
          homeBtn.setAttribute("aria-selected", "false");
          inspectorView.classList.remove("hidden");
          homeView.classList.add("hidden");
        }
      } else {
        placeholder.remove();
        alert("Failed to create new job site: " + ((r.body && r.body.error) || r.status));
      }
    };
  }
}

function initNav() {
  const homeBtn = $("navHomeBtn");
  const inspectorBtn = $("navInspectorBtn");
  const homeView = $("homeView");
  const inspectorView = $("inspectorView");

  function setActive(tab) {
    if (tab === "home") {
      homeBtn?.classList.add("active");
      homeBtn?.setAttribute("aria-selected", "true");
      inspectorBtn?.classList.remove("active");
      inspectorBtn?.setAttribute("aria-selected", "false");
      homeView?.classList.remove("hidden");
      inspectorView?.classList.add("hidden");
    } else {
      inspectorBtn?.classList.add("active");
      inspectorBtn?.setAttribute("aria-selected", "true");
      homeBtn?.classList.remove("active");
      homeBtn?.setAttribute("aria-selected", "false");
      inspectorView?.classList.remove("hidden");
      homeView?.classList.add("hidden");
    }
  }

  homeBtn?.addEventListener("click", () => setActive("home"));
  inspectorBtn?.addEventListener("click", () => setActive("inspector"));
}


function selectProject(p) {
  ACTIVE_PROJECT_ID = p.id === "root" ? null : p.id;
  const labelEl = $("currentProjectLabel");
  if (labelEl) labelEl.textContent = p.name;
  closeProjectsModal();
  refreshData();
  loadPending();
}

function openProjectsModal() {
  $("projectsModal").classList.remove("hidden");
  loadProjects();
}

function closeProjectsModal() {
  $("projectsModal").classList.add("hidden");
  $("newProjectForm").classList.add("hidden");
}

function wireProjectsPortal() {
  const btn = $("projectSelectorBtn");
  if (btn) btn.onclick = openProjectsModal;

  const closeBtn = $("closeProjectsModal");
  if (closeBtn) closeBtn.onclick = closeProjectsModal;

  const modal = $("projectsModal");
  if (modal) {
    modal.onclick = e => {
      if (e.target === modal) closeProjectsModal();
    };
  }

  const newBtn = $("newProjectBtn");
  const form = $("newProjectForm");
  const cancelBtn = $("cancelNewProject");

  if (newBtn && form) {
    newBtn.onclick = () => {
      form.classList.toggle("hidden");
      if (!form.classList.contains("hidden")) {
        $("projNameInput")?.focus();
      }
    };
  }
  if (cancelBtn && form) {
    cancelBtn.onclick = () => form.classList.add("hidden");
  }

  if (form) {
    form.onsubmit = async e => {
      e.preventDefault();
      const name = $("projNameInput").value.trim();
      const desc = $("projDescInput").value.trim();
      if (!name) return;
      const r = await api("/api/project", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description: desc })
      });
      if (r.status === 200 && r.body && r.body.id) {
        form.reset();
        form.classList.add("hidden");
        await loadProjects();
        selectProject(r.body);
      } else {
        alert("Failed to create new job site: " + ((r.body && r.body.error) || r.status));
      }
    };
  }
}

async function boot() {
  wireUpload();
  wireProjectsPortal();
  wireHomePage();
  initNav();
  await Promise.allSettled([refreshData(), checkHealth(), loadPending(), loadProjects()]);
  pollJob();
}

document.addEventListener("DOMContentLoaded", boot);
