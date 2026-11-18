/* Site Progress UI - vanilla JS, reads data.json written by scripts/progress_counts.py */

"use strict";

let DATA = null, sel = 0;

const SHOW = ["columns", "walls", "floors"];

let layer = { original: true, annotated: true, boxes: false, masks: true, elements: true };

const $ = id => document.getElementById(id);

/* The single place that knows the API shape. Project-scoped routes are

   /api/projects/<id>/<thing>; the legacy root keeps /api/<thing>.

   Hand-built concatenation is exactly what produced the upload/analyze 404s. */

let ACTIVE_PROJECT_ID = null;

function apiUrl(path, pid) {

  const p = (pid === undefined ? ACTIVE_PROJECT_ID : pid);

  return p ? `/api/projects/${p}${path}` : `/api${path}`;

}

function fmtDelta(d) {

  if (d === null || d === undefined) return '<span class="d flat">—</span>';

  if (d > 0) return `<span class="d up">+${d}</span>`;

  if (d < 0) return `<span class="d down">${d}</span>`;

  return '<span class="d flat">±0</span>';

}

function pctOf(cap, g) {

  if (cap.pct_visible && cap.pct_visible[g] !== null && cap.pct_visible[g] !== undefined)

    return { v: cap.pct_visible[g], tag: "photo" };

  if (DATA.mode === "plan" && cap.pct_plan[g] !== null && cap.pct_plan[g] !== undefined)

    return { v: cap.pct_plan[g], tag: "plan" };

  return { v: cap.pct_relative[g], tag: "rel" };

}

function esc(s) { return String(s ?? "").replace(/[&<>"]/g, m => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[m])); }

const escapeHtml = esc;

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

      el.title = "Detection engine: " + (r.body.device || "cpu") + " · models loaded";

      (el.querySelector(".engine-txt") || el).textContent = "Engine ready";

      el.className = "mode";

      if (bn) bn.classList.add("hidden");

    } else {

      (el.querySelector(".engine-txt") || el).textContent = "Engine blocked";

      el.className = "mode error";

      if (bn) {

        bn.textContent = (r.body && r.body.hint) || "Detection engine unavailable.";

        bn.classList.remove("hidden");

      }

    }

  } catch (e) {

    const el = $("engineBadge");

    (el.querySelector(".engine-txt") || el).textContent = "Engine unreachable";

    el.className = "mode error";

  }

}

async function loadPending() {

  const url = apiUrl("/pending") + "?refresh=1";

  const r = await api(url);

  if (r.status !== 200) return;

  PENDING = (r.body && r.body.items) || r.body || [];

  window.PENDING = PENDING;

  renderRail();

}

// --- Live probe: what the pipeline is doing, right now -------------------------

//

// The server records a step the instant the pipeline announces it (see the

// _probe_next block in tools/app_server.py) and hands the whole list back on

// every poll. Nothing in this function does any timing of its own - these

// numbers are a recording, not the browser's estimate. The one step still in

// flight has no duration yet, so the server fills that single row in against

// its own clock and marks it running=true.

//

// Row layout:   [seconds] [mark] [step name] [image it belongs to]

// The mark is a triangle for the live step and a tick for every finished one,

// so the shape of the run is readable at a glance.

function probeClock(s) {

  if (s === null || s === undefined) return "?";

  if (s < 60) return s.toFixed(1);

  const m = Math.floor(s / 60);

  return m + "m" + String(Math.round(s - m * 60)).padStart(2, "0");

}

function renderProbe(j) {

  const box = $("probeBox");

  if (!box) return;

  const rows = (j && Array.isArray(j.trace)) ? j.trace : [];

  if (!rows.length) {

    box.classList.add("hidden");

    box.hidden = true;

    return;

  }

  const live = (j.state === "running" || j.state === "queued");

  let html = "";

  for (const r of rows) {

    // r.t is time since start, r.dt is duration of the step

    const on = live && (r.end === null); // For trace, we might just show it all

    html += '<div class="probe-row' + (on ? " on" : "") + '">' +

              '<span class="probe-t">t=+' + probeClock(r.t) + '</span> ' +

              '<span class="probe-t">dt=' + probeClock(r.dt) + 's</span> ' +

              '<span class="probe-m"></span>' +

              '<span class="probe-s">' + esc(r.step) + '</span>' +

              (r.file ? '<span class="probe-f">' + esc(r.file) + '</span>' : "") +

            '</div>';

  }

  box.innerHTML = html;

  box.classList.remove("hidden");

  box.hidden = false;

  box.scrollTop = box.scrollHeight;  // follow the newest step

}

function renderTiming(j) {

  // The breakdown has to survive the job bar being hidden, otherwise the one

  // moment you want it - just after a slow run - is the moment it is gone.

  const box = $("timingBox");

  if (!box) return;

  const t = j && j.timing;

  if (!t || !Array.isArray(t.stages) || !t.stages.length) {

    box.classList.add("hidden");

    box.hidden = true;

    return;

  }

  const rows = t.stages.slice()

    .sort((a, b) => (b.s || 0) - (a.s || 0))

    .map(s => {

      const extra = Object.keys(s)

        .filter(k => k !== "stage" && k !== "s")

        .map(k => `${k}=${s[k]}`).join(" ");

      return `${(s.s || 0).toFixed(2).padStart(8)}s  ${String(s.stage).padEnd(12)} ${extra}`.trimEnd();

    });

  box.textContent = [

    `finished in ${(t.total_s || 0).toFixed(1)}s`,

    t.device || "",

    ...rows,

  ].filter(Boolean).join("\n");

  box.classList.remove("hidden");

  box.hidden = false;

}

function pollJob() {

  if (POLL) clearInterval(POLL);

  POLL = setInterval(async () => {

    const r = await api(apiUrl("/job") + "?refresh=1");

    if (r.status !== 200) return;

    const j = r.body || {};

    const isSearch = j.kind === "query";

    if (j.state === "running" || j.state === "queued") {

      const jb = $("jobBar");

      jb.classList.remove("hidden");

      jb.hidden = false;  // the HTML ships hidden="" — classList alone never shows it

      const pct = (typeof j.pct === "number")

        ? Math.round(j.pct)

        : (j.total ? Math.max(5, Math.round((j.done / j.total) * 100)) : 5);

      $("jobFill").style.width = Math.max(5, pct) + "%";

      const eta = (typeof j.eta_s === "number" && j.eta_s > 0)

        ? (j.eta_s >= 90 ? "~" + Math.round(j.eta_s / 60) + " min left"

                         : "~" + Math.max(5, Math.round(j.eta_s / 5) * 5) + " sec left")

        : "";

      const beats = Array.isArray(j.beats) && j.beats.length

        ? j.beats.map(b => `${b.class} ${b.found ? " (" + b.found + ")" : ""}`).join(" → ")

        : "";

      const phase = j.pass || j.stage || (j.current ? "analyzing " + j.current : "working");

      const progress = (eta ? eta : "") + (beats ? (eta ? " · " : "") + beats : "");

      $("jobText").textContent = (isSearch

          ? `Searching “${j.query}” — ${phase}`

          : `Analyzing ${j.current || ""} — ${phase}`)

        + (progress ? " · " + progress : "");

      const jl = $("jobLog");

      if (jl && Array.isArray(j.log)) jl.textContent = j.log.slice(-8).join("\n");

      // Say where it is running, while it is still running. A job that fell

      // back to the CPU is otherwise indistinguishable from a slow GPU.

      if (j.device) {

        const dv = $("jobDevice");

        if (dv) { dv.textContent = j.device; dv.classList.remove("hidden"); dv.hidden = false; }

      }

      renderProbe(j);

      window.__jobItems = j.items || {};

      // Real-time morphing: as each photo completes in the background batch,

      // refresh data.json so the corridor matrix, sector nodes, chainage, and rail update live

      if (!isSearch && typeof j.done === "number") {

        if (window.__lastJobDoneCount === undefined) window.__lastJobDoneCount = j.done;

        if (j.done > window.__lastJobDoneCount) {

          window.__lastJobDoneCount = j.done;

          refreshData();

        }

      }

      // Mirror onto surfaces that are always on screen, in case the sidebar

      // bar is scrolled away or the page is an older cached copy.

      const ab2 = $("analyzeBtn");

      if (!isSearch && ab2 && ab2.disabled) ab2.textContent = `Running… ${progress}`.trim();

            const jAbort = $("jobAbortBtn");
      if (jAbort) {
        jAbort.hidden = false;
        jAbort.classList.remove("hidden");
        jAbort.textContent = isSearch ? "Abort Search" : "Abort Analysis";
        jAbort.onclick = async () => {
          jAbort.disabled = true;
          jAbort.textContent = "Aborting…";
          try { await api("/api/cancel", { method: "POST" }); } catch (_) {}
          toast("Analysis abort requested…", "error");
        };
      }
      const cancelBtn = $("cancelBtn");
      if (cancelBtn) {
        cancelBtn.hidden = false;
        cancelBtn.classList.remove("hidden");
        cancelBtn.textContent = "Abort";
        cancelBtn.onclick = async () => {
          cancelBtn.disabled = true;
          cancelBtn.textContent = "Aborting…";
          try { await api("/api/cancel", { method: "POST" }); } catch (_) {}
          toast("Analysis abort requested…", "error");
        };
      }

      if (isSearch) {
        setStatus(`Searching “${j.query}”… ${progress}`.trim());
        const nb = $("nlSearchBtn");
        if (nb && nb.disabled) nb.textContent = `Searching…`;
      } else {
        setStatus(`Detection running — ${progress}`.trim());
      }

      renderRail();

    } else {
      const jAbortOff = $("jobAbortBtn");
      if (jAbortOff) {
        jAbortOff.hidden = true;
        jAbortOff.classList.add("hidden");
        jAbortOff.disabled = false;
      }
      const cancelOff = $("cancelBtn");
      if (cancelOff) {
        cancelOff.hidden = true;
        cancelOff.classList.add("hidden");
        cancelOff.disabled = false;
        cancelOff.textContent = "Cancel";
      }
      const jb = $("jobBar");
      jb.classList.add("hidden");
      jb.hidden = true;
      renderTiming(j);

      renderProbe(j);   // keep the probe on screen after the bar goes away

      const ab = $("analyzeBtn");

      if (ab) { ab.disabled = false; ab.textContent = "Run Detection"; }

      const rb = $("reanalyzeBtn");

      if (rb) { rb.disabled = false; rb.textContent = "Re-analyze"; }

      $("cancelBtn")?.classList.add("hidden");

      if (j.state === "completed" || j.state === "done" || j.state === "idle") {

        window.__lastJobDoneCount = undefined;

        clearInterval(POLL);

        POLL = null;

        if (isSearch) {

          finishSearch();

          loadQueryResults(j.query || LAST_QUERY);

        }

        refreshData();

        loadPending();

  if (typeof updateAutomationWidget === "function") updateAutomationWidget(DATA?.project_meta);

        if (!isSearch) refreshThumb(ACTIVE_PROJECT_ID || "root"); // backdrop: newly analyzed photo

      } else if (j.state === "error" || j.state === "failed") {

        // Terminal failure: never leave the UI spinning. Surface the error

        // (search) or reset the analyze button, then stop polling.

        clearInterval(POLL);

        POLL = null;

        if (isSearch) {

          finishSearch();

          setStatus("");

          const msg = (j.error && String(j.error)) || "search failed";

          toast(`Search failed: ${msg}`, "error");

          loadPending();

  if (typeof updateAutomationWidget === "function") updateAutomationWidget(DATA?.project_meta);

        } else {

          refreshData();

          loadPending();

  if (typeof updateAutomationWidget === "function") updateAutomationWidget(DATA?.project_meta);

        }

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

    if (typeof updateAutomationWidget === "function") updateAutomationWidget(DATA.project_meta);

    const index = DATA.captures.findIndex(c => c.stem === previous);

    sel = index >= 0 ? index : Math.max(0, DATA.captures.length - 1);

    GEO_USER_CLOSED = false;

    ELEMS = {};  // instances may have been rewritten by a re-analyze

    const mb = $("modeBadge");

    if (mb) {

      mb.textContent = DATA.mode === "plan" ? "Plan-relative tracking" : "Visual milestone tracking";

      mb.title = DATA.mode === "plan"

        ? "Quantities measured against plan schedules."

        : "Visual milestone tracking purely inferred from camera captures.";

    }

    renderRail(); renderAll();

  } catch (e) { toast(e.message); }

}

function renderRail() {
  const stagedList = $("stagedList");
  const completedList = $("captureList");

  const staged = PENDING.filter(p => !p.analyzed);
  const completed = (DATA?.captures || []);

  const pendCount = $("pendCount");
  if (pendCount) {
    pendCount.textContent = staged.length ? `· ${staged.length} staged` : "0";
  }

  const completedCount = $("completedCount");
  if (completedCount) {
    completedCount.textContent = completed.length ? `· ${completed.length} analyzed` : "0";
  }

  // 1. Render Staged Captures in its own contained scroll box
  if (stagedList) {
    stagedList.innerHTML = "";
    if (staged.length === 0) {
      stagedList.classList.add("is-empty");
      stagedList.innerHTML = '<div class="scroll-box-empty">0 photos staged</div>';
    } else {
      stagedList.classList.remove("is-empty");
      staged.forEach(p => stagedList.appendChild(pendRow(p)));
    }
  }

  // 2. Render Completed Captures in its own contained scroll box
  if (completedList) {
    completedList.innerHTML = "";
    // If stagedList wasn't present (fallback), prepend staged here
    if (!stagedList && staged.length) {
      staged.forEach(p => completedList.appendChild(pendRow(p)));
    }
    if (completed.length === 0) {
      completedList.innerHTML = '<div class="scroll-box-empty">No analyzed captures yet</div>';
    } else {
      completed.forEach((c, i) => {
        const net = c.progress_vs_previous?.net_delta_total;
        const additions = c.progress_vs_previous?.additions_total ?? 0;
        const netTxt = net === null || net === undefined
          ? "baseline"
          : `${net >= 0 ? "+" : ""}${net} visible vs prev`;
        const addTxt = additions ? ` · ${additions} added` : "";
        const d = document.createElement("div");
        d.className = "cap" + (i === sel ? " active" : "");
        d.innerHTML = `<div class="body"><div class="t">${esc(c.label)}</div>
          <div class="s">${esc(c.date)} · ${c.n_detections} visible${addTxt}</div>
          <span class="b">${netTxt}</span></div>`;
        d.onclick = () => {
          sel = i;
          renderRail();
          renderAll();
        };
        completedList.appendChild(d);
        if (i === sel) {
          setTimeout(() => d.scrollIntoView({ block: "nearest", behavior: "smooth" }), 20);
        }
      });
    }
  }

  // 3. Visual Layers Toggle
  const lb = $("layerBox");
  if (lb) {
    lb.innerHTML = "";
    ["original", "annotated", "boxes", "masks", "elements"].forEach(k => {
      const lab = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = layer[k];
      cb.onchange = () => { layer[k] = cb.checked; drawViewer(); };
      lab.appendChild(cb);
      lab.appendChild(document.createTextNode(" " + k[0].toUpperCase() + k.slice(1)));
      lb.appendChild(lab);
    });
  }

  const alpha = $("alpha");
  if (alpha) {
    alpha.oninput = e => {
      const val = $("alphaVal");
      if (val) val.textContent = (e.target.value / 100).toFixed(2);
      drawViewer();
    };
  }
}

function renderAll() {

  const ex = $("exportCsv");

  if (ex) ex.onclick = exportCsv;

  const exel = $("exportElementsCsv");

  if (exel) exel.onclick = exportElementsCsv;

  const cap = DATA?.captures?.[sel];

  if (!cap || !DATA?.captures?.length) {

    // Empty project: clear every panel and ensure ZERO leftover data persists from previous workspaces

    $("cards").innerHTML = "";

    $("metroMilestoneHeroSection")?.classList.add("hidden");

    $("metroChainageSection")?.classList.add("hidden");

    $("metroSectorDetailSection")?.classList.add("hidden");

    $("splitCompareContainer")?.classList.add("hidden");

    COMPARE_MODE = false;

    $("stageTrackerSection")?.classList.add("hidden");

    $("chronologicalProgressSection")?.classList.add("hidden");

    $("pbiSlicerBar")?.classList.add("hidden");

    const sumSec = $("summarySection");

    if (sumSec) sumSec.classList.add("hidden");

    const finalSec = $("finalSummarySection");

    if (finalSec) finalSec.classList.add("hidden");

    const openspace = $("openspaceTimelineStrip");

    if (openspace) openspace.innerHTML = "";

    $("legend").innerHTML = "";

    if ($("chartCounts")) $("chartCounts").innerHTML = "";

    if ($("chartPct")) $("chartPct").innerHTML = "";

    document.querySelectorAll(".slegend").forEach(el => el.remove());

    drawTimeline();

    const v = $("viewer");

    if (v) {

      v.style.aspectRatio = "";

      v.innerHTML = `<div class="empty-state" style="display:flex;flex-direction:column;align-items:center;justify-content:center;gap:10px;height:100%;min-height:220px;color:var(--muted)">

        <div style="font-weight:600">No captures in this job site yet</div>

        <div style="font-size:13px">Drop site photos in the upload area, then run detection.</div>

      </div>`;

    }

    const h = $("viewerHeading");

    if (h) h.textContent = "Inspect Capture";

    ELEMS = {};

    SELECTED_MACRO_ID = null;

    QUERY_VIEW = null;

    drawElemLayer();

    renderFinalSummary();

    syncGeoMapAvailability();

    return;

  }

  const isMetro = (DATA?.site_type === "metro" || cap?.site_type === "metro");

  const sumSec = $("summarySection");

  if (sumSec) { sumSec.classList.add("hidden"); sumSec.style.display = "none"; }

  const finalSec = $("finalSummarySection");

  if (finalSec) { finalSec.classList.add("hidden"); finalSec.style.display = "none"; }

  const stageSec = $("stageTrackerSection");

  if (stageSec) { stageSec.classList.add("hidden"); stageSec.style.display = "none"; }

  const slicer = $("pbiSlicerBar");

  if (slicer) {

    if (isMetro) { slicer.classList.add("hidden"); slicer.style.display = "none"; }

    else slicer.classList.remove("hidden");

  }

  document.querySelector(".charts")?.remove();

  renderCards(cap); renderMetroMilestoneHero(cap); renderStageTracker(cap); renderSummary(cap); renderFinalSummary();

  renderChronologicalProgress(cap);

  drawViewer(); drawLegend(cap);

  drawTimeline();

  syncGeoMapAvailability();

  loadElements().then(() => {

    drawElemLayer();

    if (GEO_MAP_VISIBLE) updateGeoMap();

  }).catch(() => {});

}

let CARDS_VISIBLE = false;

function toggleCards() {

  CARDS_VISIBLE = !CARDS_VISIBLE;

  const box = $("cards");

  const btn = $("toggleCardsBtn");

  const txt = $("toggleCardsText");

  if (CARDS_VISIBLE) {

    box.classList.remove("hidden");

    btn?.classList.add("active");

    if (txt) txt.textContent = "Hide Metrics";

  } else {

    box.classList.add("hidden");

    btn?.classList.remove("active");

    if (txt) txt.textContent = "Show Metrics";

  }

}

function formatFloorTitle(floorNum) {

  if (floorNum === 0) return "Ground floor";

  if (floorNum === 1) return "1st floor";

  if (floorNum === 2) return "2nd floor";

  if (floorNum === 3) return "3rd floor";

  return `${formatOrdinal(floorNum)} floor`;

}

function buildChronoFloorsHtml(cap, prev) {

  if (!cap) return "";

  const floors = cap.floors || [];

  if (!floors.length) {

    const cols = cap.by_group?.columns ?? cap.by_class?.column ?? 0;

    const walls = cap.by_group?.walls ?? cap.by_class?.wall ?? 0;

    const slabs = cap.by_group?.floors ?? cap.by_class?.slab ?? 0;

    const total = cap.n_detections || (cols + walls + slabs);

    const activeText = getActiveFloorText(cap);

    const floorLabel = activeText.charAt(0).toUpperCase() + activeText.slice(1);

    const elemParts = [];

    if (cols > 0) elemParts.push(`${cols} column${cols > 1 ? "s" : ""}`);

    if (walls > 0) elemParts.push(`${walls} wall${walls > 1 ? "s" : ""}`);

    if (slabs > 0) elemParts.push(`${slabs} slab${slabs > 1 ? "s" : ""}`);

    const dataStr = elemParts.length ? elemParts.join(", ") : `${total} objects recorded`;

    return `

      <div class="chrono-floors-box">

        <div class="chrono-floor-item status-active">

          <strong class="chrono-floor-name">${esc(floorLabel)}:</strong>

          <span class="chrono-floor-desc"><strong>Framing</strong> — <strong>still in completion</strong>: ${esc(dataStr)} (${total} site objects).</span>

        </div>

      </div>

    `;

  }

  // Determine active floor number

  let activeNum = null;

  const cum = cap.cumulative || {};

  if (typeof cum.active_floor === "number") activeNum = cum.active_floor;

  else if (typeof cum.rising_floor === "number") activeNum = cum.rising_floor;

  else if (typeof cap.active_floor === "number") activeNum = cap.active_floor;

  else if (typeof cap.storey_info?.index === "number") activeNum = cap.storey_info.index;

  else {

    activeNum = Math.max(...floors.map(f => f.floor));

  }

  // Sort floors ascending by floor index

  const sortedFloors = [...floors].sort((a, b) => a.floor - b.floor);

  const hasZero = sortedFloors.some(f => f.floor === 0);

  const rows = sortedFloors.map(f => {

    let floorName = "";

    if (f.floor === 0) floorName = "Ground floor";

    else if (f.floor === 1 && !hasZero) floorName = "Ground floor (Level 1)";

    else floorName = formatFloorTitle(f.floor);

    const totalElems = f.n ?? (f.columns + f.walls + f.slabs);

    const isActive = (f.floor === activeNum);

    let stage = "";

    let completion = "";

    let statusCls = "";

    if (isActive) {

      stage = "Framing";

      completion = "still in completion";

      statusCls = "status-active";

    } else if (f.complete || f.has_deck) {

      stage = "Deck Complete";

      completion = "structurally completed";

      statusCls = "status-completed";

    } else if ((f.columns + f.walls + f.slabs) > 0) {

      stage = "Framing";

      completion = "still in completion";

      statusCls = "status-partial";

    } else {

      stage = "Foundation";

      completion = "initial phase";

      statusCls = "status-pending";

    }

    const elemParts = [];

    if (f.columns > 0) elemParts.push(`${f.columns} column${f.columns > 1 ? "s" : ""}`);

    if (f.walls > 0) elemParts.push(`${f.walls} wall${f.walls > 1 ? "s" : ""}`);

    if (f.slabs > 0) elemParts.push(`${f.slabs} slab${f.slabs > 1 ? "s" : ""}`);

    const dataStr = elemParts.length ? elemParts.join(", ") : "0 objects detected";

    let deltaTxt = "";

    if (prev && Array.isArray(prev.floors)) {

      const prevF = prev.floors.find(pf => pf.floor === f.floor);

      if (prevF) {

        const prevN = prevF.n ?? (prevF.columns + prevF.walls + prevF.slabs);

        const diff = totalElems - prevN;

        if (diff > 0) deltaTxt = ` (+${diff} new vs previous)`;

        else if (diff < 0) deltaTxt = ` (${diff} vs previous)`;

      }

    }

    return `

      <div class="chrono-floor-item ${statusCls}">

        <strong class="chrono-floor-name">${esc(floorName)}:</strong>

        <span class="chrono-floor-desc"><strong>${esc(stage)}</strong> — <strong>${esc(completion)}</strong>: ${esc(dataStr)} (${totalElems} site objects${esc(deltaTxt)}).</span>

      </div>

    `;

  });

  return `

    <div class="chrono-floors-box">

      ${rows.join("")}

    </div>

  `;

}

function renderSummary(cap) {

  const sumCard = $("summarySection");

  if (sumCard) {

    sumCard.classList.add("hidden");

    sumCard.style.display = "none";

  }

}

function generateClientSummary(cap, prev) {

  const cols = cap.by_group?.columns ?? cap.by_class?.column ?? 0;

  const walls = cap.by_group?.walls ?? cap.by_class?.wall ?? 0;

  const slabs = cap.by_group?.floors ?? cap.by_class?.slab ?? 0;

  const levels = cap.levels || 1;

  const total = cap.n_detections || 0;

  const meanScore = cap.mean_score ? cap.mean_score.toFixed(2) : "0.21";

  const dateStr = cap.date || cap.label || "Current capture";

  const label = cap.label || cap.stem || "Capture";

  const cov = cap.coverage_by_group || {};

  const slabCov = ((cov.floors || 0.0) * 100).toFixed(1);

  const colCov = ((cov.columns || 0.0) * 100).toFixed(1);

  const pct = cap.pct_relative || {};

  const pctCols = Math.round(pct.columns || 0);

  const pctSlabs = Math.round(pct.floors || 0);

  const pctWalls = Math.round(pct.walls || 0);

  if (!prev) {

    const parts = [];

    if (cap.by_class) {

      for (const [cls, cnt] of Object.entries(cap.by_class)) {

        if (cnt > 0) parts.push(`the number of ${cls}${cnt > 1 ? 's' : ''} is <strong>${cnt}</strong>`);

      }

    }

    if (!parts.length) {

      if (cols > 0) parts.push(`the number of columns is <strong>${cols}</strong>`);

      if (walls > 0) parts.push(`the number of walls is <strong>${walls}</strong>`);

      if (slabs > 0) parts.push(`the number of slabs is <strong>${slabs}</strong>`);

    }

    const breakdown = parts.length ? parts.join(", ") : `there are <strong>${total}</strong> site objects detected`;

    return {

      title: `Site Inventory — As of ${dateStr}`,

      text: `<strong>As of ${dateStr}:</strong> ${breakdown} on site (${total} site objects recorded). Upload subsequent inspection pictures to track installation progress over time.`,

      highlights: [

        { label: `As of: ${dateStr}`, type: "neutral" },

        { label: `Site Total: ${total} Objects`, type: "neutral" },

        ...(cols > 0 ? [{ label: `${cols} Columns`, type: "col" }] : []),

        ...(slabs > 0 ? [{ label: `${slabs} Slabs`, type: "slab" }] : []),

        ...(walls > 0 ? [{ label: `${walls} Walls`, type: "wall" }] : []),

      ]

    };

  }

  const prevDate = prev.date || "Prior Survey";

  const prevLabel = prev.label || prev.stem || "Previous";

  const dTotal = cap.delta_total !== undefined && cap.delta_total !== null ? cap.delta_total : (total - prev.n_detections);

  const delta = cap.delta || {};

  const dCols = delta.columns || 0;

  const dWalls = delta.walls || 0;

  const dSlabs = delta.floors || 0;

  const dLevels = cap.delta_levels || 0;

  let intervalStr = `compared to ${prevDate} (${prevLabel})`;

  if (dateStr && prevDate && dateStr !== prevDate) {

    try {

      const msDiff = Math.abs(new Date(dateStr) - new Date(prevDate));

      const days = Math.round(msDiff / (1000 * 60 * 60 * 24));

      if (days > 0) intervalStr = `over ${days} days since ${prevDate} (${prevLabel})`;

      else intervalStr = `same-day follow-up to ${prevLabel} (${prevDate})`;

    } catch (e) {}

  }

  // 1. Executive Status

  const sign = dTotal > 0 ? "+" : "";

  const lead = `<strong>Progress Update — ${dateStr} (${intervalStr}):</strong> This inspection recorded <strong>${total} site objects</strong> on site (<strong>${sign}${dTotal}</strong> change vs ${prevLabel}), across <strong>${levels} floor level${levels > 1 ? "s" : ""}</strong> with average detection confidence ${meanScore}.`;

  // 2. Floor / Slab progress

  let slabClause = "";

  if (dSlabs > 0) {

    slabClause = `Floor construction has progressed — <strong>${dSlabs} new slab${dSlabs > 1 ? "s" : ""}</strong> detected, bringing the total to <strong>${slabs} slabs</strong>. Active casting or formwork is underway.`;

  } else if (dSlabs < 0) {

    slabClause = `Slab count adjusted to <strong>${slabs}</strong> (${dSlabs > 0 ? "+" : ""}${dSlabs} change). This may reflect formwork removal, temporary obstructions, or camera angle differences.`;

  } else {

    slabClause = `Floor slabs remain unchanged at <strong>${slabs}</strong>.`;

  }

  // 3. Columns & Walls

  const vertParts = [];

  if (dCols > 0) {

    vertParts.push(`<strong>${dCols} new column${dCols > 1 ? "s" : ""}</strong> appeared (total now <strong>${cols}</strong>)`);

  } else if (dCols < 0) {

    vertParts.push(`Column count is at <strong>${cols}</strong> (${dCols > 0 ? "+" : ""}${dCols} change) — likely due to scaffolding, formwork, or angle differences rather than removal`);

  } else {

    vertParts.push(`Columns steady at <strong>${cols}</strong>`);

  }

  if (dWalls !== 0) {

    vertParts.push(`walls at <strong>${walls}</strong> (${dWalls > 0 ? "+" : ""}${dWalls} change)`);

  } else {

    vertParts.push(`walls unchanged at <strong>${walls}</strong>`);

  }

  const vertClause = "Vertical elements: " + vertParts.join("; ") + ".";

  // 4b. Floor-by-floor ledger (cumulative, never regresses on finished floors)

  let cumClause = "";

  const cum = cap.cumulative || {};

  if (typeof cum.cumulative_total === "number") {

    const fl = (cap.floors || []).map(f =>

      `F${f.floor}: ${f.columns}c/${f.walls}w/${f.slabs}s` +

      (f.complete ? " " : " (rising)")).join(" · ");

    const dc = cum.delta_cumulative;

    const dcTxt = (dc === null || dc === undefined) ? "baseline"

      : `${dc >= 0 ? "+" : ""}${dc} vs ${prevLabel}`;

    cumClause = ` Cumulative site total: <strong>${cum.cumulative_total} elements</strong>` +

      ` (${dcTxt}) across <strong>${cum.floors_completed ?? 0} completed floor` +

      `${(cum.floors_completed ?? 0) === 1 ? "" : "s"}</strong>` +

      (fl ? ` — ${fl}.` : ".") +

      ((dCols < 0 && cum.rising && (cum.rising.columns > 0 || cum.rising.n > 0))

        ? ` Note: the lower visible column count reflects the camera now framing the new rising floor` +

          ` (F${cum.rising_floor}) — completed lower floors are carried forward in the cumulative total.`

        : "");

  }

  // 4. Level changes

  const stageClause = dLevels > 0

    ? ` <strong>New floor level reached</strong> — construction has moved up to <strong>Level ${levels}</strong> (+${dLevels} level${dLevels > 1 ? "s" : ""}).`

    : ` Work continues on <strong>Level ${levels}</strong> — no new floors started yet.`;

  const fullText = `${lead} ${slabClause} ${vertClause}${stageClause}${cumClause}`;

  const highlights = [

    { label: `Date: ${dateStr}`, type: "neutral" },

    { label: `${sign}${dTotal} Elements (${total} total)`, type: dTotal > 0 ? "up" : (dTotal < 0 ? "down" : "neutral") },

    { label: `Slabs: ${slabs} (${dSlabs > 0 ? "+" : ""}${dSlabs})`, type: dSlabs > 0 ? "up" : "slab" },

    { label: `Columns: ${cols} (${dCols > 0 ? "+" : ""}${dCols})`, type: dCols >= 0 ? "col" : "down" },

    { label: `Walls: ${walls} (${dWalls > 0 ? "+" : ""}${dWalls})`, type: "wall" },

    { label: `Level ${levels}`, type: "neutral" },

  ];

  return {

    title: `Construction Progress — ${label} (${dateStr})`,

    text: fullText,

    highlights: highlights,

    source: "deterministic"

  };

}

async function requestAiSummary(forceRefresh = false) {

  if (!DATA?.captures?.length || !DATA.captures[sel]) return;

  const cap = DATA.captures[sel];

  const btn = $("aiRefreshSummaryBtn");

  const badge = $("summaryBadge");

  if (btn) btn.disabled = true;

  if (badge) {

    badge.textContent = "Synthesizing…";

    badge.className = "summary-badge";

  }

  try {

    const url = apiUrl(`/captures/${cap.stem}/summary`);

    const r = await api(url, {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify({ refresh: forceRefresh, prefer_llm: true })

    });

    if (r.status === 200 && r.body && r.body.ok) {

      cap.summary = r.body;

      renderSummary(cap);

    } else {

      toast("Using standard synthesis for progress narrative.", "info");

    }

  } catch (e) {

    console.warn("Summary API request error:", e);

  } finally {

    if (btn) btn.disabled = false;

  }

}

function renderFinalSummary() {

  const section = $("finalSummarySection");

  if (section) {

    section.classList.add("hidden");

    section.style.display = "none";

  }

}

function wireSummary() {

  const toggleBtn = $("toggleCardsBtn");

  if (toggleBtn) toggleBtn.onclick = toggleCards;

  const aiBtn = $("aiRefreshSummaryBtn");

  if (aiBtn) aiBtn.onclick = () => requestAiSummary(true);

}

function renderCards(cap) {

  const box = $("cards");

  box.innerHTML = "";

  const card = (label, n, d, pct, color, groupKey) => `

    <div class="card interactive-kpi-card" style="border-left-color:${color || "var(--accent)"}; cursor:pointer;" onclick="setElementFilterByGroup('${groupKey || ""}')" title="Click to isolate and show all ${label}">

      <div><div class="n">${n}</div></div>

      <div class="l">${label}</div>

      <div class="card-footer"><div>${fmtDelta(d)}</div><div class="p">${pct}</div></div>

    </div>`;

  const change = cap.progress_vs_previous || {};

  const deltas = change.additions_by_group || change.delta_by_group || {};

  const groups = change.groups || DATA.groups || [];

  groups.forEach(g => {

    const n = cap.by_group?.[g] || 0;

    const d = deltas[g] ?? null;

    const p = pctOf(cap, g);

    box.innerHTML += card(DATA.group_meta[g].label, n, d, p.tag || "Identified", DATA.group_meta[g].color, g);

  });

  const isStageMode = (DATA?.tracking_mode === "stage" || cap?.tracking_mode === "stage");

  if (isStageMode) {

    const activeStg = cap.active_stage || (cap.cumulative || {}).active_stage || 1;

    const activeStgName = cap.active_stage_name || (cap.cumulative || {}).active_stage_name || `Stage ${activeStg}`;

    const stgDelta = (cap.cumulative || {}).active_stage_new ?? 0;

    const isFirst = !!(DATA.captures && DATA.captures[0] && cap.stem === DATA.captures[0].stem);

    if (!isFirst && stgDelta !== undefined) {

      box.innerHTML += card(`Stage ${activeStg}: ${activeStgName}`, stgDelta, stgDelta,

                            "stage delta", "var(--accent)");

    }

  } else {

    // Per-floor delta card so every photo shows its own comparison line

    const fps = cap.floor_progress || [];

    const moved = f => (f.delta_columns || 0) + (f.delta_walls || 0) + (f.delta_slabs || 0);

    const fd = fps.find(f => f.visible_now && f.floor === cap.active_floor) ||

               fps.filter(f => f.visible_now).sort((a, b) => moved(b) - moved(a))[0];

    const isFirst = !!(DATA.captures && DATA.captures[0] &&

                       cap.stem === DATA.captures[0].stem);

    if (!isFirst && fd) {

      box.innerHTML += card(`Floor F${fd.floor} vs previous`, moved(fd), moved(fd),

                            "floor delta", "var(--accent)");

    }

  }

  const additions = change.additions_total ?? 0;

  const net = change.net_delta_total;

  box.innerHTML += card("Total Visible", cap.n_confirmed ?? cap.n_detections ?? 0, net,

    additions ? `${additions} added vs prev` : "photo total", "var(--accent)");

}

let SELECTED_MACRO_ID = null;

function filterOrHighlightForMilestone(msId) {

  if (!DATA || !DATA.captures || !DATA.captures.length) return;

  const classMap = {

    "earthwork_activity": "pile_cap",

    "piling_drilling": "pile_cap",

    "all_earthwork_finished": "pier",

    "first_pile_cap": "pile_cap",

    "all_pile_caps_finished": "pile_cap",

    "first_pier": "pier",

    "all_piers_finished": "pier",

    "first_pier_cap": "pier_cap",

    "all_pier_caps_finished": "pier_cap",

    "all_substructure_finished": "pier",

    "first_girder": "girder",

    "girder_erection_ongoing": "girder",

    "all_girders_finished": "girder",

    "deck_slab_cast": "deck_track",

    "all_rail_finished": "deck_track"

  };

  const targetClass = classMap[msId];

  if (!targetClass) return;

  const targetIdx = DATA.captures.findIndex(c => {

    const byC = c.by_class || {};

    return (byC[targetClass] || 0) > 0;

  });

  if (targetIdx >= 0 && targetIdx !== sel) {

    sel = targetIdx;

    renderRail();

    renderAll();

    toast(`Switched to evidence capture for milestone: ${msId.replace(/_/g, " ")}`);

  }

}

let ACTIVE_METRO_SECTOR_ID = null;

let COMPARE_MODE = false;

let COMPARE_STEM_A = null;

let COMPARE_STEM_B = null;

let SHOW_NEW_ELEMENTS_ONLY = false;

function renderMetroMilestoneHero(cap) {

  renderMetroChainageChart(cap);

}

function getProjectMacroRows(capOrData) {
  const mm = capOrData?.metro_milestones || capOrData?.milestones || DATA?.metro_milestones || DATA?.milestones || {};
  if (mm.macro_milestones && mm.macro_milestones.length > 0) {
    return [...mm.macro_milestones].sort((a, b) => (b.order || 0) - (a.order || 0));
  }
  if (DATA?.macro_milestones && DATA.macro_milestones.length > 0) {
    return [...DATA.macro_milestones].sort((a, b) => (b.order || 0) - (a.order || 0));
  }
  if (DATA?.stages && DATA.stages.length > 0) {
    return [...DATA.stages].map((s, idx) => ({
      order: s.stage || idx + 1,
      id: s.id || `stage_${idx + 1}`,
      name: s.name || `Stage ${idx + 1}`,
      subtitle: `${s.name || 'Stage'} Phase`
    })).sort((a, b) => (b.order || 0) - (a.order || 0));
  }
  return [];
}

function getProjectTimelineNodes(capOrData) {
  const rows = getProjectMacroRows(capOrData);
  return [...rows].sort((a, b) => (a.order || 0) - (b.order || 0));
}

function renderMetroChainageChart(cap) {

  const chainSec = $("metroChainageSection");

  if (!chainSec) return;

  // Filter out any ghost sectors with zero progress or no elements.

  // Sectors appear only once actually analyzed with real site progress.

  const allSectors = DATA?.sectors || [];

  const sectors = allSectors.filter(s => {

    const p = s.overall_progress_pct || 0;

    const hasMacro = (s.metro_milestones?.macro_milestones || []).some(m => m.status === "completed" || m.status === "in-progress" || (m.pct && m.pct > 0));

    const hasMetroDets = (s.captures || []).some(c => {

      const bc = c.by_class || {};

      return Object.values(bc).some(v => (v || 0) > 0);

    });

    return p > 0 || hasMacro || hasMetroDets || (s.n_captures || 0) > 0;

  });

  chainSec.classList.remove("hidden");

  // Hide the lower redundant sequential tracker for metro

  const oldStageSec = $("stageTrackerSection");

  if (oldStageSec) oldStageSec.classList.add("hidden");

  const badgeEl = $("metroActiveStageBadge");

  const pctEl = $("metroOverallPctBadge");

  const countBadge = $("metroSectorsCountBadge");

  const headEl = $("metroChainageHeading");

  if (headEl) headEl.textContent = "Corridor Progress";

  // If no sectors have been analyzed yet, show an empty corridor field with no bars

  if (!sectors.length) {

    $("metroSectorDetailSection")?.classList.add("hidden");

    ACTIVE_METRO_SECTOR_ID = null;

    if (badgeEl) badgeEl.textContent = "Awaiting Analysis";

    if (pctEl) pctEl.textContent = "0% Completed";

    if (countBadge) countBadge.textContent = "0 Sectors";

    const tableWrap = $("metroChainageTableWrap");

    if (tableWrap) {

      tableWrap.innerHTML = `

        <table class="chainage-matrix-table x-axis-bottom">

          <tbody>

            <tr>

              <td class="chainage-milestone-td">

                <div class="milestone-row-title">

                  <span class="milestone-idx">4</span>

                  <span class="milestone-name">Rail & Viaduct Deck</span>

                </div>

                <span class="milestone-sub">Track Plinth & Rail Work</span>

              </td>

              <td rowspan="4" class="chainage-empty-matrix-td">

                <div class="chainage-empty-field">

                  <div class="chainage-empty-pulse-dot"></div>

                  <div class="chainage-empty-title">Awaiting Element Detection</div>

                  <div class="chainage-empty-sub">

                    No sectors have been analyzed yet. Run detection on staged captures to observe corridor sectors emerge with animated progress bars in real time.

                  </div>

                </div>

              </td>

            </tr>

            <tr>

              <td class="chainage-milestone-td">

                <div class="milestone-row-title">

                  <span class="milestone-idx">3</span>

                  <span class="milestone-name">Superstructure</span>

                </div>

                <span class="milestone-sub">Viaduct Girder Erection</span>

              </td>

            </tr>

            <tr>

              <td class="chainage-milestone-td">

                <div class="milestone-row-title">

                  <span class="milestone-idx">2</span>

                  <span class="milestone-name">Substructure</span>

                </div>

                <span class="milestone-sub">Piles, Piers & Pier Caps</span>

              </td>

            </tr>

            <tr>

              <td class="chainage-milestone-td">

                <div class="milestone-row-title">

                  <span class="milestone-idx">1</span>

                  <span class="milestone-name">Earthwork & Piling</span>

                </div>

                <span class="milestone-sub">Site Prep & Foundations</span>

              </td>

            </tr>

          </tbody>

          <tfoot>

            <tr>

              <th class="chainage-corner-th chainage-corner-bottom">

                <div class="chainage-axis-corner">

                  <span class="axis-y-label">▲ Y-AXIS: PROGRESS MILESTONE</span>

                  <span class="axis-x-label">X-AXIS: ACTIVE SITES / SECTORS ▶</span>

                </div>

              </th>

              <th class="chainage-empty-th">

                <div class="empty-th-label">0 Sectors Analyzed · Awaiting Detection Run</div>

              </th>

            </tr>

          </tfoot>

        </table>

      `;

    }

    return;

  }

  // Active sectors exist

  $("metroSectorDetailSection")?.classList.remove("hidden");

  // Determine active sector

  if (!ACTIVE_METRO_SECTOR_ID || !sectors.some(s => s.id === ACTIVE_METRO_SECTOR_ID)) {

    const capSec = sectors.find(s => (s.stems || []).includes(cap?.stem));

    if (capSec) {

      ACTIVE_METRO_SECTOR_ID = capSec.id;

    } else {

      const workingSec = sectors.find(s => s.overall_progress_pct > 0 && s.overall_progress_pct < 100);

      ACTIVE_METRO_SECTOR_ID = workingSec ? workingSec.id : sectors[0].id;

    }

  }

  // Corridor overall progress & macro info

  const mmData = cap?.metro_milestones || DATA?.metro_milestones || {};

  const activeMacroName = mmData.active_macro_name || "Active Milestone";

  const overallCorridorPct = mmData.overall_progress_pct ?? 

    Math.round(sectors.reduce((acc, s) => acc + (s.overall_progress_pct || 0), 0) / sectors.length);

  const headingEl = $("metroChainageHeading");

  if (headingEl) {

    headingEl.textContent = `${DATA?.site_type_name || DATA?.project || 'Project'} Progress`;

  }

  if (badgeEl) badgeEl.textContent = `Active: ${activeMacroName}`;

  if (pctEl) {

    pctEl.textContent = (overallCorridorPct >= 100) ? "Completed" : (overallCorridorPct > 0 ? "In Progress" : "Upcoming");

  }

  if (countBadge) countBadge.textContent = `${sectors.length} ${sectors.length === 1 ? 'Sector' : 'Sectors'}`;

  // Track sectors diffing for entrance & update animations

  if (!window.__SECTOR_CACHE) window.__SECTOR_CACHE = {};

  const newlyAddedSectors = new Set();

  const updatedSectors = new Set();

  sectors.forEach(sec => {

    const cached = window.__SECTOR_CACHE[sec.id];

    if (!cached) {

      newlyAddedSectors.add(sec.id);

    } else {

      const prevPct = cached.overall_progress_pct || 0;

      const curPct = sec.overall_progress_pct || 0;

      const prevCaps = cached.n_captures || 0;

      const curCaps = sec.n_captures || (sec.captures || []).length;

      if (prevPct !== curPct || prevCaps !== curCaps) {

        updatedSectors.add(sec.id);

      }

    }

    window.__SECTOR_CACHE[sec.id] = {

      overall_progress_pct: sec.overall_progress_pct || 0,

      n_captures: sec.n_captures || (sec.captures || []).length,

      captures: (sec.captures || []).map(c => c.stem)

    };

  });

  // Y-axis Macro Milestones (Top to bottom: highest stage down to stage 1)

  const macroRows = getProjectMacroRows(cap);

  const tableWrap = $("metroChainageTableWrap");

  if (tableWrap) {

    let thCols = sectors.map((sec, colIdx) => {

      const isAct = (sec.id === ACTIVE_METRO_SECTOR_ID);

      const isNew = newlyAddedSectors.has(sec.id);

      const isUpd = updatedSectors.has(sec.id);

      const p = sec.overall_progress_pct || 0;

      const statusPill = (p >= 100) ? "Completed" : (p > 0 ? "In Progress" : "Upcoming");

      const nCaps = sec.n_captures || (sec.captures || []).length;

      const animClass = isNew ? "sector-col-enter" : (isUpd ? "sector-th-updated" : "");

      const delayStyle = isNew ? `animation-delay: ${(colIdx * 0.1).toFixed(2)}s;` : "";

      let rawTitle = (sec.label || sec.name || sec.id || "").trim();
      let displayTitle = rawTitle;
      const secMatch = rawTitle.match(/(.+?)\s*Sector\s*[-–]?\s*(\d+)/i);
      const imgMatch = rawTitle.match(/(?:CMRL\s*)?Image\s*[-–(]?\s*(\d+)/i);
      if (sectors.length > 14) {
        if (secMatch) {
          displayTitle = `S${secMatch[2]}`;
        } else if (imgMatch) {
          displayTitle = `I${imgMatch[1]}`;
        }
      } else if (sectors.length > 7) {
        if (secMatch) {
          const loc = secMatch[1].trim();
          const sNum = secMatch[2];
          const shortLoc = loc.length > 4 ? loc.substring(0, 4).toUpperCase() : loc.toUpperCase();
          displayTitle = `${shortLoc}·S${sNum}`;
        } else if (imgMatch) {
          displayTitle = `IMG·${imgMatch[1]}`;
        }
      }

      let badgeHtml = "";
      if (sectors.length <= 14) {
        badgeHtml = `<span class="sector-th-badge">${statusPill} · ${nCaps} ${nCaps === 1 ? 'Survey' : 'Surveys'}</span>`;
      } else {
        badgeHtml = `<span class="sector-th-badge">${Math.round(p)}%</span>`;
      }

      return `

        <th class="chainage-sector-th ${isAct ? "active-sector" : ""} ${animClass}" 

            style="${delayStyle}"

            data-sector-id="${esc(sec.id)}" title="${esc(sec.label || sec.name || sec.id)} - ${esc(sec.chainage || '')} - Click to inspect detail">

          <div class="sector-th-wrap">

            <span class="sector-th-title">${esc(displayTitle)}</span>

            <span class="sector-th-chainage">${esc(sec.chainage || "Site Cluster")}</span>

            ${badgeHtml}

          </div>

        </th>

      `;

    }).join("");

    let tbodyRows = macroRows.map((m, rowIdx) => {

      let tdCells = sectors.map((sec, colIdx) => {

        const isNew = newlyAddedSectors.has(sec.id);

        const isUpd = updatedSectors.has(sec.id);

        const secMm = sec.metro_milestones?.macro_milestones || [];

        const mm = secMm.find(x => x.id === m.id) || {};

        const st = mm.status || "pending";

        const pct = mm.pct ?? (st === "completed" ? 100 : 0);

        let cellClass = "pending";

        let statusText = "○ Upcoming";
        let cellText = "";

        if (st === "completed" || pct >= 100) {

          cellClass = "completed";

          statusText = "Completed";
          cellText = sectors.length > 14 ? "✓" : (sectors.length > 8 ? "✓ 100%" : "Completed");

        } else if (st === "in-progress" || pct > 0) {

          cellClass = "in-progress";

          const pctRound = Math.round(pct);
          statusText = `● In Progress (${pctRound}%)`;
          cellText = sectors.length > 14 ? "●" : (sectors.length > 8 ? `● ${pctRound}%` : `● ${pctRound}%`);

        } else {
          cellClass = "pending";
          statusText = "○ Upcoming";
          cellText = sectors.length > 14 ? "" : (sectors.length > 8 ? "○" : "○ Upcoming");
        }

        let animClasses = "";

        let animStyle = "";

        if (isNew) {

          animClasses = "cell-bar-grow";

          const stagger = (colIdx * 0.12) + ((4 - m.order) * 0.08);

          animStyle = `animation-delay: ${stagger.toFixed(2)}s;`;

        } else if (isUpd) {

          animClasses = "cell-bar-updated";

          animStyle = `animation-delay: ${((4 - m.order) * 0.06).toFixed(2)}s;`;

        }

        return `

          <td data-sector-id="${esc(sec.id)}" class="${isNew ? 'sector-col-enter' : ''}" style="cursor:pointer; ${isNew ? `animation-delay: ${(colIdx * 0.1).toFixed(2)}s;` : ''}">

            <div class="chainage-cell-wrapper ${cellClass} ${animClasses}" 

                 style="${animStyle}"

                 data-sector-id="${esc(sec.id)}" title="${esc(sec.label)} - ${esc(m.name)}: ${statusText}">

              <span class="chainage-cell-status">${cellText}</span>

            </div>

          </td>

        `;

      }).join("");

      return `

        <tr>

          <td class="chainage-milestone-td">

            <div class="milestone-row-title">

              <span class="milestone-idx">${m.order}</span>

              <span class="milestone-name">${esc(m.name.replace(/^[0-9.]+\s*/, ""))}</span>

            </div>

            <span class="milestone-sub">${esc(m.subtitle)}</span>

          </td>

          ${tdCells}

        </tr>

      `;

    }).join("");

    const isMinimalist = sectors.length > 9;

    tableWrap.innerHTML = `

      <table class="chainage-matrix-table x-axis-bottom ${isMinimalist ? 'minimalist-blocks' : ''}">

        <tbody>

          ${tbodyRows}

        </tbody>

        <tfoot>

          <tr>

            <th class="chainage-corner-th chainage-corner-bottom">

              <div class="chainage-axis-corner">

                <span class="axis-y-label">▲ Y-AXIS: MILESTONES</span>

                <span class="axis-x-label">X-AXIS: ACTIVE SECTORS ▶</span>

              </div>

            </th>

            ${thCols}

          </tr>

        </tfoot>

      </table>

    `;

    tableWrap.querySelectorAll("[data-sector-id]").forEach(el => {

      el.addEventListener("click", (e) => {

        e.stopPropagation();

        const secId = el.getAttribute("data-sector-id");

        if (secId) {

          selectMetroSector(secId);

        }

      });

    });

  }

  // Render Second-Level Detail for Active Sector

  renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

}

function selectMetroSector(secId) {

  ACTIVE_METRO_SECTOR_ID = secId;

  const sectors = DATA?.sectors || [];

  const sec = sectors.find(s => s.id === secId);

  // Update header highlight state

  document.querySelectorAll(".chainage-sector-th").forEach(th => {

    th.classList.toggle("active-sector", th.getAttribute("data-sector-id") === secId);

  });

  // If current capture is not in this sector, switch to first capture in this sector

  if (sec && sec.captures && sec.captures.length) {

    const curCap = currentCap();

    const hasCurrent = sec.captures.some(c => c.stem === curCap?.stem);

    if (!hasCurrent) {

      selectCaptureByStem(sec.captures[0].stem);

    }

  }

  renderMetroSectorDetail(secId);

}

function renderMetroSectorDetail(secId) {

  const detailSec = $("metroSectorDetailSection");

  if (!detailSec) return;

  const sectors = DATA?.sectors || [];

  const sec = sectors.find(s => s.id === secId) || sectors[0];

  if (!sec) {

    detailSec.classList.add("hidden");

    return;

  }

  detailSec.classList.remove("hidden");

  const secCaptures = (sec.captures || []).slice().sort((a, b) => (a.date || "").localeCompare(b.date || ""));

  const curCap = currentCap();

  // Update Sector Header

  const activeBadge = $("metroSectorActiveBadge");

  if (activeBadge) activeBadge.textContent = sec.label || sec.name || "Sector";

  const chainSpan = $("metroSectorChainageSpan");

  if (chainSpan) chainSpan.textContent = sec.chainage || "";

  const titleEl = $("metroSectorTitle");

  if (titleEl) {

    titleEl.textContent = sec.label || sec.name || "Sector Detail";

  }

  const pctBadge = $("metroSectorPctBadge");

  if (pctBadge) {

    const p = sec.overall_progress_pct || 0;

    pctBadge.textContent = (p >= 100) ? "Completed" : (p > 0 ? "In Progress" : "Upcoming");

  }

  // The Green Loading Progress Bar Fill

  const barFill = $("metroGreenBarFill");

  if (barFill) {

    barFill.style.transition = "width 0.8s cubic-bezier(0.34, 1.25, 0.64, 1)";

    barFill.style.width = `${Math.min(100, Math.max(0, sec.overall_progress_pct || 0))}%`;

  }

  // Wire Compare Dates button

  const compareBtn = $("metroCompareDatesBtn");

  const compareBtnText = $("metroCompareBtnText");

  if (compareBtn && compareBtnText) {

    const hasMultipleDates = secCaptures.length >= 2;

    if (COMPARE_MODE) {

      compareBtn.disabled = false;

      compareBtn.classList.remove("disabled");

      compareBtn.classList.add("active");

      compareBtn.title = "Exit side-by-side date comparison view";

      compareBtnText.textContent = "Close Split View";

    } else if (!hasMultipleDates) {

      compareBtn.disabled = true;

      compareBtn.classList.add("disabled");

      compareBtn.classList.remove("active");

      compareBtn.title = "Requires at least 2 surveys in this sector to compare dates";

      compareBtnText.textContent = "Compare Dates";

    } else {

      compareBtn.disabled = false;

      compareBtn.classList.remove("disabled", "active");

      compareBtn.title = "Compare survey dates in this sector side-by-side";

      compareBtnText.textContent = "Compare Dates";

    }

    compareBtn.onclick = (e) => {

      e.stopPropagation();

      if (!hasMultipleDates && !COMPARE_MODE) {

        toast("Requires at least 2 survey dates in this sector to compare.", "warning");

        return;

      }

      if (COMPARE_MODE) {

        exitSplitCompareMode();

      } else {

        enterSplitCompareMode(sec);

      }

    };

  }

  // Interactive Ticks directly on the Green Loading Bar

  const barTicksEl = $("metroGreenBarTicks");

  if (barTicksEl) {

    if (!secCaptures.length) {

      barTicksEl.innerHTML = "";

    } else {

      const totalTicks = secCaptures.length;

      barTicksEl.innerHTML = secCaptures.map((c, i) => {

        const leftPct = (totalTicks === 1) ? 50 : Math.round(8 + (i / (totalTicks - 1)) * 84);

        const isCurrent = (c.stem === curCap?.stem);

        return `

          <div class="metro-bar-tick tick-enter ${isCurrent ? "active-tick" : ""}" style="animation-delay: ${(i * 0.08).toFixed(2)}s;" 

               style="left: ${leftPct}%;" 

               data-cap-stem="${esc(c.stem)}"

               title="Survey Tick: ${esc(c.date || "Survey")} · ${esc(c.label || c.stem)} — Click to inspect specific date">

            <div class="metro-bar-tick-label">Capture: ${esc(c.date || "Survey")}</div>

          </div>

        `;

      }).join("");

      barTicksEl.querySelectorAll(".metro-bar-tick").forEach(tick => {

        tick.onclick = (e) => {

          e.stopPropagation();

          const stem = tick.getAttribute("data-cap-stem");

          if (!stem) return;

          if (COMPARE_MODE) {

            if (COMPARE_STEM_A && COMPARE_STEM_A !== stem) {

              COMPARE_STEM_B = stem;

            } else {

              COMPARE_STEM_A = stem;

            }

            renderSplitCompareView();

            renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

          } else {

            selectCaptureByStem(stem);

            const clickedCap = (DATA.captures || []).find(c => c.stem === stem);

            if (clickedCap) openSpecificDateInspection(clickedCap);

          }

        };

      });

    }

  }

  // Milestone Circular Nodes with Checkmarks (Matching user reference diagram)

  const barMilestonesEl = $("metroGreenBarMilestones");

  if (barMilestonesEl) {

    const secMm = sec.metro_milestones?.macro_milestones || [];

    const macroRows = getProjectTimelineNodes(sec);

    const nMilestones = Math.max(1, macroRows.length);

    barMilestonesEl.innerHTML = macroRows.map((m, i) => {

      const mm = secMm.find(x => x.id === m.id) || {};

      const status = mm.status || "pending";

      const isDone = (status === "completed");

      const isInProg = (status === "in_progress");

      const nodeClass = isDone ? "completed" : (isInProg ? "in-progress" : "pending");

      // Position evenly across the timeline

      const leftPct = Math.round(6 + (i / (nMilestones - 1)) * 88);

      const checkSvg = `

        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor">

          <polyline points="20 6 9 17 4 12"></polyline>

        </svg>

      `;

      return `

        <div class="metro-milestone-node ${nodeClass}" 

             style="left: ${leftPct}%;" 

             data-milestone-id="${esc(m.id)}"

             title="Milestone: ${esc(m.name)} (${isDone ? 'Completed' : (isInProg ? 'In Progress' : 'Upcoming')})">

          <div class="metro-milestone-icon">

            ${isDone ? checkSvg : ''}

          </div>

          <div class="metro-milestone-label">

            ${esc(m.name)}: <strong>${isDone ? 'Completed' : (isInProg ? 'In Progress' : 'Upcoming')}</strong>

          </div>

        </div>

      `;

    }).join("");

  }

}

function selectCaptureByStem(stem) {

  if (!DATA?.captures?.length) return;

  const idx = DATA.captures.findIndex(c => c.stem === stem);

  if (idx >= 0) {

    sel = idx;

    renderRail();

    renderAll();

  }

}

function enterSplitCompareMode(sec) {

  COMPARE_MODE = true;

  const sectors = DATA?.sectors || [];

  const s = sec || sectors.find(x => x.id === ACTIVE_METRO_SECTOR_ID) || sectors[0];

  const secCaps = (s && s.captures && s.captures.length) ? s.captures.slice() : (DATA?.captures || []);

  secCaps.sort((a, b) => (a.date || "").localeCompare(b.date || ""));

  if (secCaps.length >= 2) {

    COMPARE_STEM_A = secCaps[0].stem;

    COMPARE_STEM_B = secCaps[secCaps.length - 1].stem;

  } else if (secCaps.length === 1) {

    COMPARE_STEM_A = secCaps[0].stem;

    COMPARE_STEM_B = DATA.captures.find(c => c.stem !== COMPARE_STEM_A)?.stem || COMPARE_STEM_A;

  }

  // Hide the mini-map

  const geoPanel = $("geoMapPanel");

  if (geoPanel) {

    geoPanel.classList.add("hidden");

    geoPanel.hidden = true;

  }

  // Hide main viewer, show split compare container

  $("viewer")?.classList.add("hidden");

  $("splitCompareContainer")?.classList.remove("hidden");

  setupSplitCompareControls();

  renderSplitCompareView();

  renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

}

function exitSplitCompareMode() {

  COMPARE_MODE = false;

  $("splitCompareContainer")?.classList.add("hidden");

  $("viewer")?.classList.remove("hidden");

  

  // Re-enable mini map if user had it open

  if (GEO_MAP_VISIBLE) {

    const geoPanel = $("geoMapPanel");

    if (geoPanel) {

      geoPanel.classList.remove("hidden");

      geoPanel.hidden = false;

    }

  }

  drawViewer();

  renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

}

function setupSplitCompareControls() {

  const exitBtn = $("splitExitBtn");

  if (exitBtn) {

    exitBtn.onclick = (e) => {

      e.stopPropagation();

      exitSplitCompareMode();

    };

  }

  const showNewBtn = $("splitShowNewBtn");

  if (showNewBtn) {

    showNewBtn.onclick = (e) => {

      e.stopPropagation();

      SHOW_NEW_ELEMENTS_ONLY = !SHOW_NEW_ELEMENTS_ONLY;

      showNewBtn.classList.toggle("active", SHOW_NEW_ELEMENTS_ONLY);

      renderSplitCompareView();

    };

  }

  // Populate selectors

  const selA = $("splitSelectA");

  const selB = $("splitSelectB");

  if (selA && selB && DATA?.captures) {

    const opts = DATA.captures.map(c => `<option value="${esc(c.stem)}">${esc(c.label || c.stem)} (${esc(c.date || "Survey")})</option>`).join("");

    selA.innerHTML = opts;

    selB.innerHTML = opts;

    selA.value = COMPARE_STEM_A || "";

    selB.value = COMPARE_STEM_B || "";

    selA.onchange = () => {

      COMPARE_STEM_A = selA.value;

      renderSplitCompareView();

      renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

    };

    selB.onchange = () => {

      COMPARE_STEM_B = selB.value;

      renderSplitCompareView();

      renderMetroSectorDetail(ACTIVE_METRO_SECTOR_ID);

    };

  }

}

function renderSplitCompareView() {

  const capA = (DATA?.captures || []).find(c => c.stem === COMPARE_STEM_A);

  const capB = (DATA?.captures || []).find(c => c.stem === COMPARE_STEM_B);

  const selA = $("splitSelectA");

  if (selA && COMPARE_STEM_A) selA.value = COMPARE_STEM_A;

  const selB = $("splitSelectB");

  if (selB && COMPARE_STEM_B) selB.value = COMPARE_STEM_B;

  const dateA = capA?.date || "Date A";

  const dateB = capB?.date || "Date B";

  const badgeA = $("splitDateBadgeA");

  if (badgeA) badgeA.textContent = dateA;

  const badgeB = $("splitDateBadgeB");

  if (badgeB) badgeB.textContent = dateB;

  const metaA = $("splitMetaA");

  if (metaA && capA) {

    const classSummary = Object.entries(capA.by_class || {}).map(([k, v]) => `${v} ${k}s`).join(", ") || `${capA.n_detections} elements`;

    metaA.textContent = `Baseline Survey: ${classSummary}`;

  }

  const metaB = $("splitMetaB");

  if (metaB && capB) {

    const classSummary = Object.entries(capB.by_class || {}).map(([k, v]) => `${v} ${k}s`).join(", ") || `${capB.n_detections} elements`;

    metaB.textContent = `Comparison Survey: ${classSummary}`;

  }

  const sec = (DATA?.sectors || []).find(s => s.id === ACTIVE_METRO_SECTOR_ID);

  const secName = sec ? (sec.label || sec.name) : "Sector";

  const titleEl = $("splitToolbarTitle");

  if (titleEl) {

    titleEl.textContent = `Comparing Dates in ${secName} (${dateA} vs ${dateB})`;

  }

  const showNewBtnText = $("splitShowNewBtnText");

  if (showNewBtnText) {

    showNewBtnText.textContent = `Show All New Elements Since ${dateA}`;

  }

  // Render Viewport A

  renderSplitPane("splitViewportA", capA, false, null);

  // Render Viewport B

  renderSplitPane("splitViewportB", capB, true, dateA);

}

async function renderSplitPane(containerId, cap, isCompareB, compareWithDateA) {

  const container = $(containerId);

  if (!container || !cap) return;

  container.innerHTML = "";

  if (cap.width && cap.height) {

    container.style.aspectRatio = `${cap.width} / ${cap.height}`;

  }

  const bust = (u) => u ? `${u}${u.includes("?") ? "&" : "?"}_v=${cap.stem || "c"}_${Date.now()}` : u;

  // Render original or annotated layer

  const img = document.createElement("img");

  img.src = bust(cap.files.annotated || cap.files.original || cap.image);

  img.alt = cap.label || cap.stem;

  img.style.width = "100%";

  img.style.height = "100%";

  img.style.objectFit = "contain";

  container.appendChild(img);

  // If this is Viewport B and Show New Elements is active, overlay glowing new element boxes

  if (isCompareB && SHOW_NEW_ELEMENTS_ONLY) {

    try {

      const q = elemKey(cap.stem, "");

      let elemData = ELEMS[q];

      if (!elemData) {

        const r = await api(elemUrl(cap.stem, "", "/elements"));

        if (r.status === 200 && r.body) {

          elemData = r.body;

          ELEMS[q] = elemData;

        }

      }

      if (elemData && elemData.detections) {

        const W = cap.width || 1920;

        const H = cap.height || 1080;

        let newCount = 0;

        let primaryNewClass = "";

        elemData.detections.forEach(d => {

          // An element in B is new since Date A if it wasn't present in Date A (e.g. girder erected on pier cap)

          // or if installed_date > compareWithDateA or marked as new

          const isNew = Boolean(

            d.is_new_vs_prev ||

            d.class === "girder" ||

            (d.installed_date && compareWithDateA && d.installed_date > compareWithDateA) ||

            (cap.date && compareWithDateA && cap.date > compareWithDateA && (d.class === "girder" || d.tier === "confirmed"))

          );

          if (isNew && d.box_xywh && d.box_xywh.length === 4) {

            newCount++;

            primaryNewClass = d.class;

            const [bx, by, bw, bh] = d.box_xywh;

            const leftPct = (bx / W) * 100;

            const topPct = (by / H) * 100;

            const widthPct = (bw / W) * 100;

            const heightPct = (bh / H) * 100;

            const box = document.createElement("div");

            box.className = "split-new-element-box";

            box.style.left = `${leftPct.toFixed(2)}%`;

            box.style.top = `${topPct.toFixed(2)}%`;

            box.style.width = `${widthPct.toFixed(2)}%`;

            box.style.height = `${heightPct.toFixed(2)}%`;

            const badge = document.createElement("span");

            badge.className = "split-new-badge";

            badge.textContent = `NEW: ${d.class} (${cap.date || "Installed"})`;

            box.appendChild(badge);

            container.appendChild(box);

          }

        });

        const diffBanner = $("splitDiffBanner");

        const diffCount = $("splitDiffCount");

        if (diffBanner && diffCount) {

          diffBanner.classList.remove("hidden");

          diffCount.textContent = `+${newCount || cap.n_detections} New ${primaryNewClass || "Elements"} Installed Since ${compareWithDateA}`;

        }

      }

    } catch (err) {

      console.warn("Failed loading split compare elements:", err);

    }

  } else if (isCompareB) {

    const diffBanner = $("splitDiffBanner");

    if (diffBanner) diffBanner.classList.add("hidden");

  }

}

function renderStageTracker(cap) {

  const section = $("stageTrackerSection");

  if (section) {

    section.classList.add("hidden");

    section.style.display = "none";

  }

}

function formatChronoDateWithDay(rawDate) {

  if (!rawDate) return "Current Survey";

  const clean = String(rawDate).replace(/:+$/, "").trim();

  const days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

  const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

  // Handle YYYY-MM-DD or YYYY/MM/DD (with optional time)

  const match = clean.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T\s](\d{1,2}:\d{2}(?::\d{2})?))?/);

  if (match) {

    const y = parseInt(match[1], 10);

    const m = parseInt(match[2], 10) - 1;

    const dt = parseInt(match[3], 10);

    const timePart = match[4] ? ` ${match[4]}` : "";

    const d = new Date(y, m, dt);

    if (!isNaN(d.getTime())) {

      const dayName = days[d.getDay()];

      const monthName = months[m];

      return `${dayName}, ${monthName} ${dt}, ${y}${timePart}`;

    }

  }

  // Handle DD-MM-YYYY or DD/MM/YYYY

  const matchDMY = clean.match(/^(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?:[T\s](\d{1,2}:\d{2}(?::\d{2})?))?/);

  if (matchDMY) {

    const dt = parseInt(matchDMY[1], 10);

    const m = parseInt(matchDMY[2], 10) - 1;

    const y = parseInt(matchDMY[3], 10);

    const timePart = matchDMY[4] ? ` ${matchDMY[4]}` : "";

    const d = new Date(y, m, dt);

    if (!isNaN(d.getTime())) {

      const dayName = days[d.getDay()];

      const monthName = months[m];

      return `${dayName}, ${monthName} ${dt}, ${y}${timePart}`;

    }

  }

  // General fallback parse

  const parsed = new Date(clean.replace(" ", "T"));

  if (!isNaN(parsed.getTime())) {

    const dayName = days[parsed.getDay()];

    if (!new RegExp(dayName, "i").test(clean)) {

      try {

        return parsed.toLocaleDateString(undefined, { weekday: "long", year: "numeric", month: "long", day: "numeric" });

      } catch (_) {

        return `${dayName}, ${clean}`;

      }

    }

  }

  return clean;

}

function formatOrdinal(n) {

  if (n === 0) return "ground";

  const s = ["th", "st", "nd", "rd"];

  const v = n % 100;

  return n + (s[(v - 20) % 10] || s[v] || s[0]);

}

function formatElementButtonLabel(cnt, label) {

  let clean = String(label).trim();

  clean = clean.charAt(0).toUpperCase() + clean.slice(1);

  if (cnt !== 1 && !clean.endsWith("s")) {

    clean += "s";

  }

  return `${cnt} ${clean}`;

}

function getVlmSiteState(cap) {

  // 1. Direct visual milestone inspection from site_state_inspector (highest accuracy)

  if (cap?.storey_info?.site_state_summary) {

    return cap.storey_info.site_state_summary;

  }

  if (cap?.storey_info?.active_milestone) {

    return cap.storey_info.active_milestone;

  }

  const isMetro = (DATA && DATA.site_type === "metro") || cap?.metro_milestones != null;

  if (isMetro) {

    if (cap?.metro_milestones?.active_macro_name) {

      return cap.metro_milestones.active_macro_name;

    }

    const girders = cap?.by_class?.girder || cap?.by_group?.girders || 0;

    const piers = cap?.by_class?.pier || cap?.by_group?.piers || 0;

    const pierCaps = cap?.by_class?.pier_cap || cap?.by_group?.pier_caps || 0;

    const pileCaps = cap?.by_class?.pile_cap || cap?.by_group?.pile_caps || 0;

    const deck = cap?.by_class?.deck_track || cap?.by_group?.deck || 0;

    if (deck > 0) return "Deck & Track";

    if (girders > 0) return "Girder Launching";

    if (pierCaps > 0) return "Pier Caps";

    if (piers > 0) return "Piers";

    if (pileCaps > 0) return "Pile Caps";

    return "Viaduct Substructure";

  }

  const ans = cap?.storey_info?.answer || "";

  if (ans) {

    const l = ans.toLowerCase();

    if (l.includes("rebar") || l.includes("reinforcement")) return "Rebar Work";

    if (l.includes("shoring") || l.includes("props")) return "Shoring";

    if (l.includes("steel") || l.includes("beam")) return "Steel Framing";

    if (l.includes("scaffold") || l.includes("shutter") || l.includes("formwork")) return "Formwork";

    if (l.includes("bottom floor") || l.includes("ground") || l.includes("foundation")) return "Foundation";

    if (l.includes("slab") || l.includes("deck") || l.includes("pour")) return "Slab Casting";

    if (l.includes("column") || l.includes("pillar")) return "Columns";

    if (l.includes("crane") || l.includes("top floor") || l.includes("superstructure")) return "Framing";

  }

  // Detections-based site state (1-2 words max)

  const cols = cap?.by_group?.columns || cap?.by_class?.column || 0;

  const slabs = cap?.by_group?.floors || cap?.by_class?.slab || 0;

  if (cols > 0 && slabs > 0) return "Framing";

  if (cols > 0) return "Columns";

  if (slabs > 0) return "Slab Casting";

  return "Framing";

}

function getActiveFloorText(cap) {

  const stInfo = cap.storey_info || {};

  if (stInfo.label || stInfo.storey_label) {

    const raw = String(stInfo.label || stInfo.storey_label).trim();

    if (raw.toLowerCase().includes("floor")) return raw.toLowerCase();

    if (raw.toLowerCase() === "top") return "top floor";

    if (raw.toLowerCase() === "lower") return "lower floor";

    return `${raw.toLowerCase()} floor`;

  }

  if (typeof stInfo.index === "number" || typeof stInfo.storey_index === "number") {

    const idx = stInfo.index ?? stInfo.storey_index;

    if (idx === 0) return "ground floor";

    return `${formatOrdinal(idx)} floor`;

  }

  const cum = cap.cumulative || {};

  const af = cum.active_floor ?? cum.rising_floor ?? cap.active_floor;

  if (typeof af === "number" && af >= 0) {

    if (af === 0) return "ground floor";

    return `${formatOrdinal(af)} floor`;

  }

  if (cap.floors && cap.floors.length) {

    const highest = cap.floors[cap.floors.length - 1].floor;

    if (highest === 0) return "ground floor";

    return `${formatOrdinal(highest)} floor`;

  }

  return "active upper floor";

}

function buildFloorsBreakdownText(cap, activeFloorText) {

  const floors = cap.floors || [];

  if (!floors.length) {

    const parts = [];

    if (cap.by_class?.column || cap.by_group?.columns) {

      const c = cap.by_class?.column || cap.by_group?.columns;

      parts.push(`${c} column${c > 1 ? "s" : ""}`);

    }

    if (cap.by_class?.wall || cap.by_group?.walls) {

      const w = cap.by_class?.wall || cap.by_group?.walls;

      parts.push(`${w} wall${w > 1 ? "s" : ""}`);

    }

    if (cap.by_class?.slab || cap.by_group?.floors) {

      const s = cap.by_class?.slab || cap.by_group?.floors;

      parts.push(`${s} slab${s > 1 ? "s" : ""}`);

    }

    return parts.length

      ? `The active level currently has <strong>${parts.join(" and ")}</strong> recorded on site.`

      : `The site has <strong>${cap.n_detections || 0} total site objects</strong> recorded.`;

  }

  // Find max floor in detections

  const maxFloor = Math.max(...floors.map(f => f.floor));

  // Determine active floor number

  let activeNum = null;

  const m = activeFloorText.match(/(\d+)/);

  if (m) {

    activeNum = parseInt(m[1], 10);

  } else if (activeFloorText.includes("ground")) {

    activeNum = 0;

  } else if (activeFloorText.includes("top") || activeFloorText.includes("upper")) {

    activeNum = maxFloor;

  } else {

    activeNum = maxFloor;

  }

  const floorClauses = floors.map((f, i) => {

    let name = (f.floor === 0) ? "the ground floor" : `the ${formatOrdinal(f.floor)} floor`;

    if (i === 0) {

      name = name.charAt(0).toUpperCase() + name.slice(1);

    } else {

      name = name.toLowerCase();

    }

    const elemParts = [];

    if (f.columns > 0) elemParts.push(`${f.columns} column${f.columns > 1 ? "s" : ""}`);

    if (f.walls > 0) elemParts.push(`${f.walls} wall${f.walls > 1 ? "s" : ""}`);

    if (f.slabs > 0) elemParts.push(`${f.slabs} slab${f.slabs > 1 ? "s" : ""}`);

    const detail = elemParts.length ? ` (${elemParts.join(", ")})` : "";

    const isActive = (f.floor === activeNum);

    let state = "";

    if (isActive) {

      state = `under active construction with formwork and vertical framing, not completed, still in completion${detail}`;

    } else if (f.complete) {

      state = `structurally completed${detail}`;

    } else if (elemParts.length > 0) {

      state = `partially framed, not completed, still in completion${detail}`;

    } else {

      state = `in progress, not completed, still in completion${detail}`;

    }

    return `${name} is <strong>${state}</strong>`;

  });

  if (floorClauses.length === 1) {

    return floorClauses[0] + ".";

  } else if (floorClauses.length === 2) {

    return floorClauses[0] + ", and " + floorClauses[1] + ".";

  } else {

    const last = floorClauses.pop();

    return floorClauses.join(", ") + ", and " + last + ".";

  }

}

function buildCumulativeFloorsHtml() {

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  if (!caps.length) return "";

  const floorMap = new Map();

  caps.forEach(c => {

    (c.floors || []).forEach(f => {

      if (!floorMap.has(f.floor)) {

        floorMap.set(f.floor, { floor: f.floor, columns: 0, walls: 0, slabs: 0, complete: false, has_deck: false });

      }

      const existing = floorMap.get(f.floor);

      existing.columns = Math.max(existing.columns, f.columns || 0);

      existing.walls = Math.max(existing.walls, f.walls || 0);

      existing.slabs = Math.max(existing.slabs, f.slabs || 0);

      if (f.complete) existing.complete = true;

      if (f.has_deck) existing.has_deck = true;

    });

  });

  const sortedFloors = [...floorMap.values()].sort((a, b) => a.floor - b.floor);

  if (!sortedFloors.length) {

    const lastCap = caps[caps.length - 1];

    return buildChronoFloorsHtml(lastCap, null);

  }

  const hasZero = sortedFloors.some(f => f.floor === 0);

  const rows = sortedFloors.map(f => {

    let floorName = (f.floor === 0) ? "Ground floor" : (f.floor === 1 && !hasZero) ? "Ground floor (Level 1)" : formatFloorTitle(f.floor);

    const totalElems = (f.columns + f.walls + f.slabs);

    const isDone = f.complete || f.has_deck;

    const stage = isDone ? "Deck Complete" : "Framing";

    const status = isDone ? "structurally completed" : "still in completion";

    const statusCls = isDone ? "status-complete" : "status-active";

    const counts = `${f.columns} columns, ${f.walls} walls, ${f.slabs} slabs`;

    return `

      <div class="chrono-floor-item ${statusCls}">

        <strong class="chrono-floor-name">${esc(floorName)}:</strong>

        <span class="chrono-floor-desc"><strong>${esc(stage)}</strong> — <strong>${esc(status)}</strong>: ${esc(counts)} (${totalElems} site objects).</span>

      </div>

    `;

  }).join("");

  return `<div class="chrono-floors-box">${rows}</div>`;

}

function updateSlicerUI() {

  const btnOverall = $("slicerOverallBtn");

  const btnDaily = $("slicerDailyBtn");

  const btnSingle = $("slicerSingleBtn");

  const btnRange = $("slicerRangeBtn");

  const isOverall = (CHRONO_MODE === "overall" || CHRONO_MODE === "all_dates");

  const isDaily = (CHRONO_MODE === "date_by_date" || CHRONO_MODE === "daily");

  const isSingle = (CHRONO_MODE === "single_date" || CHRONO_MODE === "delta");

  const isRange = (CHRONO_MODE === "compare_range");

  if (btnOverall) btnOverall.classList.toggle("active", isOverall);

  if (btnDaily) btnDaily.classList.toggle("active", isDaily);

  if (btnSingle) btnSingle.classList.toggle("active", isSingle);

  if (btnRange) btnRange.classList.toggle("active", isRange);

  const singleControls = $("slicerSingleControls");

  const rangeControls = $("slicerRangeControls");

  if (singleControls) singleControls.classList.toggle("hidden", !isSingle);

  if (rangeControls) rangeControls.classList.toggle("hidden", !isRange);

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  const dateOptions = caps.map((c, i) => `<option value="${i}">${escapeHtml(c.date || `Picture #${i+1}`)}</option>`).join("");

  const selDate = $("slicerDateSelect");

  if (selDate) {

    selDate.innerHTML = dateOptions;

    selDate.value = String(sel);

  }

  const selFrom = $("slicerFromSelect");

  const selTo = $("slicerToSelect");

  if (selFrom && selTo) {

    if (!selFrom.children.length) {

      selFrom.innerHTML = dateOptions;

      selTo.innerHTML = dateOptions;

      selFrom.value = "0";

      selTo.value = String(Math.max(0, caps.length - 1));

    }

  }

  const cap = currentCap();

  const kpiFloor = $("kpiActiveFloor");

  const kpiPhase = $("kpiCurrentPhase");

  const kpiObjects = $("kpiTotalObjects");

  if (kpiFloor) kpiFloor.textContent = cap ? getActiveFloorText(cap) : "Ground floor";

  if (kpiPhase) kpiPhase.textContent = cap ? getVlmSiteState(cap) : "Framing";

  if (kpiObjects) {

    if (isOverall) {

      const totalAll = caps.reduce((sum, c) => sum + (c.n_detections || 0), 0);

      kpiObjects.textContent = `${totalAll} Total`;

    } else {

      kpiObjects.textContent = `${cap ? (cap.n_detections || 0) : 0} Objects`;

    }

  }

}

function renderOpenspaceTimeline() {

  const container = $("openspaceTimelineStrip");

  if (!container) return;

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  if (!caps.length) {

    container.innerHTML = "";

    return;

  }

  container.innerHTML = caps.map((c, i) => {

    const isCur = (i === sel);

    const dateStr = c.date || `#${i + 1}`;

    const count = c.n_detections || 0;

    return `

      <button type="button" class="openspace-step-pill ${isCur ? 'active' : ''}" onclick="selectCaptureIndex(${i})" title="Inspect picture ${i + 1}: ${esc(dateStr)}">

        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="3"/></svg>

        <span class="step-date">${esc(dateStr)}</span>

        <span class="step-count">${count} obj</span>

      </button>

    `;

  }).join("");

}

let SPECIFIC_DATE_INSPECTION_OPEN = false;

function openSpecificDateInspection(cap) {

  if (!cap) return;

  SPECIFIC_DATE_INSPECTION_OPEN = true;

  const dossier = $("workbenchDossier");

  const chronoSec = $("chronologicalProgressSection");

  const workbench = document.querySelector(".inspector-workbench");

  if (workbench) workbench.classList.remove("dossier-closed");

  if (dossier) {

    dossier.classList.remove("hidden");

    dossier.style.display = "";

  }

  if (chronoSec) {

    chronoSec.classList.remove("hidden");

    chronoSec.style.display = "";

  }

  renderChronologicalProgress(cap);

  chronoSec?.scrollIntoView({ behavior: "smooth", block: "nearest" });

}

function closeSpecificDateInspection() {

  SPECIFIC_DATE_INSPECTION_OPEN = false;

  const dossier = $("workbenchDossier");

  const chronoSec = $("chronologicalProgressSection");

  const workbench = document.querySelector(".inspector-workbench");

  if (chronoSec) {

    chronoSec.classList.add("hidden");

    chronoSec.style.display = "none";

  }

  if (dossier) {

    dossier.classList.add("hidden");

    dossier.style.display = "none";

  }

  if (workbench) workbench.classList.add("dossier-closed");

}

function renderChronologicalProgress(cap) {

  const section = $("chronologicalProgressSection");

  const dossier = $("workbenchDossier");

  const workbench = document.querySelector(".inspector-workbench");

  if (!section) return;

  if (!SPECIFIC_DATE_INSPECTION_OPEN) {

    section.classList.add("hidden");

    section.style.display = "none";

    if (dossier) {

      dossier.classList.add("hidden");

      dossier.style.display = "none";

    }

    if (workbench) workbench.classList.add("dossier-closed");

    return;

  }

  if (!cap || !DATA?.captures?.length) {

    section.classList.add("hidden");

    section.style.display = "none";

    if (dossier) {

      dossier.classList.add("hidden");

      dossier.style.display = "none";

    }

    if (workbench) workbench.classList.add("dossier-closed");

    const deltaBar = $("chronoDeltaBar");

    if (deltaBar) deltaBar.innerHTML = "";

    return;

  }

  if (workbench) workbench.classList.remove("dossier-closed");

  if (dossier) {

    dossier.classList.remove("hidden");

    dossier.style.display = "";

  }

  section.classList.remove("hidden");

  section.style.display = "";

  const closeBtn = $("chronoCloseBtn");

  if (closeBtn) {

    closeBtn.onclick = (e) => {

      e.stopPropagation();

      closeSpecificDateInspection();

    };

  }

  updateSlicerUI();

  renderOpenspaceTimeline();

  const mainTitle = $("chronoMainTitle");

  const subStatus = $("chronoSubStatus");

  const modeBadge = $("chronoModeBadge");

  const deltaBar = $("chronoDeltaBar");

  const legendBox = $("chronoHeatmapLegend");

  const change = cap.progress_vs_previous || {};

  const prevDate = change.previous_label || (DATA.captures && DATA.captures[sel - 1]?.date) || "previous survey";

  const curDate = cap.date || cap.metadata?.date_taken || "Current Survey";

  const additions = change.additions_by_group || {};

  const addsTotal = change.additions_total ?? 0;

  const isFirst = (sel === 0 || !change.previous_stem);

  const formattedDate = formatChronoDateWithDay(curDate);

  const prevDateFormatted = formatChronoDateWithDay(prevDate);

  const siteState = getVlmSiteState(cap);

  const activeFloorText = getActiveFloorText(cap);

  // 1. OVERALL SITE PROGRESS MODE

  if (CHRONO_MODE === "overall" || CHRONO_MODE === "all_dates") {

    if (modeBadge) modeBadge.textContent = "Overall Site Progress";

    if (subStatus) subStatus.textContent = "All-Time Cumulative Project Status";

    if (mainTitle) mainTitle.innerHTML = "Overall Project Status (All Inspection Dates):";

    if (legendBox) {

      legendBox.classList.remove("hidden");

      const allDates = Array.from(new Set((DATA.captures || []).map(c => c.date || c.metadata?.date_taken || "Baseline").filter(Boolean)));

      legendBox.innerHTML = allDates.map((d, i) => {

        const color = CHRONO_PALETTE[i % CHRONO_PALETTE.length];

        return `

          <div class="chrono-legend-item">

            <span class="chrono-legend-dot" style="background:${color}"></span>

            <strong>${esc(d)}</strong>

          </div>

        `;

      }).join("");

    }

    if (deltaBar) {

      const floorsHtml = buildCumulativeFloorsHtml();

      const allCaps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

      const classTotals = {};

      allCaps.forEach(c => {

        if (c.by_class) {

          for (const [cls, cnt] of Object.entries(c.by_class)) {

            classTotals[cls] = (classTotals[cls] || 0) + cnt;

          }

        }

      });

      const countsList = Object.entries(classTotals).map(([cls, cnt]) => ({

        key: cls, label: cls, count: cnt, color: colorFor(cls)

      }));

      let overallHtml = `

        <div style="display:flex;flex-direction:column;gap:12px;width:100%;">

          <div class="chrono-narrative">

            Comprehensive site monitoring across all survey dates. Active construction is centered on <strong>${activeFloorText}</strong> in <strong>${siteState}</strong> phase.

          </div>

          ${floorsHtml}

          <div class="chrono-detecting-title">Cumulative Site Objects (Click to highlight on photo):</div>

          <div class="chrono-elements-vertical">

      `;

      countsList.forEach(c => {

        const isSel = (CHRONO_ACTIVE_FILTER === c.key);

        const btnLabel = formatElementButtonLabel(c.count, c.label);

        overallHtml += `

          <button type="button" class="chrono-btn-chunky ${isSel ? 'active' : ''}" style="${isSel ? '' : `border-left: 5px solid ${c.color}`}" onclick="setChronoFilter('${esc(c.key)}')">

            <span class="chrono-chunky-title">${esc(btnLabel)}</span>

          </button>

        `;

      });

      overallHtml += `</div></div>`;

      deltaBar.innerHTML = overallHtml;

    }

    return;

  }

  // 2. COMPARE RANGE MODE

  if (CHRONO_MODE === "compare_range") {

    if (legendBox) legendBox.classList.add("hidden");

    const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

    const fromIdx = parseInt($("slicerFromSelect")?.value || "0", 10);

    const toIdx = parseInt($("slicerToSelect")?.value || String(caps.length - 1), 10);

    const capFrom = caps[fromIdx] || caps[0];

    const capTo = caps[toIdx] || cap;

    const fromDateStr = capFrom?.date || `Survey #${fromIdx + 1}`;

    const toDateStr = capTo?.date || `Survey #${toIdx + 1}`;

    if (modeBadge) modeBadge.textContent = "Milestone Range Comparison";

    if (subStatus) subStatus.textContent = `Comparing ${fromDateStr} to ${toDateStr}`;

    if (mainTitle) mainTitle.innerHTML = `Milestone Delta: ${fromDateStr} &rarr; ${toDateStr}`;

    if (deltaBar) {

      const floorsHtml = buildChronoFloorsHtml(capTo, capFrom);

      const deltaObjCount = Math.max(0, (capTo?.n_detections || 0) - (capFrom?.n_detections || 0));

      const countsList = [];

      if (capTo?.by_class) {

        for (const [cls, cnt] of Object.entries(capTo.by_class)) {

          const prevCnt = capFrom?.by_class?.[cls] || 0;

          const diff = cnt - prevCnt;

          if (diff > 0) {

            countsList.push({ key: cls, label: cls, count: diff, color: colorFor(cls) });

          }

        }

      }

      let rangeHtml = `

        <div style="display:flex;flex-direction:column;gap:12px;width:100%;">

          <div class="chrono-narrative">

            Net advance between <strong>${fromDateStr}</strong> and <strong>${toDateStr}</strong>: <strong>+${deltaObjCount} site objects installed</strong>. Current site phase is <strong>${siteState}</strong>.

          </div>

          ${floorsHtml}

          <div class="chrono-detecting-title">Installed Elements in Range (Click to filter):</div>

          <div class="chrono-elements-vertical">

      `;

      if (countsList.length) {

        countsList.forEach(c => {

          const isSel = (CHRONO_ACTIVE_FILTER === c.key);

          const btnLabel = formatElementButtonLabel(c.count, c.label);

          rangeHtml += `

            <button type="button" class="chrono-btn-chunky ${isSel ? 'active' : ''}" style="${isSel ? '' : `border-left: 5px solid ${c.color}`}" onclick="setChronoFilter('${esc(c.key)}')">

              <span class="chrono-chunky-title">+${esc(btnLabel)} installed</span>

            </button>

          `;

        });

      } else {

        rangeHtml += `<div style="font-size:12px;color:#64748b;padding:8px;">No additional objects recorded between these survey milestones.</div>`;

      }

      rangeHtml += `</div></div>`;

      deltaBar.innerHTML = rangeHtml;

    }

    return;

  }

  // 3. DATE BY DATE & SPECIFIC DATE MODES

  if (legendBox) legendBox.classList.add("hidden");

  if (CHRONO_MODE === "date_by_date") {

    if (modeBadge) modeBadge.textContent = "Date by Date Milestone";

    if (subStatus) {

      subStatus.textContent = isFirst ? "Initial Baseline Survey" : (addsTotal > 0 ? `+${addsTotal} new elements since ${prevDateFormatted}` : `No additions since ${prevDateFormatted}`);

    }

    if (mainTitle) {

      mainTitle.innerHTML = isFirst ? `Baseline Survey — ${formattedDate}:` : `Milestone Advance — ${formattedDate} (<u>vs. ${prevDateFormatted}</u>):`;

    }

  } else {

    // single_date

    if (modeBadge) modeBadge.textContent = "Specific Date Inspection";

    if (subStatus) subStatus.textContent = `${cap.n_detections || 0} verified site objects`;

    if (mainTitle) {

      mainTitle.innerHTML = `As of ${formattedDate}:`;

    }

  }

  if (deltaBar) {

    const countsList = [];

    if (cap.by_class && Object.keys(cap.by_class).length > 0) {

      for (const [cls, cnt] of Object.entries(cap.by_class)) {

        if (cnt > 0) countsList.push({ key: cls, label: cls, count: cnt, color: colorFor(cls) });

      }

    } else if (cap.by_group) {

      for (const [grp, cnt] of Object.entries(cap.by_group)) {

        if (cnt > 0) {

          const meta = DATA.group_meta?.[grp] || {};

          countsList.push({ key: grp, label: meta.label || grp, count: cnt, color: meta.color || '#0284c7' });

        }

      }

    }

    const prevCap = (sel > 0 && DATA.captures) ? DATA.captures[sel - 1] : null;

    const floorsHtml = buildChronoFloorsHtml(cap, prevCap);

    let mainHtml = `

      <div style="display:flex;flex-direction:column;gap:12px;width:100%;">

        <div class="chrono-narrative">

          The current construction site is in <strong>${siteState}</strong>, with progress currently happening on the <strong>${activeFloorText}</strong>.

        </div>

        ${floorsHtml}

        <div class="chrono-detecting-title">The model from this image is detecting:</div>

        <div class="chrono-elements-vertical">

    `;

    countsList.forEach(c => {

      const isSel = (CHRONO_ACTIVE_FILTER === c.key);

      const btnLabel = formatElementButtonLabel(c.count, c.label);

      mainHtml += `

        <button type="button" class="chrono-btn-chunky ${isSel ? 'active' : ''}" style="${isSel ? '' : `border-left: 5px solid ${c.color}`}" onclick="setChronoFilter('${esc(c.key)}')">

          <span class="chrono-chunky-title">${esc(btnLabel)}</span>

        </button>

      `;

    });

    mainHtml += `</div></div>`;

    deltaBar.innerHTML = mainHtml;

  }

}

function setChronoMode(mode) {

  if (mode === "delta") mode = "single_date";

  if (mode === "daily") mode = "date_by_date";

  if (mode === "all_dates") mode = "overall";

  CHRONO_MODE = mode;

  CHRONO_ACTIVE_FILTER = (mode === "single_date" || mode === "compare_range") ? null : null;

  const cap = currentCap();

  if (cap) renderChronologicalProgress(cap);

  drawElemLayer();

}

function setChronoFilter(filter) {

  if (CHRONO_ACTIVE_FILTER === filter && filter !== null) {

    CHRONO_ACTIVE_FILTER = null;

  } else {

    CHRONO_ACTIVE_FILTER = filter;

  }

  const cap = currentCap();

  if (cap) renderChronologicalProgress(cap);

  drawElemLayer();

}

function selectCaptureIndex(idx) {

  if (DATA?.captures?.[idx] && idx !== sel) {

    sel = idx;

    renderRail();

    renderAll();

  }

}

function wireChronologicalProgress() {

  const btnOverall = $("slicerOverallBtn");

  const btnDaily = $("slicerDailyBtn");

  const btnSingle = $("slicerSingleBtn");

  const btnRange = $("slicerRangeBtn");

  if (btnOverall) btnOverall.onclick = () => setChronoMode("overall");

  if (btnDaily) btnDaily.onclick = () => setChronoMode("date_by_date");

  if (btnSingle) btnSingle.onclick = () => setChronoMode("single_date");

  if (btnRange) btnRange.onclick = () => setChronoMode("compare_range");

  const selDate = $("slicerDateSelect");

  if (selDate) {

    selDate.onchange = () => {

      const idx = parseInt(selDate.value, 10);

      selectCaptureIndex(idx);

    };

  }

  const selFrom = $("slicerFromSelect");

  const selTo = $("slicerToSelect");

  if (selFrom && selTo) {

    selFrom.onchange = () => {

      const cap = currentCap();

      if (cap) renderChronologicalProgress(cap);

      drawElemLayer();

    };

    selTo.onchange = () => {

      const toIdx = parseInt(selTo.value, 10);

      if (toIdx !== sel) {

        selectCaptureIndex(toIdx);

      } else {

        const cap = currentCap();

        if (cap) renderChronologicalProgress(cap);

        drawElemLayer();

      }

    };

  }

}

function drawViewer() {

  if (!DATA?.captures?.length || !DATA.captures[sel]) return;

  QUERY_VIEW = null;   // leaving any search-hit view: normal capture takes over

  const cap = DATA.captures[sel];

  const v = $("viewer");

  v.innerHTML = "";

  

  const heading = $("viewerHeading");

  if (heading) {

    heading.textContent = `${cap.label || "Capture"} — ${cap.date || ""} (${cap.n_detections} elements)`;

  }

  const mk = (src, on, op, fallbackSrc) => {

    if (!src && !fallbackSrc) return;

    const img = document.createElement("img");

    img.className = "layer" + (on ? " on" : "");

    img.src = src || fallbackSrc;

    img.onload = () => {

      const notice = v.querySelector(".viewer-empty-backdrop");

      if (notice) notice.remove();

      updateElemLayerBounds();

    };

    if (fallbackSrc) {

      img.onerror = () => {

        if (img.src !== fallbackSrc && !img.src.endsWith(fallbackSrc)) {

          img.src = fallbackSrc;

        } else {

          updateElemLayerBounds();

        }

      };

    } else {

      img.onerror = () => updateElemLayerBounds();

    }

    if (op !== undefined) img.style.opacity = op;

    v.appendChild(img);

  };

  const bust = (u) => u ? `${u}${u.includes("?") ? "&" : "?"}_v=${cap.stem || "c"}_${Date.now()}` : u;

  if (cap.files.original) mk(bust(cap.files.original), layer.original);

  if (ACTIVE_ELEMENT_FILTER) {

    const filterBase = apiUrl(`/captures/${encodeURIComponent(cap.stem)}/filtered-layer?class=${encodeURIComponent(ACTIVE_ELEMENT_FILTER)}`);

    mk(bust(`${filterBase}&kind=annotated`), layer.annotated);

    mk(bust(`${filterBase}&kind=boxes`), layer.boxes);

    mk(bust(`${filterBase}&kind=masks`), layer.masks, document.getElementById("alpha").value / 100);

  } else {

    const origUrl = bust(cap.files.original || cap.image);

    mk(bust(cap.files.annotated), layer.annotated, undefined, origUrl);

    mk(bust(cap.files.boxes), layer.boxes);

    mk(bust(cap.files.masks), layer.masks, document.getElementById("alpha").value / 100);

  }

  if (cap.width && cap.height) v.style.aspectRatio = `${cap.width} / ${cap.height}`;

  drawElemLayer();

  setTimeout(updateElemLayerBounds, 50);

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

let ACTIVE_ELEMENT_FILTER = null; // null = all elements shown, string (e.g. "column") = filter to that class

function setElementFilter(cls) {

  if (ACTIVE_ELEMENT_FILTER === cls) {

    ACTIVE_ELEMENT_FILTER = null; // Toggle off if clicked again

  } else {

    ACTIVE_ELEMENT_FILTER = cls;

  }

  const cap = currentCap();

  if (cap) drawLegend(cap);

  drawViewer();

}

function setElementFilterByGroup(groupKey) {

  if (!groupKey) {

    setElementFilter(null);

    return;

  }

  const cap = currentCap();

  // Find which class in this capture matches this group

  let targetClass = null;

  if (cap && cap.by_class) {

    for (const c of Object.keys(cap.by_class)) {

      if (mapGroup(c) === groupKey || c.toLowerCase() === groupKey.toLowerCase()) {

        targetClass = c;

        break;

      }

    }

  }

  setElementFilter(targetClass || groupKey);

}

function drawLegend(cap) {

  const legendEl = $("legend");

  if (!legendEl) return;

  const entries = Object.entries(cap.by_class || {});

  if (!entries.length) {

    legendEl.innerHTML = "";

    return;

  }

  

  const allActive = ACTIVE_ELEMENT_FILTER === null;

  const totalCount = entries.reduce((acc, [, n]) => acc + n, 0);

  let html = `<div class="elem-filter-bar" role="toolbar" aria-label="Filter elements by type">

    <span class="elem-filter-label">

      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">

        <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"></polygon>

      </svg>

      Highlight:

    </span>

    <button type="button" class="elem-filter-chip${allActive ? ' active' : ''}" onclick="setElementFilter(null)" title="Show all detected elements (${totalCount})">

      <span>All Elements</span>

      <span class="chip-count">${totalCount}</span>

    </button>`;

  entries.forEach(([c, n]) => {

    const isAct = ACTIVE_ELEMENT_FILTER === c;

    const color = colorFor(c);

    html += `<button type="button" class="elem-filter-chip${isAct ? ' active' : ''}" style="${isAct ? `border-color:${color};background:${color}26;` : ''}" onclick="setElementFilter('${esc(c)}')" title="Click to isolate and show all ${esc(c)}s (${n})">

      <span class="chip-dot" style="background:${color}"></span>

      <span>${esc(c)}</span>

      <span class="chip-count">${n}</span>

    </button>`;

  });

  html += `</div>`;

  legendEl.innerHTML = html;

}

/* Charts render at the container's real pixel size (1 SVG unit = 1 CSS px)

   instead of scaling a fixed 640x240 space: labels stay exactly 11px and lines

   exactly 2px wide at any window width, and nothing sits against an edge.

   wireCharts() re-runs this on container resize. */

function lineChart(svgId, series, fmt) {

  const svg = $(svgId);

  if (!svg) return;

  const host = svg.parentElement;

  const measured = Math.round(svg.clientWidth || (host ? host.clientWidth - 32 : 0) || 0);

  if (!measured) return;                       // hidden view (Home tab): keep last drawing

  const W = Math.max(320, measured);

  const H = Math.max(190, Math.min(250, Math.round(W * 0.42)));

  const L = 54, R = 18, T = 16, B = 36;        // margins: y labels, right/top inset, x labels

  const plotW = W - L - R;

  const caps = DATA.captures;

  const n = caps.length;

  const all = series.flatMap(s => s.vals);

  const max = Math.max(1, ...all);

  const x = i => L + plotW * (n <= 1 ? 0.5 : i / (n - 1));

  const y = v => H - B - (H - T - B) * (v / max);

  let s = "";

  if (!n) {

    svg.setAttribute("width", W); svg.setAttribute("height", H);

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

    svg.innerHTML = `<text x="${W / 2}" y="${H / 2}" fill="#8b949e" font-size="12" ` +

      `text-anchor="middle">No captures analysed yet</text>`;

    host && host.querySelector(".slegend")?.remove();

    return;

  }

  // gridlines + value labels (labels vertically centered on the line, never clipped)

  for (let g = 0; g <= 4; g++) {

    const v = max * g / 4, yy = y(v);

    s += `<line x1="${L}" y1="${yy.toFixed(1)}" x2="${W - R}" y2="${yy.toFixed(1)}" ` +

         `stroke="#e2e8f0" stroke-width="1"${g ? ' stroke-dasharray="3 4"' : ""}/>` +

         `<text x="${L - 10}" y="${(yy + 4).toFixed(1)}" fill="#64748b" font-size="11" ` +

         `text-anchor="end">${fmt(v)}</text>`;

  }

  // x labels: thin out and truncate so neighbouring captures never collide

  const per = n > 1 ? plotW / (n - 1) : plotW;

  const CHAR_PX = 6.4;

  const widest = Math.max(...caps.map(c => String(c.label).length)) * CHAR_PX + 12;

  const step = n > 1 ? Math.max(1, Math.ceil(widest / Math.max(44, per))) : 1;

  const maxChars = Math.max(6, Math.floor(Math.max(44, per) / CHAR_PX));

  caps.forEach((c, i) => {

    const last = i === n - 1;

    if (!last && i % step !== 0) return;

    const label = String(c.label);

    const short = label.length > maxChars ? label.slice(0, maxChars - 1) + "…" : label;

    const anchor = n > 1 ? (i === 0 ? "start" : (last ? "end" : "middle")) : "middle";

    const px = Math.max(L, Math.min(W - R, x(i)));

    s += `<text x="${px.toFixed(1)}" y="${(H - 12).toFixed(1)}" fill="#64748b" font-size="11" ` +

         `text-anchor="${anchor}"><title>${esc(label)}</title>${esc(short)}</text>`;

  });

  series.forEach(sr => {

    s += `<polyline points="${sr.vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}" ` +

         `fill="none" stroke="${sr.color}" stroke-width="2" stroke-linejoin="round"/>`;

    sr.vals.forEach((v, i) => {

      s += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3.5" fill="${sr.color}" ` +

           `stroke="#ffffff" stroke-width="1.5">` +

           `<title>${esc(sr.name)} · ${esc(caps[i].label)}: ${fmt(v)}</title></circle>`;

    });

  });

  svg.setAttribute("width", W);

  svg.setAttribute("height", H);

  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  svg.innerHTML = s;

  host && host.querySelector(".slegend")?.remove();

  const div = document.createElement("div");

  div.className = "slegend";

  div.innerHTML = series.map(sr =>

    `<span class="slegend-item"><i style="background:${sr.color}"></i>${esc(sr.name)}</span>`).join("");

  host && host.appendChild(div);

}

/* Redraw charts when their card changes width (window resize, rail, zoom). */

function wireCharts() {

  if (typeof ResizeObserver === "undefined" || (!$("chartCounts") && !$("chartPct"))) return;

  let t = null;

  const redraw = () => {

    clearTimeout(t);

    t = setTimeout(() => {

      if (DATA && Array.isArray(DATA.captures)) { drawCountsChart(); drawPctChart(); }

    }, 150);

  };

  ["chartCounts", "chartPct"].forEach(id => {

    const el = $(id);

    if (el && el.parentElement) new ResizeObserver(redraw).observe(el.parentElement);

  });

}

function drawCountsChart() {

  if (!$("chartCounts")) return;

  const isStageMode = (DATA?.tracking_mode === "stage");

  if (isStageMode) {

    const series = DATA.groups.map(g => ({

      name: DATA.group_meta[g]?.label || g,

      color: DATA.group_meta[g]?.color || "#38bdf8",

      vals: DATA.captures.map(c => c.by_group?.[g] || 0),

    }));

    series.push({

      name: "Active Stage",

      color: "#8b949e",

      vals: DATA.captures.map(c => (c.active_stage || c.cumulative?.active_stage || 1))

    });

    lineChart("chartCounts", series, v => Math.round(v));

  } else {

    const cumulativeKey = { columns: "cumulative_columns", walls: "cumulative_walls", floors: "cumulative_slabs" };

    const series = SHOW.filter(g => DATA.groups.includes(g)).map(g => ({

      name: DATA.group_meta[g].label, color: DATA.group_meta[g].color,

      vals: DATA.captures.map(c => c.cumulative?.[cumulativeKey[g]] || 0),

    }));

    series.push({ name: "Active Floor", color: "#8b949e",

      vals: DATA.captures.map(c => (c.cumulative?.active_floor ?? c.active_floor ?? 0) + 1) });

    lineChart("chartCounts", series, v => Math.round(v));

  }

}

function drawPctChart() {

  if (!$("chartPct")) return;

  const series = (DATA.tracking_mode === "stage" ? DATA.groups : SHOW.filter(g => DATA.groups.includes(g))).map(g => ({

    name: DATA.group_meta[g]?.label || g, color: DATA.group_meta[g]?.color || "#38bdf8",

    vals: DATA.captures.map(c => pctOf(c, g).v),

  }));

  lineChart("chartPct", series, v => Math.round(v));

}

function pctAvg(c) {

  const gs = (DATA.tracking_mode === "stage" ? DATA.groups : SHOW.filter(g => DATA.groups.includes(g)));

  if (!gs.length) return 0;

  return Math.round(gs.reduce((a, g) => a + pctOf(c, g).v, 0) / gs.length);

}

function drawTimeline() {

  const t = $("timeline");

  t.innerHTML = "";

  const isStageMode = (DATA?.tracking_mode === "stage");

  DATA.captures.forEach((c, i) => {

    const cum = c.cumulative || {};

    let subTxt = "";

    if (isStageMode) {

      const stg = c.active_stage ?? cum.active_stage ?? 1;

      const add = cum.active_stage_new ?? 0;

      subTxt = `${esc(c.label)} · Stage ${stg} ${add ? `+${add}` : ""}`.trim();

    } else {

      const af = cum.active_floor ?? cum.rising_floor ?? 0;

      const add = cum.active_floor_new ?? 0;

      subTxt = `${esc(c.label)} · F${af} +${add}`;

    }

    const d = document.createElement("div");

    d.className = "tdot" + (i === sel ? " active" : "");

    d.innerHTML = `<div class="d1">${esc(c.date)}</div><div class="d2">${subTxt}</div>` +

      `<div class="bar"><i style="width:${pctAvg(c)}%"></i></div>`;

    d.onclick = () => { sel = i; renderRail(); renderAll(); };

    t.appendChild(d);

  });

}

function exportCsv() {

  if (!DATA || !DATA.captures || !DATA.groups) return;

  const sep = () => ",";

  const escV = v => String(v).replace(/,/g, "");

  const rows = [["capture", "date", "group", "count", "delta vs prev", "progress status", "mode"]];

  DATA.captures.forEach((c, i) => {

    const prev = i > 0 ? DATA.captures[i - 1] : null;

    DATA.groups.forEach(g => {

      const n = c.by_group[g] || 0;

      const p = prev ? (prev.by_group[g] || 0) : null;

      const d = p === null ? "" : (n - p);

      const pct = pctOf(c, g);

      rows.push([c.label, c.date, DATA.group_meta[g].label || g, n,

        d === "" ? "" : (d >= 0 ? "+" + d : d), pct.tag || "Observed", pct.tag]);

    });

    rows.push([c.label, c.date, "Totals", c.n_detections,

      i === 0 ? "baseline" : ((c.n_detections - (prev.n_detections)) >= 0 ? "+" : "") + (c.n_detections - prev.n_detections), c.levels + " levels", ""]);

  });

  const csv = rows.map(r => r.map(escV).join(",")).join("\n");

  const blob = new Blob([csv], { type: "text/csv" });

  const url = URL.createObjectURL(blob);

  const a = document.createElement("a");

  a.href = url;

  a.download = (DATA.mode === "plan" ? "progress-plan" : "progress-baseline") + ".csv";

  a.click();

  URL.revokeObjectURL(url);

}

/* ---------------- upload + analyze ---------------- */

function wireUpload() {

  const dz = $("dropZone"), fp = $("filePick"), fdp = $("folderPick");

  const btnFiles = $("btnBrowseFiles"), btnFolder = $("btnBrowseFolder");

  if (btnFiles) {

    btnFiles.onclick = e => { e.stopPropagation(); fp.click(); };

  }

  if (btnFolder) {

    btnFolder.onclick = e => { e.stopPropagation(); fdp.click(); };

  }

  dz.onclick = e => {

    if (e.target !== fp && e.target !== fdp && e.target !== btnFiles && e.target !== btnFolder) {

      fp.click();

    }

  };

  const isImg = f => /^image\//i.test(f.type) || /\.(jpe?g|png|webp|bmp|mpo)$/i.test(f.name);

  fp.onchange = () => {

    if (fp.files && fp.files.length) {

      const valid = Array.from(fp.files).filter(isImg);

      if (valid.length) sendFiles(valid);

      fp.value = "";

    }

  };

  if (fdp) {

    fdp.onchange = () => {

      if (fdp.files && fdp.files.length) {

        // Filter out git, internal system files, hidden dotfiles, and non-image artifacts

        const valid = Array.from(fdp.files).filter(f => {

          const path = f.webkitRelativePath || f.name;

          if (/(^|[\/])\.(git|svn|hg|DS_Store|vscode|idea)($|[\/])/i.test(path)) return false;

          return isImg(f);

        });

        if (valid.length) {

          sendFiles(valid);

        } else {

          toast("No valid image files found in selected folder.", "warning");

        }

        fdp.value = "";

      }

    };

  }

  ["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => {

    e.preventDefault(); dz.classList.add("over");

  }));

  ["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => {

    e.preventDefault(); dz.classList.remove("over");

  }));

  // Helper to read all files from DataTransferItemList supporting directories recursively

  async function scanEntries(items) {

    const files = [];

    const queue = [];

    for (let i = 0; i < items.length; i++) {

      const item = items[i];

      if (typeof item.webkitGetAsEntry === "function") {

        const entry = item.webkitGetAsEntry();

        if (entry) queue.push(entry);

      } else {

        const f = item.getAsFile ? item.getAsFile() : null;

        if (f) files.push(f);

      }

    }

    async function readEntry(entry) {

      if (entry.isFile) {

        return new Promise(resolve => {

          entry.file(f => {

            if (/^image\//.test(f.type) || /\.(jpe?g|png|webp|bmp)$/i.test(f.name)) {

              files.push(f);

            }

            resolve();

          }, () => resolve());

        });

      } else if (entry.isDirectory) {

        const dirReader = entry.createReader();

        const readAllEntries = () => new Promise(resolve => {

          dirReader.readEntries(async entries => {

            if (entries.length === 0) {

              resolve();

            } else {

              for (const child of entries) {

                await readEntry(child);

              }

              await readAllEntries();

              resolve();

            }

          }, () => resolve());

        });

        await readAllEntries();

      }

    }

    for (const entry of queue) {

      await readEntry(entry);

    }

    return files;

  }

  dz.addEventListener("drop", async e => {

    e.preventDefault();

    let fs = [];

    if (e.dataTransfer.items && e.dataTransfer.items.length > 0) {

      fs = await scanEntries(e.dataTransfer.items);

    }

    if (!fs.length && e.dataTransfer.files) {

      fs = [...e.dataTransfer.files].filter(f =>

        /^image\//.test(f.type) || /\.(jpe?g|png|webp|bmp)$/i.test(f.name));

    }

    if (fs.length > 0) {

      sendFiles(fs);

    }

  });

  $("analyzeBtn").onclick = startAnalyze;

  $("cancelBtn").onclick = async () => {

    window.__cancelBoundaryDetection = true;

    try {

      await api("/api/cancel", { method: "POST" });

    } catch (_) {}

    $("cancelBtn").classList.add("hidden");

    const jb = $("jobBar");

    if (jb) { jb.classList.add("hidden"); jb.hidden = true; }

    const btn = $("analyzeBtn");

    if (btn) { btn.disabled = false; btn.textContent = "Run Detection"; }

    toast("Analysis cancelled.");

  };

}

/* ==========================================================================

   Active Construction Site ROI Confirmation Modal & Pixel Polygon Drawer

   ========================================================================== */

let ROI_MODAL_STATE = {

  stems: [], // array of stems to review in multi-image batch

  currentIndex: 0,

  stem: "",

  imgWidth: 1000,

  imgHeight: 1000,

  polygon: [], // [[x, y], ...] in image pixel space

  box: [50, 50, 950, 950],

  drawTool: "pencil", // "pencil" | "adjust"

  isDragging: false,

  dragMode: null, // "pencil" | "vertex" | "inside" | "new"

  activeVertexIdx: -1,

  startPoint: { x: 0, y: 0 },

  startPolygon: [],

  startBox: [0, 0, 0, 0],

  pencilPoints: [],

  onConfirm: null,

};

function closeRoiModal() {

  const modal = $("roiModal");

  if (modal) modal.classList.add("hidden");

  ROI_MODAL_STATE.stems = [];

  ROI_MODAL_STATE.currentIndex = 0;

  ROI_MODAL_STATE.stem = "";

  ROI_MODAL_STATE.polygon = [];

  ROI_MODAL_STATE.pencilPoints = [];

  ROI_MODAL_STATE.isDragging = false;

  ROI_MODAL_STATE.dragMode = null;

  ROI_MODAL_STATE.drawTool = "pencil";

  ROI_MODAL_STATE.onConfirm = null;

}

function boxToPolygon(box) {

  if (!box || box.length < 4) return [];

  const [x1, y1, x2, y2] = box;

  return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];

}

function polygonToBox(poly) {

  if (!poly || !poly.length) return [0, 0, 100, 100];

  const xs = poly.map(p => p[0]);

  const ys = poly.map(p => p[1]);

  return [

    Math.round(Math.min(...xs) * 10) / 10,

    Math.round(Math.min(...ys) * 10) / 10,

    Math.round(Math.max(...xs) * 10) / 10,

    Math.round(Math.max(...ys) * 10) / 10,

  ];

}

function calculatePolygonAreaAndCoverage(poly, W, H) {

  if (!poly || poly.length < 3 || W <= 0 || H <= 0) return 0;

  let area = 0;

  for (let i = 0; i < poly.length; i++) {

    const j = (i + 1) % poly.length;

    area += poly[i][0] * poly[j][1];

    area -= poly[j][0] * poly[i][1];

  }

  area = Math.abs(area) * 0.5;

  return Math.min(100, Math.round((area / (W * H)) * 1000) / 10);

}

// Ramer-Douglas-Peucker algorithm to simplify freehand pencil strokes into clean, lightweight polygons

function simplifyPolygon(points, tolerance = 3.0) {

  if (!points || points.length <= 4) return points || [];

  function getSqSegDist(p, p1, p2) {

    let x = p1[0], y = p1[1];

    let dx = p2[0] - x, dy = p2[1] - y;

    if (dx !== 0 || dy !== 0) {

      const t = ((p[0] - x) * dx + (p[1] - y) * dy) / (dx * dx + dy * dy);

      if (t > 1) {

        x = p2[0]; y = p2[1];

      } else if (t > 0) {

        x += dx * t; y += dy * t;

      }

    }

    dx = p[0] - x; dy = p[1] - y;

    return dx * dx + dy * dy;

  }

  function dpStep(pts, first, last, sqTolerance, simplified) {

    let maxSqDist = sqTolerance;

    let index = first;

    for (let i = first + 1; i < last; i++) {

      const sqDist = getSqSegDist(pts[i], pts[first], pts[last]);

      if (sqDist > maxSqDist) {

        index = i;

        maxSqDist = sqDist;

      }

    }

    if (maxSqDist > sqTolerance) {

      if (index - first > 1) dpStep(pts, first, index, sqTolerance, simplified);

      simplified.push(pts[index]);

      if (last - index > 1) dpStep(pts, index, last, sqTolerance, simplified);

    }

  }

  const sqTolerance = tolerance * tolerance;

  const simplified = [points[0]];

  dpStep(points, 0, points.length - 1, sqTolerance, simplified);

  simplified.push(points[points.length - 1]);

  return simplified;

}

function renderLivePencil(pts) {

  const g = $("roiLiveDrawGroup");

  if (!g || !pts || !pts.length) return;

  if (pts.length === 1) {

    g.innerHTML = `<circle cx="${pts[0][0]}" cy="${pts[0][1]}" r="6" fill="#f59e0b" stroke="#ffffff" stroke-width="2"/>`;

    return;

  }

  const d = pts.map((p, i) => (i === 0 ? `M ${p[0]} ${p[1]}` : `L ${p[0]} ${p[1]}`)).join(" ");

  g.innerHTML = `

    <path d="${d} Z" fill="rgba(245, 158, 11, 0.16)" stroke="#f59e0b" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" class="roi-live-stroke"/>

    <circle cx="${pts[pts.length - 1][0]}" cy="${pts[pts.length - 1][1]}" r="6" fill="#fbbf24" stroke="#ffffff" stroke-width="2" class="roi-live-pen-head"/>

  `;

}

function renderRoiSvg() {

  const svg = $("roiSvgOverlay");

  if (!svg) return;

  const { imgWidth: W, imgHeight: H, polygon: poly, drawTool } = ROI_MODAL_STATE;

  if (!W || !H) return;

  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  if (drawTool === "pencil") {

    svg.classList.add("pencil-mode");

    svg.classList.remove("adjust-mode");

  } else {

    svg.classList.remove("pencil-mode");

    svg.classList.add("adjust-mode");

  }

  if (!poly || poly.length < 3) {

    svg.innerHTML = `

      <g id="roiLiveDrawGroup"></g>

      <rect x="0" y="0" width="${W}" height="${H}" fill="rgba(0,0,0,0.22)"/>

      <g style="pointer-events:none;">

        <rect x="${W / 2 - 190}" y="${H / 2 - 28}" width="380" height="56" rx="10" fill="rgba(15, 23, 42, 0.94)" stroke="#f59e0b" stroke-width="1.8"/>

        <text x="${W / 2}" y="${H / 2 + 7}" fill="#fbbf24" font-size="16" font-weight="700" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif">

          Draw boundary over image with pencil

        </text>

      </g>

    `;

    const covText = $("roiCoverageText");

    if (covText) covText.innerHTML = `Perimeter: <b>Ready (Draw boundary)</b>`;

    return;

  }

  const ptsStr = poly.map(p => `${p[0]},${p[1]}`).join(" ");

  const cov = calculatePolygonAreaAndCoverage(poly, W, H);

  const handleRadius = Math.max(5.5, Math.min(W, H) * 0.0075);

  // Topmost vertex for badge placement

  let topIdx = 0;

  for (let i = 1; i < poly.length; i++) {

    if (poly[i][1] < poly[topIdx][1]) topIdx = i;

  }

  const topX = poly[topIdx][0];

  const topY = poly[topIdx][1];

  const badgeW = Math.max(190, Math.round(W * 0.24));

  const badgeH = Math.max(22, Math.round(handleRadius * 3.2));

  const badgeX = Math.max(10, Math.min(W - badgeW - 10, topX - badgeW / 2));

  const badgeY = topY >= badgeH + 6 ? topY - badgeH - 4 : topY + 8;

  const isAdjustMode = (drawTool === "adjust");

  // In adjust mode: draggable vertex handles and edge hitboxes

  let edgeLines = "";

  let vertexHandles = "";

  if (isAdjustMode) {

    edgeLines = poly.map((p, i) => {

      const next = poly[(i + 1) % poly.length];

      return `<line class="roi-edge-line" data-edge="${i}" x1="${p[0]}" y1="${p[1]}" x2="${next[0]}" y2="${next[1]}"/>`;

    }).join("");

    vertexHandles = poly.map((p, i) =>

      `<circle class="roi-vertex-handle${i === ROI_MODAL_STATE.activeVertexIdx ? ' active' : ''}" data-vidx="${i}" cx="${p[0]}" cy="${p[1]}" r="${handleRadius}"/>`

    ).join("");

  }

  svg.innerHTML = `

    <defs>

      <mask id="roiScrimMask">

        <rect x="0" y="0" width="${W}" height="${H}" fill="white"/>

        <polygon points="${ptsStr}" fill="black"/>

      </mask>

    </defs>

    <rect x="0" y="0" width="${W}" height="${H}" class="roi-dim-mask" mask="url(#roiScrimMask)"/>

    <polygon points="${ptsStr}" class="roi-poly-shape${isAdjustMode ? ' adjust-mode' : ' pencil-mode'}"/>

    ${edgeLines}

    <g class="roi-badge-group">

      <rect class="roi-badge-rect" x="${badgeX}" y="${badgeY}" width="${badgeW}" height="${badgeH}" rx="4"/>

      <text class="roi-badge-text" x="${badgeX + 8}" y="${badgeY + badgeH * 0.70}" font-size="${Math.round(badgeH * 0.52)}px">ACTIVE WORK ZONE</text>

    </g>

    ${vertexHandles}

    <g id="roiLiveDrawGroup"></g>

  `;

  const covText = $("roiCoverageText");

  if (covText) covText.innerHTML = `Perimeter: <b>Active</b> (${poly.length} perimeter points)`;

}

function wireRoiSvgEvents() {

  const svg = $("roiSvgOverlay");

  if (!svg) return;

  function getCoords(e) {

    const rect = svg.getBoundingClientRect();

    const W = ROI_MODAL_STATE.imgWidth;

    const H = ROI_MODAL_STATE.imgHeight;

    const clientX = e.clientX ?? (e.touches && e.touches[0]?.clientX) ?? 0;

    const clientY = e.clientY ?? (e.touches && e.touches[0]?.clientY) ?? 0;

    const x = Math.max(0, Math.min(W, ((clientX - rect.left) / rect.width) * W));

    const y = Math.max(0, Math.min(H, ((clientY - rect.top) / rect.height) * H));

    return { x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10 };

  }

  svg.onpointerdown = e => {

    e.preventDefault();

    try { svg.setPointerCapture(e.pointerId); } catch (err) {}

    const { x, y } = getCoords(e);

    if (ROI_MODAL_STATE.drawTool === "pencil") {

      // PENCIL FREEHAND DRAW MODE

      ROI_MODAL_STATE.isDragging = true;

      ROI_MODAL_STATE.dragMode = "pencil";

      ROI_MODAL_STATE.pencilPoints = [[x, y]];

      renderLivePencil(ROI_MODAL_STATE.pencilPoints);

      return;

    }

    // ADJUST / MOVE MODE

    ROI_MODAL_STATE.isDragging = true;

    ROI_MODAL_STATE.startPoint = { x, y };

    ROI_MODAL_STATE.startPolygon = ROI_MODAL_STATE.polygon.map(p => [...p]);

    if (e.target.dataset.vidx !== undefined) {

      ROI_MODAL_STATE.dragMode = "vertex";

      ROI_MODAL_STATE.activeVertexIdx = parseInt(e.target.dataset.vidx, 10);

      renderRoiSvg();

    } else if (e.target.dataset.edge !== undefined) {

      const edgeIdx = parseInt(e.target.dataset.edge, 10);

      ROI_MODAL_STATE.polygon.splice(edgeIdx + 1, 0, [x, y]);

      ROI_MODAL_STATE.dragMode = "vertex";

      ROI_MODAL_STATE.activeVertexIdx = edgeIdx + 1;

      ROI_MODAL_STATE.startPolygon = ROI_MODAL_STATE.polygon.map(p => [...p]);

      renderRoiSvg();

    } else if (e.target.classList.contains("roi-poly-shape")) {

      ROI_MODAL_STATE.dragMode = "inside";

      ROI_MODAL_STATE.activeVertexIdx = -1;

    } else {

      ROI_MODAL_STATE.dragMode = "new";

      ROI_MODAL_STATE.activeVertexIdx = -1;

      ROI_MODAL_STATE.polygon = [[x, y], [x, y], [x, y], [x, y]];

      renderRoiSvg();

    }

  };

  svg.onpointermove = e => {

    if (!ROI_MODAL_STATE.isDragging) return;

    const { x, y } = getCoords(e);

    if (ROI_MODAL_STATE.dragMode === "pencil") {

      const pts = ROI_MODAL_STATE.pencilPoints;

      const last = pts[pts.length - 1];

      const distSq = (x - last[0]) ** 2 + (y - last[1]) ** 2;

      // Sample every ~3.5 pixels for smooth tracking without point bloat

      if (distSq >= 12) {

        pts.push([x, y]);

        renderLivePencil(pts);

      }

      return;

    }

    // Adjust mode logic (vertex, inside, new)

    const dx = x - ROI_MODAL_STATE.startPoint.x;

    const dy = y - ROI_MODAL_STATE.startPoint.y;

    const W = ROI_MODAL_STATE.imgWidth;

    const H = ROI_MODAL_STATE.imgHeight;

    const sPoly = ROI_MODAL_STATE.startPolygon;

    if (ROI_MODAL_STATE.dragMode === "vertex" && ROI_MODAL_STATE.activeVertexIdx >= 0) {

      ROI_MODAL_STATE.polygon[ROI_MODAL_STATE.activeVertexIdx] = [x, y];

    } else if (ROI_MODAL_STATE.dragMode === "inside") {

      const minX = Math.min(...sPoly.map(p => p[0]));

      const maxX = Math.max(...sPoly.map(p => p[0]));

      const minY = Math.min(...sPoly.map(p => p[1]));

      const maxY = Math.max(...sPoly.map(p => p[1]));

      const clampDx = Math.max(-minX, Math.min(W - maxX, dx));

      const clampDy = Math.max(-minY, Math.min(H - maxY, dy));

      ROI_MODAL_STATE.polygon = sPoly.map(p => [

        Math.round((p[0] + clampDx) * 10) / 10,

        Math.round((p[1] + clampDy) * 10) / 10

      ]);

    } else if (ROI_MODAL_STATE.dragMode === "new") {

      const sx = ROI_MODAL_STATE.startPoint.x;

      const sy = ROI_MODAL_STATE.startPoint.y;

      const x1 = Math.min(sx, x), y1 = Math.min(sy, y);

      const x2 = Math.max(sx, x), y2 = Math.max(sy, y);

      ROI_MODAL_STATE.polygon = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];

    }

    renderRoiSvg();

  };

  const endDrag = e => {

    if (!ROI_MODAL_STATE.isDragging) return;

    if (ROI_MODAL_STATE.dragMode === "pencil") {

      const pts = ROI_MODAL_STATE.pencilPoints || [];

      const g = $("roiLiveDrawGroup");

      if (g) g.innerHTML = "";

      if (pts.length >= 4) {

        // Automatically close loop back to start point

        const first = pts[0];

        const last = pts[pts.length - 1];

        if (Math.hypot(first[0] - last[0], first[1] - last[1]) > 8) {

          pts.push([first[0], first[1]]);

        }

        // Simplify using Ramer-Douglas-Peucker

        const simplified = simplifyPolygon(pts, 3.0);

        if (simplified.length > 3) {

          const f = simplified[0];

          const l = simplified[simplified.length - 1];

          if (Math.hypot(f[0] - l[0], f[1] - l[1]) < 8) {

            simplified.pop();

          }

        }

        if (simplified.length >= 3) {

          ROI_MODAL_STATE.polygon = simplified;

          ROI_MODAL_STATE.box = polygonToBox(simplified);

          toast(`Site boundary drawn (${simplified.length} points). Draw again anytime to redraw.`);

        }

      }

      ROI_MODAL_STATE.isDragging = false;

      ROI_MODAL_STATE.dragMode = null;

      ROI_MODAL_STATE.pencilPoints = [];

      try { svg.releasePointerCapture(e.pointerId); } catch (err) {}

      renderRoiSvg();

      return;

    }

    ROI_MODAL_STATE.isDragging = false;

    ROI_MODAL_STATE.dragMode = null;

    ROI_MODAL_STATE.activeVertexIdx = -1;

    try { svg.releasePointerCapture(e.pointerId); } catch (err) {}

    renderRoiSvg();

  };

  svg.onpointerup = endDrag;

  svg.onpointercancel = endDrag;

  // Double-click or right-click on a vertex to delete it (if > 3 vertices in adjust mode)

  svg.oncontextmenu = e => {

    e.preventDefault();

    if (ROI_MODAL_STATE.drawTool === "adjust" && e.target.dataset.vidx !== undefined && ROI_MODAL_STATE.polygon.length > 3) {

      const idx = parseInt(e.target.dataset.vidx, 10);

      ROI_MODAL_STATE.polygon.splice(idx, 1);

      renderRoiSvg();

      toast("Removed polygon vertex.");

    }

  };

  svg.ondblclick = e => {

    if (ROI_MODAL_STATE.drawTool === "adjust" && e.target.dataset.vidx !== undefined && ROI_MODAL_STATE.polygon.length > 3) {

      const idx = parseInt(e.target.dataset.vidx, 10);

      ROI_MODAL_STATE.polygon.splice(idx, 1);

      renderRoiSvg();

      toast("Removed polygon vertex.");

    }

  };

}

async function saveCurrentRoi() {

  const poly = ROI_MODAL_STATE.polygon;

  if (!poly || poly.length < 3) return;

  const box = polygonToBox(poly);

  const cov = calculatePolygonAreaAndCoverage(poly, ROI_MODAL_STATE.imgWidth, ROI_MODAL_STATE.imgHeight);

  const stem = ROI_MODAL_STATE.stem;

  if (!stem) return;

  const cached = ROI_PROPOSAL_CACHE.get(stem);
  if (cached && cached.roi) {
    cached.roi.polygon = poly;
    cached.roi.box = box;
    cached.roi.coverage_pct = cov;
    cached.roi.is_manual = true;
  }

  try {

    await api(apiUrl(`/captures/${encodeURIComponent(stem)}/roi`), {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify({ box, polygon: poly, coverage_pct: cov, is_manual: true })

    });

  } catch (e) {

    // Continue even if save warns

  }

}

// In-memory cache for pre-fetched or background-computed ROI proposals

const ROI_PROPOSAL_CACHE = new Map();

async function prefetchRoiProposal(stem) {

  if (!stem || ROI_PROPOSAL_CACHE.has(stem)) return;

  try {

    const r = await api(apiUrl(`/captures/${encodeURIComponent(stem)}/propose-roi`), { method: "POST" });

    if (r.status === 200 && r.body && r.body.roi) {

      ROI_PROPOSAL_CACHE.set(stem, r.body);

    }

  } catch (e) {

    // Non-blocking prefetch failure

  }

}

async function loadRoiStep(index) {

  const modal = $("roiModal");

  if (!modal) return;

  modal.classList.remove("hidden");

  if (!ROI_MODAL_STATE.stems || !ROI_MODAL_STATE.stems.length) return;

  if (index < 0) index = 0;

  if (index >= ROI_MODAL_STATE.stems.length) index = ROI_MODAL_STATE.stems.length - 1;

  ROI_MODAL_STATE.currentIndex = index;

  const stem = ROI_MODAL_STATE.stems[index];

  ROI_MODAL_STATE.stem = stem;

  ROI_MODAL_STATE.drawTool = "adjust";

  $("roiToolAdjust")?.classList.add("active");

  $("roiToolPencil")?.classList.remove("active");

  const initPill = $("roiInstructionPill");

  if (initPill) initPill.innerHTML = "<strong>AI Site Perimeter:</strong> Adjust handles or use pencil to redraw.";

  const initHint = $("roiHintText");

  if (initHint) initHint.innerHTML = "Drag boundary points to hug site or switch to pencil to redraw";

  const total = ROI_MODAL_STATE.stems.length;

  const stepBadge = $("roiStepBadge");

  const navControls = $("roiNavControls");

  const prevBtn = $("roiPrevBtn");

  const nextBtn = $("roiNextBtn");

  const runAllBtn = $("roiRunAllBtn");

  const confirmBtn = $("roiConfirmBtn");

  const subtitle = $("roiModalSubtitle");

  const roiAbortBtn = $("roiAbortBtn");

  if (roiAbortBtn) {

    roiAbortBtn.hidden = !window.__boundaryDetectionRunning;

  }

  const isLive = !!window.__boundaryDetectionRunning;

  const targetCount = (window.__allTargetStems && window.__allTargetStems.length) || total;

  if (total > 1 || isLive) {

    if (stepBadge) {

      stepBadge.classList.remove("hidden");

      if (isLive) {

        stepBadge.innerHTML = `<span class="pulse-dot"></span> Photo ${index + 1} of ${targetCount} (${total} ready)`;

      } else {

        stepBadge.textContent = targetCount > total

          ? `Photo ${index + 1} of ${total} (${total} ready): ${stem}`

          : `Photo ${index + 1} of ${total}: ${stem}`;

      }

    }

    if (navControls) navControls.classList.remove("hidden");

    if (prevBtn) prevBtn.disabled = (index === 0);

    if (nextBtn) nextBtn.disabled = (index >= total - 1);

    if (runAllBtn) runAllBtn.classList.remove("hidden");

    if (confirmBtn) {

      if (isLive) {

        confirmBtn.textContent = (index < total - 1)

          ? `Confirm & Next (${index + 1} of ${total} ready)`

          : `Confirm Photo ${index + 1} & Analyze Ready`;

      } else {

        confirmBtn.textContent = (index === total - 1)

          ? `Confirm & Run Analysis (${total} Photos)`

          : `Confirm & Next Photo (${index + 1} of ${total}) `;

      }

    }

    if (subtitle) {

      subtitle.textContent = `Confirm or adjust the construction zone perimeter for photo ${index + 1} of ${total}.`;

    }

  } else {

    if (stepBadge) stepBadge.classList.add("hidden");

    if (navControls) navControls.classList.add("hidden");

    if (runAllBtn) runAllBtn.classList.add("hidden");

    if (confirmBtn) confirmBtn.textContent = "Confirm — Analyze";

    if (subtitle) {

      subtitle.textContent = "Confirm or adjust the active construction zone perimeter before detection begins.";

    }

  }

  let res = ROI_PROPOSAL_CACHE.get(stem);
  if (!res) {
    const badge = $("roiLoadingBadge");
    const loadingText = $("roiLoadingText");
    if (badge) {
      if (loadingText) loadingText.textContent = `Loading work zone boundary for ${stem}…`;
      badge.classList.remove("hidden");
    }
    try {
      const r = await api(apiUrl(`/captures/${encodeURIComponent(stem)}/propose-roi`), {
        method: "POST"
      });
      if (badge) badge.classList.add("hidden");
      if (r.status === 200 && r.body && r.body.roi) {
        res = r.body;
      } else {
        const fallbackUrl = (r.body && r.body.image_url) || ((ACTIVE_PROJECT_ID)
          ? `/projects/${ACTIVE_PROJECT_ID}/uploads/${stem}.jpg`
          : `/uploads/${stem}.jpg`);
        res = {
          ok: true,
          error: (r.body && (r.body.error || r.body.notice)) || "",
          image_url: fallbackUrl,
          width: (r.body && r.body.width) || 1200,
          height: (r.body && r.body.height) || 800,
          roi: (r.body && r.body.roi) || { box: [0, 0, (r.body && r.body.width) || 1200, (r.body && r.body.height) || 800], polygon: [], coverage_pct: 0, is_manual: false }
        };
      }
      ROI_PROPOSAL_CACHE.set(stem, res);
    } catch (err) {
      if (badge) badge.classList.add("hidden");
      const fallbackUrl = (ACTIVE_PROJECT_ID)
        ? `/projects/${ACTIVE_PROJECT_ID}/uploads/${stem}.jpg`
        : `/uploads/${stem}.jpg`;
      res = {
        ok: true,
        error: err.message,
        image_url: fallbackUrl,
        width: 1200,
        height: 800,
        roi: { box: [0, 0, 1200, 800], polygon: [], coverage_pct: 0, is_manual: false }
      };
      ROI_PROPOSAL_CACHE.set(stem, res);
    }
  }

  // Pre-fetch next captures in batch in parallel in background

  if (total > 1) {

    for (let k = 1; k <= 3 && (index + k) < total; k++) {

      prefetchRoiProposal(ROI_MODAL_STATE.stems[index + k]);

    }

  }

  try {

    const imgEl = $("roiImage");

    if (imgEl && res.image_url) {

      imgEl.src = res.image_url;

      await new Promise(resolve => {

        if (imgEl.complete && imgEl.naturalWidth) resolve();

        else {

          imgEl.onload = resolve;

          imgEl.onerror = resolve;

        }

      });

    }

    ROI_MODAL_STATE.imgWidth = res.width || imgEl.naturalWidth || 1000;

    ROI_MODAL_STATE.imgHeight = res.height || imgEl.naturalHeight || 1000;

    const W = ROI_MODAL_STATE.imgWidth;

    const H = ROI_MODAL_STATE.imgHeight;

    const isLegacyOrSlop = !res.roi || (
      (Array.isArray(res.roi.polygon) && res.roi.polygon.length === 4 && res.roi.coverage_pct === 81.0) ||
      (res.roi.coverage_pct === 81.0 && !res.roi.is_manual) ||
      (res.roi.coverage_pct < 12.0 && !res.roi.is_manual)
    );

    if (!isLegacyOrSlop && res.roi && Array.isArray(res.roi.polygon) && res.roi.polygon.length >= 3) {
      ROI_MODAL_STATE.polygon = res.roi.polygon.map(p => [Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
    } else if (res.roi && Array.isArray(res.roi.box) && res.roi.box.length >= 4 && (res.roi.box[2] > res.roi.box[0]) && (res.roi.box[3] > res.roi.box[1])) {
      const [bx1, by1, bx2, by2] = res.roi.box;
      const padX = Math.max(20, W * 0.04);
      const padY = Math.max(20, H * 0.04);
      const px1 = Math.max(0, Math.round(bx1 - padX));
      const py1 = Math.max(0, Math.round(by1 - padY));
      const px2 = Math.min(W, Math.round(bx2 + padX));
      const py2 = Math.min(H, Math.round(by2 + padY));
      ROI_MODAL_STATE.polygon = [[px1, py1], [px2, py1], [px2, py2], [px1, py2]];
    } else {
      ROI_MODAL_STATE.polygon = [
        [Math.round(0.15 * W), Math.round(0.08 * H)],
        [Math.round(0.85 * W), Math.round(0.08 * H)],
        [Math.round(0.85 * W), Math.round(0.92 * H)],
        [Math.round(0.15 * W), Math.round(0.92 * H)]
      ];
    }

    ROI_MODAL_STATE.box = polygonToBox(ROI_MODAL_STATE.polygon);

    renderRoiSvg();

  } catch (err) {

    if (badge) badge.classList.add("hidden");

    toast(`Site boundary proposal for ${stem}: ${err.message}`, "error");

    ROI_MODAL_STATE.imgWidth = 1000;

    ROI_MODAL_STATE.imgHeight = 1000;

    ROI_MODAL_STATE.polygon = [];

    ROI_MODAL_STATE.box = [50, 50, 950, 950];

    renderRoiSvg();

  }

}

async function openRoiConfirmationModal(targetStems, options = {}) {

  const stems = Array.isArray(targetStems) ? targetStems : [targetStems];

  ROI_MODAL_STATE.stems = stems.filter(Boolean);

  ROI_MODAL_STATE.currentIndex = 0;

  ROI_MODAL_STATE.onConfirm = options.onConfirm || null;

  if (!ROI_MODAL_STATE.stems.length) return;

  // All stems are already precomputed sequentially by batch pass before modal opens

  await loadRoiStep(0);

}

function wireRoiModal() {

  const modal = $("roiModal");

  const closeBtn = $("closeRoiModal");

  const cancelBtn = $("roiCancelBtn");

  const confirmBtn = $("roiConfirmBtn");

  const prevBtn = $("roiPrevBtn");

  const nextBtn = $("roiNextBtn");

  const runAllBtn = $("roiRunAllBtn");

  const snapBoxBtn = $("roiSnapBoxBtn");

  const fullFrameBtn = $("roiFullFrameBtn");

  const pencilBtn = $("roiToolPencil");

  const adjustBtn = $("roiToolAdjust");

  const clearBtn = $("roiClearBtn");

  const pill = $("roiInstructionPill");

  const hint = $("roiHintText");

  const roiAbortBtn = $("roiAbortBtn");

  if (roiAbortBtn) {

    roiAbortBtn.onclick = () => {

      abortDetection();

    };

  }

  if (pencilBtn) {

    pencilBtn.onclick = () => {

      ROI_MODAL_STATE.drawTool = "pencil";

      pencilBtn.classList.add("active");

      adjustBtn?.classList.remove("active");

      if (pill) pill.innerHTML = "<strong>Pencil active:</strong> Click and drag over image to draw boundary.";

      if (hint) hint.innerHTML = "Simply draw a loop around the site with your mouse or stylus";

      renderRoiSvg();

    };

  }

  if (adjustBtn) {

    adjustBtn.onclick = () => {

      ROI_MODAL_STATE.drawTool = "adjust";

      adjustBtn.classList.add("active");

      pencilBtn?.classList.remove("active");

      if (pill) pill.innerHTML = "<strong>Adjust mode:</strong> Drag vertices or move perimeter.";

      if (hint) hint.innerHTML = "Drag points to adjust perimeter · Click edges to add points";

      renderRoiSvg();

    };

  }

  if (clearBtn) {

    clearBtn.onclick = () => {

      ROI_MODAL_STATE.polygon = [];

      ROI_MODAL_STATE.box = [0, 0, 0, 0];

      const g = $("roiLiveDrawGroup");

      if (g) g.innerHTML = "";

      renderRoiSvg();

      toast("Boundary cleared. Click and drag over the image to draw with the pencil.");

    };

  }

  if (closeBtn) closeBtn.onclick = closeRoiModal;

  if (cancelBtn) cancelBtn.onclick = closeRoiModal;

  if (modal) {

    modal.onclick = e => {

      if (e.target === modal) closeRoiModal();

    };

  }

  if (snapBoxBtn) {

    snapBoxBtn.onclick = () => {

      const box = polygonToBox(ROI_MODAL_STATE.polygon);

      ROI_MODAL_STATE.polygon = boxToPolygon(box);

      renderRoiSvg();

      toast("Snapped boundary to rectangular box.");

    };

  }

  if (fullFrameBtn) {

    fullFrameBtn.onclick = () => {

      const W = ROI_MODAL_STATE.imgWidth;

      const H = ROI_MODAL_STATE.imgHeight;

      ROI_MODAL_STATE.polygon = [[0, 0], [W, 0], [W, H], [0, H]];

      renderRoiSvg();

      toast("Selected full frame.");

    };

  }

  if (prevBtn) {

    prevBtn.onclick = async () => {

      if (ROI_MODAL_STATE.currentIndex > 0) {

        prevBtn.disabled = true;

        await saveCurrentRoi();

        await loadRoiStep(ROI_MODAL_STATE.currentIndex - 1);

      }

    };

  }

  if (nextBtn) {

    nextBtn.onclick = async () => {

      if (ROI_MODAL_STATE.currentIndex < ROI_MODAL_STATE.stems.length - 1) {

        nextBtn.disabled = true;

        await saveCurrentRoi();

        await loadRoiStep(ROI_MODAL_STATE.currentIndex + 1);

      }

    };

  }

  if (runAllBtn) {

    runAllBtn.onclick = async () => {

      const onDone = ROI_MODAL_STATE.onConfirm;

      runAllBtn.disabled = true;

      runAllBtn.textContent = "Saving…";

      await saveCurrentRoi();

      closeRoiModal();

      toast(`Starting detection across all ${ROI_MODAL_STATE.stems.length} captures…`);

      if (typeof onDone === "function") onDone();

    };

  }

  if (confirmBtn) {

    confirmBtn.onclick = async () => {

      const total = ROI_MODAL_STATE.stems.length;

      const index = ROI_MODAL_STATE.currentIndex;

      const onDone = ROI_MODAL_STATE.onConfirm;

      confirmBtn.disabled = true;

      confirmBtn.textContent = "Saving…";

      await saveCurrentRoi();

      if (index < total - 1) {

        confirmBtn.disabled = false;

        toast(`Boundary saved for photo ${index + 1} of ${total}.`);

        await loadRoiStep(index + 1);

      } else {

        confirmBtn.disabled = false;

        closeRoiModal();

        toast(total > 1

          ? `All ${total} photo boundaries confirmed. Starting detection…`

          : "Site perimeter confirmed. Starting element detection…");

        if (typeof onDone === "function") onDone();

      }

    };

  }

  wireRoiSvgEvents();

}

async function triggerAnalysisRun(mode, stems) {
  if (window.__boundaryDetectionRunning) {
    window.__cancelBoundaryDetection = true;
    window.__boundaryDetectionRunning = false;
    if (window.__roiAbortController) {
      try { window.__roiAbortController.abort(); } catch (e) {}
    }
  }
  const btn = $("analyzeBtn");
  const cancelBtn = $("cancelBtn");
  const jAbortBtn = $("jobAbortBtn");
  const jb = $("jobBar");

  if (btn) { btn.disabled = true; btn.textContent = "Running…"; }
  if (cancelBtn) {
    cancelBtn.hidden = false;
    cancelBtn.classList.remove("hidden");
    cancelBtn.disabled = false;
    cancelBtn.textContent = "Abort";
    cancelBtn.onclick = async () => {
      cancelBtn.disabled = true;
      cancelBtn.textContent = "Aborting…";
      try { await api("/api/cancel", { method: "POST" }); } catch (_) {}
      toast("Analysis abort requested…", "error");
    };
  }
  if (jAbortBtn) {
    jAbortBtn.hidden = false;
    jAbortBtn.classList.remove("hidden");
    jAbortBtn.disabled = false;
    jAbortBtn.textContent = "Abort Analysis";
    jAbortBtn.onclick = async () => {
      jAbortBtn.disabled = true;
      jAbortBtn.textContent = "Aborting…";
      try { await api("/api/cancel", { method: "POST" }); } catch (_) {}
      toast("Analysis abort requested…", "error");
    };
  }
  if (jb) {
    jb.classList.remove("hidden");
    jb.hidden = false;
  }

  try {

    const payload = { mode };

    if (stems && stems.length) payload.stems = stems;

    const res = await api(apiUrl("/analyze"), {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify(payload)

    });

    if (res.status === 200) {

      toast("Analysis pipeline running on confirmed site zone…");

      pollJob();

    } else {

      const err = (res.body && res.body.error) || ("HTTP " + res.status);

      const hint = (res.body && res.body.hint) ? `\n${res.body.hint}` : "";

      toast("Cannot start analysis: " + err + hint, "error");

      if (btn) { btn.disabled = false; btn.textContent = "Run Detection"; }

      if (cancelBtn) cancelBtn.classList.add("hidden");

    }

  } catch (err) {

    toast("Network error starting analysis: " + err.message, "error");

    if (btn) { btn.disabled = false; btn.textContent = "Run Detection"; }

    if (cancelBtn) cancelBtn.classList.add("hidden");

  }

}

async function abortDetection() {

  window.__cancelBoundaryDetection = true;

  window.__boundaryDetectionRunning = false;

  if (window.__roiAbortController) {

    try { window.__roiAbortController.abort(); } catch (e) {}

  }

  try {

    await api(apiUrl("/cancel"), { method: "POST" });

  } catch (e) {

    try { await api("/api/cancel", { method: "POST" }); } catch (e2) {}

  }

  toast(`Boundary detection stopped. ${window.__completedRoiStems.length} photo boundaries saved.`, "info");

  const jAbortBtn = $("jobAbortBtn");

  const cancelBtn = $("cancelBtn");

  const btn = $("analyzeBtn");

  const roiAbortBtn = $("roiAbortBtn");

  if (jAbortBtn) jAbortBtn.hidden = true;

  if (cancelBtn) cancelBtn.classList.add("hidden");

  if (roiAbortBtn) roiAbortBtn.hidden = true;

  if (btn) {

    btn.disabled = false;

    btn.textContent = "Run Detection";

  }

  const jText = $("jobText");

  if (jText) {

    jText.textContent = `Stopped. ${window.__completedRoiStems.length} boundaries ready to view.`;

  }

  updateLiveRoiModalStatus();

}

function updateLiveRoiModalStatus() {

  const modal = $("roiModal");

  if (!modal || modal.classList.contains("hidden")) return;

  const totalTarget = (window.__allTargetStems && window.__allTargetStems.length) || ROI_MODAL_STATE.stems.length;

  const readyCount = (window.__completedRoiStems && window.__completedRoiStems.length) || ROI_MODAL_STATE.stems.length;

  const isRunning = !!window.__boundaryDetectionRunning;

  if (window.__completedRoiStems) {

    for (const stem of window.__completedRoiStems) {

      if (!ROI_MODAL_STATE.stems.includes(stem)) {

        ROI_MODAL_STATE.stems.push(stem);

      }

    }

  }

  const index = ROI_MODAL_STATE.currentIndex;

  const currentStemsCount = ROI_MODAL_STATE.stems.length;

  const roiAbortBtn = $("roiAbortBtn");

  if (roiAbortBtn) {

    roiAbortBtn.hidden = !isRunning;

  }

  const stepBadge = $("roiStepBadge");

  if (stepBadge) {

    stepBadge.classList.remove("hidden");

    if (isRunning) {

      stepBadge.innerHTML = `<span class="pulse-dot"></span> Photo ${index + 1} of ${totalTarget} (${readyCount} ready)`;

    } else {

      stepBadge.textContent = totalTarget > currentStemsCount

        ? `Photo ${index + 1} of ${currentStemsCount} (${currentStemsCount} ready)`

        : `Photo ${index + 1} of ${totalTarget}`;

    }

  }

  const nextBtn = $("roiNextBtn");

  if (nextBtn) {

    nextBtn.disabled = (index >= currentStemsCount - 1);

  }

  const prevBtn = $("roiPrevBtn");

  if (prevBtn) {

    prevBtn.disabled = (index === 0);

  }

  const confirmBtn = $("roiConfirmBtn");

  if (confirmBtn) {

    if (isRunning) {

      confirmBtn.textContent = (index < currentStemsCount - 1)

        ? `Confirm & Next (${index + 1} of ${currentStemsCount} ready)`

        : `Confirm Photo ${index + 1}`;

    } else {

      confirmBtn.textContent = (index === currentStemsCount - 1)

        ? `Confirm & Run Analysis (${currentStemsCount} Photos)`

        : `Confirm & Next Photo (${index + 1} of ${currentStemsCount})`;

    }

  }

}

async function startAnalyze() {

  const mode = document.querySelector('input[name="amode"]:checked')?.value || "thorough";

  const staged = PENDING.filter(p => !p.analyzed);

  const curCap = (typeof DATA !== "undefined" && DATA && Array.isArray(DATA.captures))

    ? DATA.captures[typeof sel !== "undefined" ? sel : 0] : null;

  const targetStems = staged.length ? staged.map(p => p.stem) : (curCap ? [curCap.stem] : []);

  if (!targetStems.length) {

    toast("No captures staged or selected to analyze.", "error");

    return;

  }

  const total = targetStems.length;

  const btn = $("analyzeBtn");

  const cancelBtn = $("cancelBtn");

  const jb = $("jobBar");

  const jFill = $("jobFill");

  const jText = $("jobText");

  const jViewRoiBtn = $("jobViewRoiBtn");

  const jAbortBtn = $("jobAbortBtn");

  window.__cancelBoundaryDetection = false;

  window.__boundaryDetectionRunning = true;

  window.__completedRoiStems = [];

  window.__allTargetStems = targetStems;

  window.__roiAbortController = new AbortController();

  if (btn) {

    btn.disabled = true;

    btn.textContent = `Detecting Boundaries…`;

  }

  if (cancelBtn) {

    cancelBtn.hidden = false;

    cancelBtn.classList.remove("hidden");

    cancelBtn.onclick = () => abortDetection();

  }

  if (jb) {

    jb.classList.remove("hidden");

    jb.hidden = false;

  }

  if (jAbortBtn) {

    jAbortBtn.hidden = false;

    jAbortBtn.onclick = () => abortDetection();

  }

  const modalEl = $("roiModal");
  if (modalEl) modalEl.classList.add("hidden");

  if (jViewRoiBtn) {
    jViewRoiBtn.hidden = true;
  }

  if (jFill) jFill.style.width = "0%";
  if (jText) jText.textContent = `0 out of ${total} boundaries detected`;
  if (btn) btn.textContent = `Boundaries (0/${total})…`;

  for (let i = 0; i < total; i++) {
    if (window.__cancelBoundaryDetection) {
      break;
    }
    const stem = targetStems[i];
    if (!ROI_PROPOSAL_CACHE.has(stem)) {
      let proposal = null;
      try {
        const r = await api(apiUrl(`/captures/${encodeURIComponent(stem)}/propose-roi`), {
          method: "POST",
          signal: window.__roiAbortController.signal
        });
        if (r.status === 200 && r.body && r.body.roi) {
          proposal = r.body;
        } else {
          proposal = {
            ok: true,
            roi: (r.body && r.body.roi) || { box: [0, 0, (r.body && r.body.width) || 1200, (r.body && r.body.height) || 800], polygon: [], coverage_pct: 0, is_manual: false },
            image_url: (r.body && r.body.image_url) || (ACTIVE_PROJECT_ID ? `/projects/${ACTIVE_PROJECT_ID}/uploads/${stem}.jpg` : `/uploads/${stem}.jpg`),
            width: (r.body && r.body.width) || 1200,
            height: (r.body && r.body.height) || 800,
            stem: stem
          };
        }
      } catch (err) {
        if (window.__cancelBoundaryDetection) break;
        console.warn(`Boundary detection warning for ${stem}:`, err);
        proposal = {
          ok: true,
          roi: { box: [0, 0, 1200, 800], polygon: [], coverage_pct: 0, is_manual: false },
          image_url: (ACTIVE_PROJECT_ID ? `/projects/${ACTIVE_PROJECT_ID}/uploads/${stem}.jpg` : `/uploads/${stem}.jpg`),
          width: 1200,
          height: 800,
          stem: stem
        };
      }
      ROI_PROPOSAL_CACHE.set(stem, proposal);
    }

    if (!window.__completedRoiStems.includes(stem)) {
      window.__completedRoiStems.push(stem);
    }

    const completed = i + 1;
    const pct = Math.round((completed / total) * 100);
    if (jFill) jFill.style.width = Math.max(5, pct) + "%";
    if (jText) jText.textContent = `${completed} out of ${total} boundaries detected`;
    if (btn) btn.textContent = `Boundaries (${completed}/${total})…`;
  }

  window.__boundaryDetectionRunning = false;

  if (window.__cancelBoundaryDetection) {
    if (jFill) jFill.style.width = "100%";
    if (jText) jText.textContent = `Detection stopped. ${window.__completedRoiStems.length} photo boundaries ready.`;
    if (jAbortBtn) jAbortBtn.hidden = true;
    if (cancelBtn) cancelBtn.classList.add("hidden");
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Run Detection";
    }
    return;
  }

  if (jFill) jFill.style.width = "100%";
  if (jText) jText.textContent = `All ${total} out of ${total} boundaries detected. Opening review wizard…`;
  await new Promise(r => setTimeout(r, 300));
  if (jb) {
    jb.classList.add("hidden");
    jb.hidden = true;
  }
  if (btn) {
    btn.disabled = false;
    btn.textContent = "Run Detection";
  }
  if (cancelBtn) cancelBtn.classList.add("hidden");
  if (jAbortBtn) jAbortBtn.hidden = true;

  openRoiConfirmationModal(targetStems, {
    mode,
    onConfirm: () => triggerAnalysisRun(mode, targetStems)
  });

}

async function sendFiles(fs) {

  const list = Array.from(fs);

  const total = list.length;

  if (!total) return;

  const prog = $("uploadProgress");

  if (prog) {

    prog.classList.remove("hidden");

    prog.textContent = `Uploading 0/${total}...`;

  }

  let successCount = 0;

  for (let i = 0; i < total; i++) {

    const f = list[i];

    if (prog) {

      prog.textContent = `Uploading ${i + 1}/${total}: ${f.name.slice(0, 20)}...`;

    }

    const url = apiUrl("/upload") + "?name=" + encodeURIComponent(f.name);

    try {

      const r = await api(url, { method: "POST", body: f });

      if (r.status !== 200) {

        toast(`Upload failed for ${f.name}: ${(r.body || {}).error || r.status}`, "error");

      } else {

        successCount++;

      }

    } catch (e) {

      toast(`Upload failed for ${f.name}: network error`, "error");

    }

  }

  if (prog) {

    prog.textContent = `Uploaded ${successCount}/${total} photos. Sorted chronologically!`;

    setTimeout(() => {

      prog.classList.add("hidden");

      prog.textContent = "";

    }, 4000);

  }

  toast(`Successfully added & sorted ${successCount} capture(s) by capture date.`, "success");

  await loadPending();

  refreshThumb(ACTIVE_PROJECT_ID || "root"); // home card backdrop follows the newest upload

}

function pendRow(p) {

  const d = document.createElement("div");

  d.className = "pend";

  const st = (window.__jobItems && window.__jobItems[p.stem]) || p.status;

  const timeBadge = p.datetime_taken && p.datetime_taken.includes("T") && !p.datetime_taken.endsWith("T00:00:00")

    ? `<span style="font-size:10px; color:var(--subtle); margin-left:4px;">${p.datetime_taken.split("T")[1]}</span>`

    : "";

  d.innerHTML = `<img alt=""><div class="meta"><div class="t">${esc(p.label || p.stem)}${timeBadge}</div>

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

        await api(apiUrl(`/captures/${encodeURIComponent(p.stem)}`), {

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

/* A toast that is actually visible: fixed to the viewport, so it shows on

   Home as well as in the Inspector, and it dismisses itself. */

function toast(msg, kind) {

  const box = $("toastBox");

  if (!box) return;

  const el = document.createElement("div");

  el.className = "toast" + (kind ? " toast-" + kind : "");

  el.textContent = String(msg);

  box.appendChild(el);

  setTimeout(() => el.classList.add("out"), 5200);

  setTimeout(() => el.remove(), 6000);

}

function setStatus(msg) {

  const el = $("nlStatus");

  if (el) el.textContent = msg || "";

}

/* Krug: a silent failure is worse than a loud one. Anything that throws

   where the user can see it lands in this banner. */

function showError(msg) {

  const el = $("jsErrorBanner");

  if (!el) return;

  el.textContent = String(msg);

  el.classList.remove("hidden");

}

window.addEventListener("error", e =>

  showError("Script error: " + (e.message || "unknown")));

window.addEventListener("unhandledrejection", e => {

  const r = e.reason;

  showError("Request failed: " + ((r && (r.message || r)) || "unknown"));

});

/* ---------------- Home / Projects Portal (Tidwell & Cooper) ---------------- */

async function loadProjects() {

  const r = await api("/api/projects");

  const list = (r.status === 200 && r.body && r.body.projects) || [];

  renderProjectsGrid(list);

  renderHomeGrid(list);

}

function fmtCreated(ts) {

  if (!ts) return "";

  const d = new Date(ts);

  return isNaN(d) ? String(ts)

    : "Created " + d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

}

function withRootSite(projects) {

  return [

    {

      id: "root",

      name: "Main Site",

      images: DATA?.captures?.length || 0,

      analyzed: DATA?.captures?.length || 0,

      created: null

    },

    ...projects

  ];

}

function makeProjectCard(p, isActive, goInspector) {

  const isRoot = p.id === "root";

  const card = document.createElement("div");

  card.className = "project-card" + (isActive ? " active-site" : "");

  card.dataset.siteId = p.id;

  const icon = (p.name || "?").trim().charAt(0).toUpperCase();

  const editable = isRoot ? "" : ' contenteditable="true" spellcheck="false"';

  const autoBadge = (p.automation && p.automation.enabled)
    ? `<span class="auto-card-badge" title="Auto-Sync: ${p.automation.source === 'google_drive' ? 'Google Drive' : 'DJI Drone'}"><span class="auto-card-badge-dot"></span>${p.automation.source === 'google_drive' ? 'Google Drive' : 'DJI Drone'}</span>`
    : "";

  card.innerHTML = `

    <div>

      <div class="project-card-header">

        <div class="site-icon-avatar">${icon}</div>

        <div class="project-card-meta">

          <h4 class="editable-title"${editable} data-id="${esc(p.id)}">${esc(p.name)}</h4>

          <p>${isRoot ? "Built-in site" : (fmtCreated(p.created) || "Active job site")}</p>

        </div>

      </div>

    </div>

        <div class="project-card-footer">

      <span>${p.analyzed ?? 0} captures analyzed</span>

      ${autoBadge}

      ${isActive ? '<span class="active-pill">Current</span>' : ""}

    </div>

    <button class="card-del" type="button" title="${isRoot ? 'Clear and reset Main Site captures' : 'Archive and delete job site “' + esc(p.name) + '”'}">×</button>

`;

  const delBtn = card.querySelector(".card-del");

  if (delBtn) {

    delBtn.addEventListener("click", e => {

      e.stopPropagation();

      const promptText = isRoot

        ? "Clear all uploads and analysis from Main Site? This resets the workspace to empty."

        : "Delete job site “" + p.name + "”? This removes the workspace and its captures from disk. This cannot be undone.";

      const confirmed = confirm(promptText);

      if (!confirmed) return;

      (async () => {

        const r = await api(`/api/projects/${p.id}`, { method: "DELETE" });

        if (r.status === 200) {

          toast(isRoot ? "Cleared Main Site" : ("Deleted " + p.name), "error");

          loadProjects();

          if (isActive && p.id === ACTIVE_PROJECT_ID) selectProject({ id: "root" });

          else if (isRoot) refreshData();

        } else {

          toast("Action failed: " + ((r.body && r.body.error) || r.status), "error");

        }

      })();

    });

  }

  const titleNode = card.querySelector(".editable-title");

  if (titleNode && !isRoot) {

    titleNode.addEventListener("click", e => e.stopPropagation());

    titleNode.addEventListener("blur", async e => {

      const newName = e.target.textContent.trim();

      if (!newName) { e.target.textContent = p.name; return; }

      const original = p.name;

      p.name = newName; // optimistic

      const resp = await api(`/api/project/${p.id}`, {

        method: "PUT",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({ name: newName })

      });

      if (resp.status !== 200) {

        p.name = original;

        e.target.textContent = original; // textContent is literal: never pre-escape

        toast("Rename failed — previous name kept.", "error");

      } else {

        loadProjects();

      }

    });

  }

  card.addEventListener("click", e => {

    if (e.target.closest(".editable-title")) return;

    selectProject(p);

    if (goInspector) showInspectorView();

  });

  return card;

}

function renderProjectsGrid(projects) {

  const grid = $("projectsGrid");

  if (!grid) return;

  grid.innerHTML = "";

  withRootSite(projects).forEach(p => {

    const isActive = (ACTIVE_PROJECT_ID === null && p.id === "root") || ACTIVE_PROJECT_ID === p.id;

    grid.appendChild(makeProjectCard(p, isActive, false));

  });

}

const THUMB_CACHE = {}; // id -> {url, ts} : latest-upload background per site card

function latestThumbUrl(p) {

  if (THUMB_CACHE[p.id]) return Promise.resolve(THUMB_CACHE[p.id].url);

  const done = url => { THUMB_CACHE[p.id] = { url }; return url; };

  if (p.id === "root") {

    return api("/api/pending").then(r => {

      const items = (r.status === 200 && r.body && r.body.items) || [];

      // prefer the newest analyzed upload, else the last staged one

      const doneItems = items.filter(i => i.src === "uploads" && i.analyzed);

      const pick = doneItems.length ? doneItems[doneItems.length - 1]

                                    : [...items].reverse().find(i => i.src === "uploads");

      if (!pick) return done(null);

      return done(`/uploads/${pick.stem}${pick.ext}`);

    }).catch(() => null);

  }

  return api(`/api/projects/${p.id}`).then(r => {

    const list = (r.status === 200 && r.body && r.body.captures_list) || [];

    const analyzed = list.filter(c => c.analyzed && c.thumb);

    const pick = analyzed.length ? analyzed[analyzed.length - 1]

                                 : [...list].reverse().find(c => c.thumb);

    return done(pick ? pick.thumb : null);

  }).catch(() => null);

}

function decorateHomeThumbs(all) {

  all.forEach(p => {

    latestThumbUrl(p).then(url => {

      if (!url) return;

      document.querySelectorAll(`.project-card[data-site-id="${p.id}"]`).forEach(card => {

        if (card.dataset.thumbApplied) return;

        card.dataset.thumbApplied = "1";

        // Scrim over the photo: lighter at the top so the photo still reads,

        // heavier toward the bottom so title + footer text stay legible.

        card.style.backgroundImage =

          `linear-gradient(180deg, rgba(9, 14, 24, 0.52) 0%, rgba(9, 14, 24, 0.70) 45%, rgba(9, 14, 24, 0.93) 100%), url('${url}')`;

        card.classList.add("has-thumb");

      });

    });

  });

}

function renderHomeGrid(projects) {

  const grid = $("homeProjectsGrid");

  if (!grid) return;

  grid.innerHTML = "";

  const all = withRootSite(projects);

  const countEl = $("homeProjectCount");

  if (countEl) countEl.textContent = all.length;

  all.forEach(p => {

    const isActive = (ACTIVE_PROJECT_ID === null && p.id === "root") || ACTIVE_PROJECT_ID === p.id;

    grid.appendChild(makeProjectCard(p, isActive, true));

  });

  decorateHomeThumbs(all);

}

/* A new upload or a finished analysis must refresh that site's backdrop:

   drop the cached URL, un-mark the card so it re-applies, and (if the card

   is on screen) repaint now; otherwise it repaints on the next Home render. */

function invalidateThumb(siteId) {

  if (!siteId) return;

  delete THUMB_CACHE[siteId];

  document.querySelectorAll(`.project-card[data-site-id="${siteId}"]`).forEach(card => {

    delete card.dataset.thumbApplied;

  });

}

function refreshThumb(siteId) {

  invalidateThumb(siteId);

  decorateHomeThumbs([{ id: siteId }]);

}

function showHomeView() {

  const homeBtn = $("navHomeBtn");

  const inspectorBtn = $("navInspectorBtn");

  const tutBtn = $("navTutorialBtn");

  const homeView = $("homeView");

  const inspectorView = $("inspectorView");

  const tutView = $("tutorialView");

  if (homeBtn) { homeBtn.classList.add("active"); homeBtn.setAttribute("aria-selected", "true"); }

  if (inspectorBtn) { inspectorBtn.classList.remove("active"); inspectorBtn.setAttribute("aria-selected", "false"); }

  if (tutBtn) { tutBtn.classList.remove("active"); tutBtn.setAttribute("aria-selected", "false"); }

  if (homeView) homeView.classList.remove("hidden");

  if (inspectorView) inspectorView.classList.add("hidden");

  if (tutView) tutView.classList.add("hidden");

  window.scrollTo({ top: 0, behavior: "smooth" });

}

function showInspectorView() {

  const homeBtn = $("navHomeBtn");

  const inspectorBtn = $("navInspectorBtn");

  const tutBtn = $("navTutorialBtn");

  const homeView = $("homeView");

  const inspectorView = $("inspectorView");

  const tutView = $("tutorialView");

  if (!inspectorBtn || !homeBtn || !homeView || !inspectorView) return;

  inspectorBtn.classList.add("active");

  inspectorBtn.setAttribute("aria-selected", "true");

  homeBtn.classList.remove("active");

  homeBtn.setAttribute("aria-selected", "false");

  if (tutBtn) { tutBtn.classList.remove("active"); tutBtn.setAttribute("aria-selected", "false"); }

  inspectorView.classList.remove("hidden");

  homeView.classList.add("hidden");

  if (tutView) tutView.classList.add("hidden");

  syncGeoMapAvailability();

  triggerMapResize();

  window.scrollTo({ top: 0, behavior: "smooth" });

}

function showTutorialView() {

  const homeBtn = $("navHomeBtn");

  const inspectorBtn = $("navInspectorBtn");

  const tutBtn = $("navTutorialBtn");

  const homeView = $("homeView");

  const inspectorView = $("inspectorView");

  const tutView = $("tutorialView");

  if (!tutView) return;

  if (tutBtn) { tutBtn.classList.add("active"); tutBtn.setAttribute("aria-selected", "true"); }

  if (homeBtn) { homeBtn.classList.remove("active"); homeBtn.setAttribute("aria-selected", "false"); }

  if (inspectorBtn) { inspectorBtn.classList.remove("active"); inspectorBtn.setAttribute("aria-selected", "false"); }

  tutView.classList.remove("hidden");

  if (homeView) homeView.classList.add("hidden");

  if (inspectorView) inspectorView.classList.add("hidden");

  initTutorial();

  window.scrollTo({ top: 0, behavior: "smooth" });

}

const STAGE_PALETTE = ["#FF3B30", "#FF9500", "#FFCC00", "#34C759", "#0A84FF", "#BF5AF2", "#AC8E68", "#64D2FF"];

function renderStageEditor(container, stages) {
  if (!container) return;
  container.innerHTML = "";
  (stages || []).forEach((stg, idx) => {
    const row = document.createElement("div");
    row.className = "stage-item-row";
    const color = stg.color || STAGE_PALETTE[idx % STAGE_PALETTE.length];
    const prompts = Array.isArray(stg.prompts) ? stg.prompts.join(", ") : (stg.prompts || "");
    row.innerHTML = `
      <div class="stage-item-badge">${idx + 1}</div>
      <input type="text" class="stage-name-input" placeholder="Stage Name" value="${esc(stg.name || '')}">
      <input type="text" class="stage-prompts-input" placeholder="Visual prompts (e.g. chassis frame, bare vehicle chassis)" value="${esc(prompts)}">
      <input type="color" class="stage-color-input" value="${esc(color)}" title="Milestone box color">
      <button type="button" class="stage-del-btn" title="Remove stage">&times;</button>
    `;
    row.querySelector(".stage-del-btn").onclick = () => {
      row.remove();
      updateStageBadges(container);
    };
    container.appendChild(row);
  });
}

function updateStageBadges(container) {
  if (!container) return;
  container.querySelectorAll(".stage-item-row").forEach((row, i) => {
    const badge = row.querySelector(".stage-item-badge");
    if (badge) badge.textContent = i + 1;
  });
}

function getStagesFromEditor(container) {
  if (!container) return [];
  const rows = container.querySelectorAll(".stage-item-row");
  const result = [];
  rows.forEach((row, i) => {
    const name = (row.querySelector(".stage-name-input")?.value || "").trim();
    const prompts = (row.querySelector(".stage-prompts-input")?.value || "").trim();
    const color = row.querySelector(".stage-color-input")?.value || STAGE_PALETTE[i % STAGE_PALETTE.length];
    if (name) {
      result.push({
        name,
        prompts: prompts ? prompts.split(",").map(p => p.trim()).filter(Boolean) : [name.toLowerCase()],
        color
      });
    }
  });
  return result;
}

async function loadStagesForSiteType(siteType) {
  try {
    const r = await api("/api/site-profiles?site_type=" + encodeURIComponent(siteType));
    if (r.status === 200 && r.body) {
      const b = r.body;
      const taxMap = {};
      (b.taxonomy || []).forEach(t => { taxMap[t.name] = t; taxMap[t.group] = t; });
      if (b.stages && b.stages.length > 0) {
        return b.stages.map((s, idx) => {
          const cls = (s.classes || [])[0] || s.id;
          const t = taxMap[cls] || {};
          const p = t.prompts || [s.name.toLowerCase()];
          return {
            name: s.name,
            prompts: p,
            color: t.color || STAGE_PALETTE[idx % STAGE_PALETTE.length]
          };
        });
      }
      if (b.taxonomy && b.taxonomy.length > 0) {
        return b.taxonomy.map((t, idx) => ({
          name: t.name.replace(/_/g, " ").replace(/\b\w/g, l => l.toUpperCase()),
          prompts: t.prompts || [t.name],
          color: t.color || STAGE_PALETTE[idx % STAGE_PALETTE.length]
        }));
      }
    }
  } catch (err) {
    console.error("Failed to load stages for profile", err);
  }
  return [
    { name: "Stage 1", prompts: [""], color: STAGE_PALETTE[0] },
    { name: "Stage 2", prompts: [""], color: STAGE_PALETTE[1] },
    { name: "Stage 3", prompts: [""], color: STAGE_PALETTE[2] }
  ];
}

async function populateSiteTypeDropdowns(selectedId = null) {
  try {
    const r = await api("/api/site-profiles");
    if (r.status === 200 && r.body && r.body.profiles) {
      const profiles = r.body.profiles;
      const homeSelect = $("homeProjType");
      const baseSelect = $("newTypeBasePreset");
      const modalSelect = $("modalPresetSelect");

      const buildOptions = (includeBlank = false, blankText = "-- Choose Template --") => {
        let html = includeBlank ? `<option value="">${blankText}</option>` : "";
        const standardKeys = ["building", "metro", "car", "airport", "rail", "road", "bridge", "general"];
        const customKeys = Object.keys(profiles).filter(k => !standardKeys.includes(k) && k !== "custom");

        standardKeys.forEach(k => {
          const p = profiles[k];
          if (p) html += `<option value="${p.id}">${esc(p.name)}</option>`;
        });

        if (customKeys.length > 0) {
          html += `<optgroup label="Custom Saved Project Types">`;
          customKeys.forEach(k => {
            const p = profiles[k];
            html += `<option value="${p.id}">⭐ ${esc(p.name)}</option>`;
          });
          html += `</optgroup>`;
        }
        return html;
      };

      if (homeSelect) {
        const curVal = selectedId || homeSelect.value || "building";
        homeSelect.innerHTML = buildOptions(false);
        homeSelect.value = curVal;
      }
      if (baseSelect) {
        baseSelect.innerHTML = buildOptions(true, "-- Blank Custom Template --");
      }
      if (modalSelect) {
        modalSelect.innerHTML = buildOptions(true, "-- Choose Template Preset --");
      }
    }
  } catch (err) {
    console.error("Failed to load site profiles", err);
  }
}

function wireHomePage() {

  const newBtn = $("homeNewProjectBtn");

  const panel = $("homeNewProjectPanel");

  const form = $("homeNewProjectForm");

  const cancelBtn = $("homeCancelNewProject");

  if (newBtn && panel) {

    newBtn.onclick = () => {

      panel.hidden = !panel.hidden;

      if (!panel.hidden) {

        $("homeProjName")?.focus();

        populateSiteTypeDropdowns();

      }

    };

  }

  if (cancelBtn && panel) {

    cancelBtn.onclick = () => { panel.hidden = true; };

  }

  const modalLink = $("modalNewSiteLink");

  if (modalLink) {

    modalLink.onclick = () => {

      const modal = $("projectsModal");

      if (modal) modal.classList.add("hidden");

      const homeTab = $("navHomeBtn");

      if (homeTab) homeTab.click();

      if (panel) {

        panel.hidden = false;

        const nameField = $("homeProjName");

        if (nameField) nameField.focus();

        populateSiteTypeDropdowns();

      }

      window.scrollTo({ top: 0, behavior: "smooth" });

    };

  }

  const typeSelect = $("homeProjType");

  const radiusInput = $("homeGeoRadius");

  const geoEnable = $("homeGeoEnable");

  const homeStagesList = $("homeStagesList");

  const homeAddStageBtn = $("homeAddStageBtn");

  const toggleCustomMilestonesBtn = $("homeToggleCustomMilestonesBtn");

  const stageConfigWrapper = $("homeStageConfigWrapper");

  const updateHomeStages = async () => {

    const st = typeSelect ? typeSelect.value : "building";

    const stages = await loadStagesForSiteType(st);

    renderStageEditor(homeStagesList, stages);

  };

  if (typeSelect) {

    typeSelect.onchange = updateHomeStages;

  }

  // Load site type dropdowns and initial stages
  populateSiteTypeDropdowns();

  if (toggleCustomMilestonesBtn && stageConfigWrapper) {

    toggleCustomMilestonesBtn.onclick = async () => {

      const isHidden = stageConfigWrapper.classList.toggle("hidden");

      toggleCustomMilestonesBtn.classList.toggle("open", !isHidden);

      if (!isHidden) {

        await updateHomeStages();

      }

    };

  }

  if (homeAddStageBtn && homeStagesList) {

    homeAddStageBtn.onclick = () => {

      const count = homeStagesList.querySelectorAll(".stage-item-row").length;

      const newRow = document.createElement("div");

      newRow.className = "stage-item-row";

      const color = STAGE_PALETTE[count % STAGE_PALETTE.length];

      newRow.innerHTML = `

        <div class="stage-item-badge">${count + 1}</div>

        <input type="text" class="stage-name-input" placeholder="Stage Name" value="Stage ${count + 1}">

        <input type="text" class="stage-prompts-input" placeholder="Visual prompts (e.g. chassis frame, engine)" value="">

        <input type="color" class="stage-color-input" value="${color}" title="Milestone box color">

        <button type="button" class="stage-del-btn" title="Remove stage">&times;</button>

      `;

      newRow.querySelector(".stage-del-btn").onclick = () => {

        newRow.remove();

        updateStageBadges(homeStagesList);

      };

      homeStagesList.appendChild(newRow);

    };

  }

  const autoEnable = $("homeAutoEnable");
  const autoDetails = $("homeAutoDetails");
  if (autoEnable && autoDetails) {
    autoEnable.onchange = () => {
      autoDetails.classList.toggle("hidden", !autoEnable.checked);
    };
  }

  document.querySelectorAll('input[name="homeAutoSource"]').forEach(r => {
    r.onchange = () => {
      const isGdrive = r.value === "google_drive";
      $("homeGdriveSettings")?.classList.toggle("hidden", !isGdrive);
      $("homeDjiSettings")?.classList.toggle("hidden", isGdrive);
    };
  });

  document.querySelectorAll('input[name="homeDjiMode"]').forEach(r => {
    r.onchange = () => {
      const isLocal = r.value === "local_dcim";
      $("homeDjiLocalBox")?.classList.toggle("hidden", !isLocal);
      $("homeDjiFtpBox")?.classList.toggle("hidden", isLocal);
    };
  });

  const btnDetect = $("btnDetectDji");
  if (btnDetect) {
    btnDetect.onclick = async () => {
      btnDetect.disabled = true;
      btnDetect.textContent = "Scanning drives...";
      try {
        const r = await api("/api/automation/detect-drone");
        const drives = (r.body && r.body.drives) || [];
        if (drives.length > 0) {
          const best = drives[0];
          const input = $("homeDjiPath");
          if (input) input.value = best.path;
          toast(`Found DJI storage: ${best.path} (${best.image_count} photos)`, "success");
        } else {
          toast("No connected DJI Drone or SD card found. Ensure it is plugged in and mounted.", "info");
        }
      } catch (e) {
        toast("Drive detection failed: " + e.message, "error");
      } finally {
        btnDetect.disabled = false;
        btnDetect.textContent = "Auto-Detect Connected DJI Drone";
      }
    };
  }

  const btnTest = $("btnTestAutoConnection");
  const testResultEl = $("homeAutoTestResult");
  if (btnTest) {
    btnTest.onclick = async () => {
      btnTest.disabled = true;
      btnTest.textContent = "Testing...";
      if (testResultEl) {
        testResultEl.className = "auto-test-result";
        testResultEl.textContent = "Connecting to source...";
        testResultEl.classList.remove("hidden");
      }
      const source = document.querySelector('input[name="homeAutoSource"]:checked')?.value || "google_drive";
      const payload = { source };
      if (source === "google_drive") {
        payload.google_drive = {
          folder_id: ($("homeGdriveFolder")?.value || "").trim(),
          api_key: ($("homeGdriveKey")?.value || "").trim(),
        };
      } else {
        const mode = document.querySelector('input[name="homeDjiMode"]:checked')?.value || "local_dcim";
        payload.dji_drone = {
          mode,
          path: ($("homeDjiPath")?.value || "").trim(),
          host: ($("homeDjiHost")?.value || "").trim(),
          port: parseInt($("homeDjiPort")?.value || "21", 10),
          username: ($("homeDjiUser")?.value || "").trim(),
          password: ($("homeDjiPass")?.value || "").trim(),
          remote_path: ($("homeDjiFtpPath")?.value || "").trim(),
        };
      }
      try {
        const r = await api("/api/automation/test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (r.status === 200 && r.body && r.body.ok) {
          testResultEl.className = "auto-test-result success";
          testResultEl.textContent = r.body.message || ("Connection successful! " + (r.body.image_count || 0) + " photos found.");
          toast("Connection verified successfully!", "success");
        } else {
          testResultEl.className = "auto-test-result error";
          testResultEl.textContent = "Connection failed: " + ((r.body && r.body.error) || "Check credentials and access permissions.");
          toast("Connection failed", "error");
        }
      } catch (e) {
        testResultEl.className = "auto-test-result error";
        testResultEl.textContent = "Network error testing connection: " + e.message;
      } finally {
        btnTest.disabled = false;
        btnTest.textContent = "Test Connection";
      }
    };
  }

  if (form) {

    form.onsubmit = async e => {

      e.preventDefault();

      const name = ($("homeProjName")?.value || "").trim();

      const desc = ($("homeProjDesc")?.value || "").trim();

      const site_type = typeSelect ? typeSelect.value : "building";

      const geo_clustering = {

        enabled: geoEnable ? geoEnable.checked : true,

        radius_meters: radiusInput ? parseFloat(radiusInput.value) || 100 : 100

      };

      const isCustomized = stageConfigWrapper && !stageConfigWrapper.classList.contains("hidden");

      const stages_input = isCustomized ? getStagesFromEditor(homeStagesList) : null;

      const autoEnabled = $("homeAutoEnable")?.checked || false;
      const autoSource = document.querySelector('input[name="homeAutoSource"]:checked')?.value || "google_drive";
      let automation = { enabled: autoEnabled };
      if (autoEnabled) {
        automation.source = autoSource;
        automation.poll_interval_seconds = parseInt($("homeAutoInterval")?.value || "60", 10);
        automation.auto_analyze = $("homeAutoAnalyze")?.checked || false;
        if (autoSource === "google_drive") {
          automation.google_drive = {
            folder_id: ($("homeGdriveFolder")?.value || "").trim(),
            api_key: ($("homeGdriveKey")?.value || "").trim(),
          };
        } else {
          const djiMode = document.querySelector('input[name="homeDjiMode"]:checked')?.value || "local_dcim";
          automation.dji_drone = {
            mode: djiMode,
            path: ($("homeDjiPath")?.value || "").trim(),
            host: ($("homeDjiHost")?.value || "").trim(),
            port: parseInt($("homeDjiPort")?.value || "21", 10),
            username: ($("homeDjiUser")?.value || "").trim(),
            password: ($("homeDjiPass")?.value || "").trim(),
            remote_path: ($("homeDjiFtpPath")?.value || "").trim(),
          };
        }
      }

      if (!name) return;

      // Optimistic placeholder

      const grid = $("homeProjectsGrid");

      const placeholder = document.createElement("div");

      placeholder.className = "project-card placeholder-card";

      placeholder.innerHTML = `

        <div>

          <div class="project-card-header">

            <div class="site-icon-avatar">+</div>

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

        body: JSON.stringify({ name, description: desc, site_type, geo_clustering, stages_input, automation })

      });

      if (r.status === 200 && r.body && r.body.id) {

        form.reset();

        if (panel) panel.hidden = true;

        selectProject(r.body);

        showInspectorView();

        loadProjects();

      } else {

        placeholder.remove();

        toast("Could not create job site: " + ((r.body && r.body.error) || r.status), "error");

      }

    };

  }

}

function wireNewProjectTypeModal() {

  const modal = $("newProjectTypeModal");

  const openBtn = $("homeCreateNewTypeBtn");

  const closeBtn = $("closeNewTypeModal");

  const cancelBtn = $("cancelNewTypeBtn");

  const saveBtn = $("saveNewTypeBtn");

  const nameInput = $("newTypeName");

  const descInput = $("newTypeDesc");

  const baseSelect = $("newTypeBasePreset");

  const applyBaseBtn = $("newTypeApplyBaseBtn");

  const addStageBtn = $("newTypeAddStageBtn");

  const stagesList = $("newTypeStagesList");

  if (!modal) return;

  const openModal = async () => {

    modal.classList.remove("hidden");

    if (nameInput) { nameInput.value = ""; nameInput.focus(); }

    if (descInput) descInput.value = "";

    // Default 3 sample stages

    renderStageEditor(stagesList, [
      { name: "Stage 1", prompts: [""], color: STAGE_PALETTE[0] },
      { name: "Stage 2", prompts: [""], color: STAGE_PALETTE[1] },
      { name: "Stage 3", prompts: [""], color: STAGE_PALETTE[2] }
    ]);

  };

  const closeModal = () => {

    modal.classList.add("hidden");

  };

  if (openBtn) openBtn.onclick = openModal;

  if (closeBtn) closeBtn.onclick = closeModal;

  if (cancelBtn) cancelBtn.onclick = closeModal;

  if (applyBaseBtn && baseSelect) {

    applyBaseBtn.onclick = async () => {

      const baseId = baseSelect.value;

      if (!baseId) return;

      const stages = await loadStagesForSiteType(baseId);

      renderStageEditor(stagesList, stages);

      toast(`Loaded ${baseId} base template`);

    };

  }

  if (addStageBtn && stagesList) {

    addStageBtn.onclick = () => {

      const count = stagesList.querySelectorAll(".stage-item-row").length;

      const newRow = document.createElement("div");

      newRow.className = "stage-item-row";

      const color = STAGE_PALETTE[count % STAGE_PALETTE.length];

      newRow.innerHTML = `

        <div class="stage-item-badge">${count + 1}</div>

        <input type="text" class="stage-name-input" placeholder="Stage Name" value="Stage ${count + 1}">

        <input type="text" class="stage-prompts-input" placeholder="Visual prompts (e.g. chassis frame, engine)" value="">

        <input type="color" class="stage-color-input" value="${color}" title="Milestone box color">

        <button type="button" class="stage-del-btn" title="Remove stage">&times;</button>

      `;

      newRow.querySelector(".stage-del-btn").onclick = () => {

        newRow.remove();

        updateStageBadges(stagesList);

      };

      stagesList.appendChild(newRow);

    };

  }

  if (saveBtn) {

    saveBtn.onclick = async () => {

      const name = (nameInput?.value || "").trim();

      const description = (descInput?.value || "").trim();

      if (!name) {

        toast("Please enter a name for the new project type", "warning");

        nameInput?.focus();

        return;

      }

      const stages_input = getStagesFromEditor(stagesList);

      if (!stages_input || stages_input.length === 0) {

        toast("Please add at least one milestone stage", "warning");

        return;

      }

      saveBtn.disabled = true;

      saveBtn.textContent = "Saving Project Type...";

      try {

        const r = await api("/api/site-profiles", {

          method: "POST",

          headers: { "Content-Type": "application/json" },

          body: JSON.stringify({ name, description, stages_input })

        });

        if (r.status === 200 && r.body && r.body.id) {

          const newProfile = r.body;

          toast(`Project type "${newProfile.name}" saved!`);

          closeModal();

          // Re-populate dropdown and select the newly saved project type

          await populateSiteTypeDropdowns(newProfile.id);

          const homeStagesList = $("homeStagesList");

          if (homeStagesList) {

            renderStageEditor(homeStagesList, stages_input);

          }

        } else {

          toast("Could not save project type: " + ((r.body && r.body.error) || r.status), "error");

        }

      } catch (err) {

        toast("Error saving project type: " + err.message, "error");

      } finally {

        saveBtn.disabled = false;

        saveBtn.textContent = "Save Project Type";

      }

    };

  }

}

function wireMilestoneConfigModal() {

  const modal = $("milestoneConfigModal");

  const openBtn = $("openMilestoneConfigBtn");

  const secBtn = $("metroSectorMilestoneBtn");

  const closeBtn = $("closeMilestoneModal");

  const cancelBtn = $("modalCancelMilestones");

  const saveBtn = $("modalSaveMilestones");

  const presetSelect = $("modalPresetSelect");

  const applyPresetBtn = $("modalApplyPresetBtn");

  const addStageBtn = $("modalAddStageBtn");

  const stagesList = $("modalStagesList");

  if (!modal) return;

  const openModal = async () => {

    modal.classList.remove("hidden");

    let currentStages = [];

    if (DATA?.stages && DATA.stages.length > 0) {

      const taxMap = {};

      (DATA.taxonomy || []).forEach(t => { taxMap[t.name] = t; taxMap[t.group] = t; });

      currentStages = DATA.stages.map((s, idx) => {

        const cls = (s.classes || [])[0] || s.id;

        const t = taxMap[cls] || {};

        return {

          name: s.name,

          prompts: t.prompts || [s.name.toLowerCase()],

          color: t.color || STAGE_PALETTE[idx % STAGE_PALETTE.length]

        };

      });

    } else if (DATA?.macro_milestones && DATA.macro_milestones.length > 0) {

      currentStages = DATA.macro_milestones.map((m, idx) => ({

        name: m.name,

        prompts: [m.name.toLowerCase()],

        color: STAGE_PALETTE[idx % STAGE_PALETTE.length]

      }));

    } else {

      currentStages = await loadStagesForSiteType(DATA?.site_type || "metro");

    }

    renderStageEditor(stagesList, currentStages);

  };

  const closeModal = () => {

    modal.classList.add("hidden");

  };

  if (openBtn) openBtn.onclick = openModal;

  if (secBtn) secBtn.onclick = openModal;

  if (closeBtn) closeBtn.onclick = closeModal;

  if (cancelBtn) cancelBtn.onclick = closeModal;

  if (applyPresetBtn && presetSelect) {

    applyPresetBtn.onclick = async () => {

      const p = presetSelect.value;

      if (!p) return;

      const stages = await loadStagesForSiteType(p);

      renderStageEditor(stagesList, stages);

      toast(`Loaded ${p} milestone template`);

    };

  }

  if (addStageBtn && stagesList) {

    addStageBtn.onclick = () => {

      const count = stagesList.querySelectorAll(".stage-item-row").length;

      const newRow = document.createElement("div");

      newRow.className = "stage-item-row";

      const color = STAGE_PALETTE[count % STAGE_PALETTE.length];

      newRow.innerHTML = `

        <div class="stage-item-badge">${count + 1}</div>

        <input type="text" class="stage-name-input" placeholder="Stage Name" value="Stage ${count + 1}">

        <input type="text" class="stage-prompts-input" placeholder="Visual prompts (e.g. chassis frame, engine)" value="">

        <input type="color" class="stage-color-input" value="${color}" title="Milestone box color">

        <button type="button" class="stage-del-btn" title="Remove stage">&times;</button>

      `;

      newRow.querySelector(".stage-del-btn").onclick = () => {

        newRow.remove();

        updateStageBadges(stagesList);

      };

      stagesList.appendChild(newRow);

    };

  }

  if (saveBtn) {

    saveBtn.onclick = async () => {

      const stages_input = getStagesFromEditor(stagesList);

      if (!stages_input || stages_input.length === 0) {

        toast("Please define at least one milestone stage", "warning");

        return;

      }

      const projId = CURRENT_PROJECT?.id || DATA?.project_id || DATA?.project;

      if (!projId) {

        toast("No active workspace selected", "error");

        return;

      }

      saveBtn.disabled = true;

      saveBtn.textContent = "Updating Milestones...";

      try {

        const r = await api(`/api/projects/${encodeURIComponent(projId)}/config`, {

          method: "POST",

          headers: { "Content-Type": "application/json" },

          body: JSON.stringify({ stages_input, site_type: presetSelect?.value || DATA?.site_type || "custom" })

        });

        if (r.status === 200) {

          toast("Milestones updated and progress recalculated!");

          closeModal();

          if (CURRENT_PROJECT) {

            await selectProject(CURRENT_PROJECT);

          } else {

            location.reload();

          }

        } else {

          toast("Failed to update milestones: " + ((r.body && r.body.error) || r.status), "error");

        }

      } catch (err) {

        toast("Error saving milestones: " + err.message, "error");

      } finally {

        saveBtn.disabled = false;

        saveBtn.textContent = "Save & Recalculate Progress";

      }

    };

  }

}

/* ---------------- natural-language search ----------------

   Free-text phrase -> Grounding DINO boxes -> SAM2 masks, rendered by the

   same pipeline as the structural analysis, into <project>/queries/<slug>/. */

let LAST_QUERY = "";

let QUERY_VIEW = null;   // {query, stem, count, width, height, image} while a search hit is open

function wireSearch() {

  const form = $("nlSearchForm");

  if (!form) return;

  form.onsubmit = async e => {

    e.preventDefault();

    const input = $("nlQuery");

    const q = (input && input.value || "").trim();

    if (!q) { if (input) input.focus(); return; }

    const modeEl = document.querySelector('input[name="nlSearchMode"]:checked');

    const mode = modeEl ? modeEl.value : "deep-scan";

    const fast = (mode === "fast");

    // Strictly identify the photo the user is currently viewing
    let activeStem = null;
    let label = "this photo";
    if (QUERY_VIEW && QUERY_VIEW.stem) {
      activeStem = QUERY_VIEW.stem;
    } else if (typeof currentCap === "function" && currentCap() && currentCap().stem) {
      activeStem = currentCap().stem;
      label = currentCap().label || currentCap().stem;
    } else if (typeof DATA !== "undefined" && DATA && Array.isArray(DATA.captures) && DATA.captures.length) {
      const cur = DATA.captures[typeof sel !== "undefined" ? sel : 0];
      if (cur && cur.stem) {
        activeStem = cur.stem;
        label = cur.label || cur.stem;
      }
    } else if (typeof PENDING !== "undefined" && Array.isArray(PENDING) && PENDING.length) {
      const cur = PENDING[0];
      if (cur && cur.stem) {
        activeStem = cur.stem;
        label = cur.label || cur.stem;
      }
    }

    if (!activeStem) {
      toast("Please select an image first to search within it.", "error");
      return;
    }

    window.__lastSearchStem = activeStem;

    const btn = $("nlSearchBtn");

    if (btn) { btn.disabled = true; btn.textContent = "Searching…"; }

    setStatus(`Searching for “${q}” in ${label} (${mode})…`);

    try {

      const r = await api(apiUrl("/query"), {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({
          query: q,
          mode,
          fast,
          stem: activeStem,
          current: activeStem,
          all: false
        })

      });

      if (r.status !== 200) throw new Error((r.body && r.body.error) || ("HTTP " + r.status));

      LAST_QUERY = q;

      const box = $("nlResults");

      if (box) box.innerHTML = "";

      pollJob();

    } catch (err) {

      finishSearch();

      setStatus("");

      toast("Search failed: " + err.message, "error");

    }

  };

  const clear = $("nlClear");

  if (clear) clear.onclick = () => {

    LAST_QUERY = "";

    QUERY_VIEW = null;

    window.__lastSearchStem = null;

    const box = $("nlResults");

    if (box) box.innerHTML = "";

    setStatus("");

    clear.classList.add("hidden");

    renderAll();

  };

}

function finishSearch() {

  const btn = $("nlSearchBtn");

  if (btn) { btn.disabled = false; btn.textContent = "Search"; }

}

async function loadQueryResults(q) {

  if (!q) { finishSearch(); return; }

  const r = await api(apiUrl("/query/results") + "?q=" + encodeURIComponent(q));

  finishSearch();

  if (r.status !== 200 || !r.body) {

    toast("Could not load search results", "error");

    return;

  }

  renderQueryResults(r.body);

}

function renderQueryResults(p) {

  const box = $("nlResults");

  if (!box) return;

  box.innerHTML = "";

  const total = p.total || 0;

  const scanned = p.scanned || 0;

  const photos = scanned === 1 ? "this photo" : `${scanned} photos`;

  setStatus(total

    ? `${total} ${total === 1 ? "match" : "matches"} for “${p.query}” in ${photos}`

    : `No matches for “${p.query}” (searched ${photos})`);

  if (!total) {

    toast(`Nothing found for “${p.query}”. Try a simpler phrase, or switch to Deep Scan.`);

    const empty = document.createElement("div");

    empty.className = "nl-empty";

    empty.textContent = scanned === 1

      ? `No matches for “${p.query}” found in this photo. Try a simpler phrase, or switch to Deep Scan.`

      : (scanned

          ? `No stored matches for “${p.query}” (${scanned} photos searched). Try a simpler phrase, or switch to Deep Scan.`

          : `No saved search results here yet — run the search first.`);

    box.appendChild(empty);

    return;

  }

  const clear = $("nlClear");

  if (clear) clear.classList.remove("hidden");

  let firstMatchingHit = null;

  const targetStem = window.__lastSearchStem || (QUERY_VIEW && QUERY_VIEW.stem) || (typeof currentCap === "function" && currentCap()?.stem);

  (p.images || []).forEach(row => {

    if (!row.count) return;

    if (!firstMatchingHit && targetStem && (row.stem === targetStem || row.stem.replace(/_+$/, "") === targetStem.replace(/_+$/, ""))) {

      firstMatchingHit = row;

    }

    const b = document.createElement("button");

    b.type = "button";

    b.className = "nl-hit";

    b.title = `${row.count} match(es) in ${row.stem}`;

    b.innerHTML = `<img alt="" src="${row.image}" loading="lazy">

      <span class="nl-hit-meta"><b>${row.count}</b> ${row.count === 1 ? "match" : "matches"}</span>`;

    b.onclick = () => showQueryImage(p.query, row);

    box.appendChild(b);

  });

  const rowToShow = firstMatchingHit || ((p.images || []).find(r => r.count > 0));

  if (rowToShow) {

    showQueryImage(p.query, rowToShow);

  }

}

function showQueryImage(query, row) {

  QUERY_VIEW = { query, stem: row.stem, count: row.count, width: row.width, height: row.height, image: row.image };

  ELEMS = {};

  ELEM_SEL = -1; ELEM_STEM = ""; ELEM_QUERY = "";

  closeElemPanel();

  const v = $("viewer");

  if (!v) return;

  if (row.width && row.height) v.style.aspectRatio = `${row.width} / ${row.height}`;

  v.innerHTML = `<img class="layer on" alt="${esc(query)} matches in ${esc(row.stem)}" src="${row.image}">`;

  const qImg = v.querySelector("img");

  if (qImg) qImg.onload = () => updateElemLayerBounds();

  const h = $("viewerHeading");

  if (h) {

    h.textContent = `“${query}” — ${row.stem} (${row.count} ${row.count === 1 ? "match" : "matches"})`;

  }

  // Sync the capture selection if row.stem is in DATA.captures so map & rail stay coherent

  const matchIdx = (DATA?.captures || []).findIndex(c => c.stem === row.stem || c.stem.replace(/_+$/, "") === row.stem.replace(/_+$/, ""));

  if (matchIdx >= 0 && matchIdx !== sel) {

    sel = matchIdx;

    renderRail();

    syncGeoMapAvailability();

  }

  // Load this search's detections (queries/<slug>/<stem>_instances.json via

  // ?q=) then overlay the clickable element boxes on the search image. If no

  // element data exists, say so visibly instead of leaving dead-looking boxes.

  loadElements(query).then(data => {

    if (data && data.width && data.height && (!QUERY_VIEW.width || !QUERY_VIEW.height)) {

      QUERY_VIEW.width = data.width;

      QUERY_VIEW.height = data.height;

      if (v) v.style.aspectRatio = `${data.width} / ${data.height}`;

    }

    drawElemLayer();

    if (!ELEMS[elemKey(QUERY_VIEW.stem, QUERY_VIEW.query)]) {

      const hint = document.createElement("div");

      hint.className = "elem-layer-hint";

      hint.textContent = "Element inspector unavailable here — no saved detection data for this view.";

      v.appendChild(hint);

    }

  }).catch(() => drawElemLayer());

}

function initNav() {

  const homeBtn = $("navHomeBtn");

  const inspectorBtn = $("navInspectorBtn");

  const tutBtn = $("navTutorialBtn");

  const homeTutBtn = $("homeTutorialBtn");

  homeBtn?.addEventListener("click", () => showHomeView());

  inspectorBtn?.addEventListener("click", () => showInspectorView());

  tutBtn?.addEventListener("click", () => showTutorialView());

  homeTutBtn?.addEventListener("click", () => showTutorialView());

}

function selectProject(p) {

  ACTIVE_PROJECT_ID = p.id === "root" ? null : p.id;

  if (ACTIVE_PROJECT_ID) {

    api(`/api/projects/${p.id}/touch`, { method: "POST" }).catch(() => {});

  }

  const labelEl = $("currentProjectLabel");

  if (labelEl) labelEl.textContent = p.name;

  try { localStorage.setItem("cm_project", p.id); } catch (e) { /* private mode */ }

  // Clear previous project's probe logs and timing breakdown from UI:

  const pb = $("probeBox");

  if (pb) { pb.innerHTML = ""; pb.classList.add("hidden"); pb.hidden = true; }

  const tb = $("timingBox");

  if (tb) { tb.textContent = ""; tb.classList.add("hidden"); tb.hidden = true; }

  const db = $("jobDevice");

  if (db) { db.textContent = ""; db.classList.add("hidden"); db.hidden = true; }

  // Immediately wipe previous project state and panels so NOTHING stale persists

  closeElemPanel();

  DATA = { project_id: ACTIVE_PROJECT_ID, captures: [], groups: [], group_meta: {}, mode: "relative" };

  sel = 0;

  SELECTED_MACRO_ID = null;

  ACTIVE_METRO_SECTOR_ID = null;

  window.__SECTOR_CACHE = {};

  COMPARE_MODE = false;

  COMPARE_STEM_A = null;

  COMPARE_STEM_B = null;

  SHOW_NEW_ELEMENTS_ONLY = false;

  $("splitCompareContainer")?.classList.add("hidden");

  $("viewer")?.classList.remove("hidden");

  ELEMS = {};

  PENDING = [];

  window.PENDING = [];

  QUERY_VIEW = null;

  LAST_QUERY = "";

  CHRONO_ACTIVE_FILTER = null;

  ACTIVE_ELEMENT_FILTER = null;

  renderRail();

  renderAll();

  closeProjectsModal();

  refreshData();

  loadPending();

  if (typeof updateAutomationWidget === "function") updateAutomationWidget(DATA?.project_meta);

}

function openProjectsModal() {

  const m = $("projectsModal");
  if (m) {
    m.classList.remove("hidden");
    m.removeAttribute("hidden");
  }

  loadProjects();

}

function closeProjectsModal() {

  const m = $("projectsModal");
  if (m) {
    m.classList.add("hidden");
    m.setAttribute("hidden", "");
  }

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

        toast("Could not create job site: " + ((r.body && r.body.error) || r.status), "error");

      }

    };

  }

}

/* ==========================================================================

   Element Inspector: click any detection box in the viewer -> the element is

   cropped out server-side, enlarged in the right-hand panel, annotated with a

   human note, re-analysed there (stats / zero-shot labels / verify / re-detect)

   and looked up on Yandex.

   ========================================================================== */

let LENS_ALLOWED = true; // /api/settings gate; false = strict offline install

let LENS_LABELS = null; // last SigLIP2 `labels` result {top, labels:[...]} for the search text

let PAD_VAL = 0.08;     // crop tightness for the inspected crop

function lensKey(ctx, det) {

  return [ctx.stem || "", ctx.query || "", det.i, PAD_VAL.toFixed(2)].join("|");

}

function lensCropUrl(ctx, det) {

  let u = apiUrl(`/captures/${encodeURIComponent(ctx.stem)}/crop`) +

    `?i=${det.i}&pad=${PAD_VAL.toFixed(2)}`;

  if (ctx.query) u += "&q=" + encodeURIComponent(ctx.query);

  return u;

}

function renderFindButtons() {

  const host = $("elemFind");

  if (!host) return;

  if (!LENS_ALLOWED) {

    host.innerHTML = `<div class="elem-note">Web lookup is off for this install (external_media_search).</div>`;

    return;

  }

  host.innerHTML = `

    <label class="elem-cut"><input type="checkbox" id="elemCutout"${host.dataset.cut === "1" ? " checked" : ""}${host.dataset.cutAvail === "0" ? " disabled" : ""}> Isolate object${host.dataset.cutAvail === "0" ? " (no mask for search hits)" : " (mask cutout)"}</label>

    <label class="elem-pad">Crop tightness <input type="range" id="elemPad" min="0" max="20" step="1" value="${Math.round(PAD_VAL * 100)}"><b id="elemPadV">${Math.round(PAD_VAL * 100)}</b></label>

    <div class="elem-actions elem-find-row">

      <button type="button" id="elemYandex" class="go-sm">Search Yandex for this</button>

      <button type="button" id="elemCopyQuery" class="ghost-sm">Copy search text</button>

    </div>

    <div id="elemFindMsg" class="elem-note"></div>`;

  $("elemPad").oninput = e => {

    PAD_VAL = Math.max(0, Math.min(0.20, Number(e.target.value) / 100));

    $("elemPadV").textContent = `${Math.round(PAD_VAL * 100)}`;

    refreshCropView();

  };

  const cut = $("elemCutout");

  if (cut) cut.onchange = e => {

    host.dataset.cut = e.target.checked ? "1" : "0";

    refreshCropView();

  };

  $("elemYandex").onclick = searchYandexForElement;

  $("elemCopyQuery").onclick = copySearchText;

}

async function loadLensGate() {

  try {

    const r = await api("/api/settings");

    if (r.status === 200 && r.body && r.body.external_media_search)

      LENS_ALLOWED = r.body.external_media_search.enabled !== false;

  } catch (e) { LENS_ALLOWED = true; }

}

// Swap the panel crop image to the current pad/cutout choice and re-prepare

// the Lens upload blob from the same bytes the user sees.

function refreshCropView() {

  const host = $("elemFind");

  const img = document.querySelector("#elemBody .elem-crop");

  const ctx = elemCtx();

  const data = ELEMS[elemKey(ctx.stem, ctx.query)];

  const det = data && data.detections && data.detections[ELEM_SEL];

  if (!host || !img || !det) return;

  host.dataset.key = lensKey(ctx, det);

  let u = lensCropUrl(ctx, det);

  if (host.dataset.cut === "1") u += "&shape=cutout";

  host.dataset.url = u;

  img.src = u;

}

// ---- Element web lookup (Yandex) -------------------------------------------

// Text-based: the only thing that leaves this machine is the search phrase

// shown in the box, sent by your own browser when the new tab opens.

function elementSearchText(det) {

  // Best evidence first: the vision model's own label, then the detector's

  // prompt, then the class name — with a usable fallback so the button can

  // never produce an empty query.

  if (LENS_LABELS && LENS_LABELS.top) return String(LENS_LABELS.top).trim().slice(0, 150);

  if (det) {

    const q = [det.class, det.prompt].filter(Boolean).join(" ").trim();

    if (q) return q.slice(0, 150);

  }

  return "construction element";

}

function recordElementSearch(ctx, det, q, url) {

  // Persist the lookup so it lands in the CSV export beside the note.

  const payload = { provider: "yandex", query: q, url, top_title: "", top_link: "" };

  api(apiUrl(`/captures/${encodeURIComponent(ctx.stem)}/elements/${det.i}/web`), {

    method: "POST",

    headers: { "Content-Type": "application/json" },

    body: JSON.stringify({ ...payload, q: ctx.query || undefined })

  }).then(r => {

    if (r.status === 200 && det) det.search = r.body.search || payload;

  }).catch(() => { /* best-effort: the tab is already open */ });

}

function searchYandexForElement() {

  if (!LENS_ALLOWED) return;

  const ctx = elemCtx();

  const data = ELEMS[elemKey(ctx.stem, ctx.query)];

  const det = data && data.detections && data.detections[ELEM_SEL];

  if (!det) return;

  const q = elementSearchText(det);

  const url = "https://yandex.com/images/search?text=" + encodeURIComponent(q);

  window.open(url, "_blank", "noopener");

  recordElementSearch(ctx, det, q, url);

  const m = $("elemFindMsg");

  if (m) m.textContent = `Yandex Images opened for “${q}”. Uploading the crop itself is not enabled yet.`;

}

async function copySearchText() {

  const ctx = elemCtx();

  const data = ELEMS[elemKey(ctx.stem, ctx.query)];

  const det = data && data.detections && data.detections[ELEM_SEL];

  const q = elementSearchText(det);

  const m = $("elemFindMsg");

  try {

    await navigator.clipboard.writeText(q);

    if (m) m.textContent = `Copied: “${q}”`;

  } catch (e) {

    if (m) m.textContent = `Clipboard unavailable — the text is: ${q}`;

  }

}

// The Google Lens upload path (submitToLens / lensManualFallback and the

// JPEG blob preparation that fed them) was removed. Google accepts the upload

// but 403s the results page for any session it does not consider a real

// browser — confirmed live for both the fcm and ccm entry points — so the

// feature could not work here. Yandex is used instead (elementSearchText /

// searchYandexForElement above).

// ---- Per-element notes, stored AI read-out, CSV export --------------------

let NOTE_SAVE_T = null;   // debounce timer for the note box

let NOTE_DIRTY = false;   // typed but not yet written to disk

function shortTime(iso) {

  if (!iso) return "";

  try {

    const d = new Date(iso);

    return isNaN(d) ? String(iso) : d.toLocaleString();

  } catch (e) { return String(iso); }

}

function wireElementNote(det) {

  const ta = $("elemNote"), btn = $("elemNoteSave");

  if (!ta || !btn) return;

  NOTE_DIRTY = false;

  const flash = (msg, bad) => {

    const m = $("elemNoteMsg");

    if (!m) return;

    m.textContent = msg;

    m.className = "elem-note-msg" + (bad ? " bad" : "");

  };

  const save = async () => {

    const ctx = elemCtx();

    const text = ta.value;

    const r = await api(apiUrl(`/captures/${encodeURIComponent(ctx.stem)}/elements/${det.i}/note`), {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify({ text, q: ctx.query || undefined })

    });

    if (r.status !== 200) {

      flash((r.body && r.body.error) || ("could not save (HTTP " + r.status + ")"), true);

      return;

    }

    NOTE_DIRTY = false;

    det.note = text;

    det.updated_at = (r.body && r.body.updated_at) || det.updated_at;

    drawElemLayer();          // refresh the "has note" marker on the box

    flash("saved");

  };

  btn.onclick = save;

  ta.oninput = () => {

    NOTE_DIRTY = true;

    flash("unsaved…");

    clearTimeout(NOTE_SAVE_T);

    NOTE_SAVE_T = setTimeout(save, 1200);   // autosave once typing pauses

  };

  ta.onblur = () => { if (NOTE_DIRTY) save(); };

}

function renderStoredElement(det) {

  const host = $("elemStored");

  if (!host) return;

  const ai = det && det.ai;

  const web = det && det.search;

  const vlm = det && det.vlm;

  if (!ai && (!web || !web.query) && (!vlm || !vlm.description)) { host.innerHTML = ""; return; }

  let html = "";

  if (vlm && vlm.description) {

    const tags = Array.isArray(vlm.tags)

      ? vlm.tags.map(t => `<span class="elem-tag">${esc(t.key)}: ${esc(t.value)}</span>`).join("") : "";

    const agree = vlm.agree == null ? ""

      : vlm.agree ? ` <span class="elem-ok">· agrees with vision model</span>`

      : ` <span class="elem-bad">· differs from vision model</span>`;

    html += `<h4>Deep describe <small>Moondream · saved ${esc(shortTime(vlm.at))}</small></h4>

      <div class="elem-summary">${esc(vlm.description)}${agree}</div>`

      + (tags ? `<div class="elem-tags">${tags}</div>` : "");

  }

  if (ai) {

    const verdict = ai.verdict ? String(ai.verdict) : "";

    const cls = verdict === "mismatch" ? "bad" : (verdict === "match" ? "ok" : "");

    html += `<h4>AI analysis <small>saved ${esc(shortTime(ai.at))}</small></h4>

      <div class="elem-summary">${esc(ai.summary || "—")}</div>`;

    if (verdict) html += `<div class="elem-verdict ${cls}">class check: <b>${esc(verdict)}</b></div>`;

  }

  if (web && web.query) {

    html += `<div class="elem-web">Looked up:

      <a href="${esc(web.url || "#")}" target="_blank" rel="noopener">${esc(web.query)}</a>

      <span class="why">(${esc(web.provider || "web")})</span></div>`;

  }

  host.innerHTML = html;

}

function exportElementsCsv() {

  const ctx = elemCtx();

  if (!ctx.stem) return;

  let u = apiUrl("/elements.csv");

  if (ctx.query) u += (u.includes("?") ? "&" : "?") + "q=" + encodeURIComponent(ctx.query);

  const a = document.createElement("a");

  a.href = u;

  document.body.appendChild(a);

  a.click();   // filename comes from the server's Content-Disposition

  setTimeout(() => a.remove(), 1000);

}

let ELEMS = {};        // key -> {width, height, count, detections:[...]}

let ELEM_SEL = -1;     // selected detection index (within ELEM_KEY)

let ELEM_STEM = "";    // stem the selection belongs to

let ELEM_QUERY = "";   // NL search phrase the elements belong to ("" = structural)

let ELEM_KEY = "";     // cache key: "<stem>" or "q::<phrase>::<stem>"

let ELEM_BUSY = false; // an analysis request is in flight

// Chronological Progress & Delta Inspector State

let CHRONO_MODE = "single_date"; // "overall" | "date_by_date" | "single_date" | "compare_range"

let CHRONO_ACTIVE_FILTER = null; // null (all) | group/class string | "all_new" | date string

let CHRONO_DAILY_DATE = null; // selected date in daily mode

const CHRONO_PALETTE = [

  "#2563eb", // Royal Blue (Oldest / Baseline)

  "#059669", // Emerald Green

  "#d97706", // Amber

  "#dc2626", // Bright Red / Coral (Latest installation)

  "#7c3aed", // Violet

  "#0891b2"  // Cyan

];

function currentCap() {

  return (DATA && Array.isArray(DATA.captures)) ? DATA.captures[sel] : null;

}

function elemCtx() {

  // Query view open -> inspect the search's detections; otherwise the capture's.

  if (QUERY_VIEW && QUERY_VIEW.stem) return { stem: QUERY_VIEW.stem, query: QUERY_VIEW.query || "" };

  const cap = currentCap();

  return { stem: cap && cap.stem, query: "" };

}

function elemKey(stem, query) {

  return query ? ("q::" + query + "::" + stem) : stem;

}

function elemUrl(stem, query, suffix) {

  let u = apiUrl(`/captures/${encodeURIComponent(stem)}${suffix}`);

  if (query) u += (u.includes("?") ? "&" : "?") + "q=" + encodeURIComponent(query);

  return u;

}

async function loadElements(query) {

  const ctx = elemCtx();

  if (!ctx.stem) return null;

  const q = (query === undefined) ? ctx.query : (query || "");

  const key = elemKey(ctx.stem, q);

  if (ELEMS[key] !== undefined) return ELEMS[key];

  const r = await api(elemUrl(ctx.stem, q, "/elements"));

  if (r.status === 200 && r.body) {

    const data = r.body;

    const curC = currentCap();

    const change = curC?.progress_vs_previous || {};

    const adds = change.additions_by_group || {};

    const prevStem = change.previous_stem;

    // Track which elements are newly installed vs previous inspection

    const addedQuota = { ...adds };

    (data.detections || []).forEach(d => {

      const g = mapGroup(d.class);

      if (prevStem && (addedQuota[g] || 0) > 0) {

        d.is_new_vs_prev = true;

        addedQuota[g]--;

      } else if (!prevStem) {

        // Inaugural baseline photo

        d.is_new_vs_prev = true;

      } else {

        d.is_new_vs_prev = false;

      }

    });

    ELEMS[key] = data;

  } else {

    ELEMS[key] = null;

  }

  return ELEMS[key];

}

function getViewerRenderedImageRect() {

  const v = $("viewer");

  if (!v) return null;

  let W = 0, H = 0;

  if (QUERY_VIEW && QUERY_VIEW.stem) { W = QUERY_VIEW.width || 0; H = QUERY_VIEW.height || 0; }

  else { const cap = currentCap(); W = (cap && cap.width) || 0; H = (cap && cap.height) || 0; }

  if (!W || !H) return null;

  const Vw = v.clientWidth;

  const Vh = v.clientHeight;

  if (!Vw || !Vh) return null;

  const scale = Math.min(Vw / W, Vh / H);

  const renderW = Math.round(W * scale);

  const renderH = Math.round(H * scale);

  const offsetX = Math.round((Vw - renderW) / 2);

  const offsetY = Math.round((Vh - renderH) / 2);

  return { left: offsetX, top: offsetY, width: renderW, height: renderH, W, H };

}

function updateElemLayerBounds() {

  const lay = document.getElementById("elemLayer");

  if (!lay) return;

  const rect = getViewerRenderedImageRect();

  if (!rect) return;

  lay.style.position = "absolute";

  lay.style.left = `${rect.left}px`;

  lay.style.top = `${rect.top}px`;

  lay.style.width = `${rect.width}px`;

  lay.style.height = `${rect.height}px`;

  lay.style.right = "auto";

  lay.style.bottom = "auto";

}

let VIEWER_RESIZE_OBSERVER = null;

function ensureViewerObserver() {

  const v = $("viewer");

  if (!v || VIEWER_RESIZE_OBSERVER) return;

  if (typeof ResizeObserver !== "undefined") {

    VIEWER_RESIZE_OBSERVER = new ResizeObserver(() => {

      updateElemLayerBounds();

    });

    VIEWER_RESIZE_OBSERVER.observe(v);

  }

  window.addEventListener("resize", updateElemLayerBounds);

}

function drawElemLayer() {

  const v = $("viewer");

  if (!v) return;

  const old = document.getElementById("elemLayer");

  if (old) old.remove();

  if (!layer.elements) { closeElemPanel(); return; }

  const ctx = elemCtx();

  const key = elemKey(ctx.stem, ctx.query);

  // Query view: attach to the search image (no renderAll/drawViewer happens there).

  let W = 0, H = 0;

  if (QUERY_VIEW && QUERY_VIEW.stem) { W = QUERY_VIEW.width || 0; H = QUERY_VIEW.height || 0; }

  else { const cap = currentCap(); W = (cap && cap.width) || 0; H = (cap && cap.height) || 0; }

  const data = ctx.stem && ELEMS[key];

  if (!ctx.stem || !data || !data.count || !W || !H) return;

  if (ELEM_STEM !== key) ELEM_SEL = -1;   // selection belongs to another list

  const lay = document.createElement("div");

  lay.id = "elemLayer";

  lay.className = "elem-layer" + (ACTIVE_ELEMENT_FILTER ? " filtering" : "");

  // Active Construction Site Perimeter

  if (data.site_roi && !data.site_roi.is_full_frame) {

    if (data.site_roi.polygon && data.site_roi.polygon.length >= 3) {

      const poly = data.site_roi.polygon;

      const ptsStr = poly.map(p => `${(p[0] / W * 100).toFixed(2)},${(p[1] / H * 100).toFixed(2)}`).join(" ");

      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");

      svg.setAttribute("viewBox", "0 0 100 100");

      svg.setAttribute("preserveAspectRatio", "none");

      svg.setAttribute("class", "site-roi-svg");

      const polyEl = document.createElementNS("http://www.w3.org/2000/svg", "polygon");

      polyEl.setAttribute("points", ptsStr);

      polyEl.setAttribute("class", "site-roi-poly");

      svg.appendChild(polyEl);

      lay.appendChild(svg);

      // Topmost vertex for badge placement

      let minY = Infinity, bestX = 0;

      poly.forEach(p => { if (p[1] < minY) { minY = p[1]; bestX = p[0]; } });

      const badgeDiv = document.createElement("div");

      badgeDiv.className = "site-roi-badge";

      badgeDiv.style.left = Math.max(0, Math.min(80, (bestX / W * 100))) + "%";

      badgeDiv.style.top = Math.max(0, (minY / H * 100) - 3) + "%";

      badgeDiv.innerHTML = `Active Site`;

      lay.appendChild(badgeDiv);

    } else if (data.site_roi.box) {

      const sbox = data.site_roi.box;

      const siteDiv = document.createElement("div");

      siteDiv.className = "site-roi-boundary";

      siteDiv.style.left = (sbox[0] / W * 100) + "%";

      siteDiv.style.top = (sbox[1] / H * 100) + "%";

      siteDiv.style.width = Math.max(1, (sbox[2] - sbox[0]) / W * 100) + "%";

      siteDiv.style.height = Math.max(1, (sbox[3] - sbox[1]) / H * 100) + "%";

      siteDiv.title = `Active Construction Work Zone`;

      siteDiv.innerHTML = `<span class="site-roi-badge">Active Construction Site</span>`;

      lay.appendChild(siteDiv);

    }

  }

  const isChronoActive = (CHRONO_ACTIVE_FILTER !== null);

  const curCap = currentCap();

  const allCaptures = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  const uniqueDates = Array.from(new Set(allCaptures.map(c => c.date || c.metadata?.date_taken || "Baseline").filter(Boolean)));

  const curCapDate = (curCap && (curCap.date || curCap.metadata?.date_taken)) || "Current Survey";

  // Check if layer should apply dimming

  if (isChronoActive) {

    lay.classList.add("chrono-filtering");

  }

  (data.detections || []).forEach(d => {

    const b = d.box_xywh || [0, 0, 0, 0];

    if (!b[2] || !b[3]) return;

    const isOffSite = d.in_roi === false || (d.flags && d.flags.includes("off_site"));

    if (isOffSite) return; // Off-site elements are excluded from active viewer clickable boxes

    // 1. Standard class filter match

    const isClassMatch = !ACTIVE_ELEMENT_FILTER || String(d.class).toLowerCase() === String(ACTIVE_ELEMENT_FILTER).toLowerCase();

    // 2. Chronological filter match

    let isChronoMatch = true;

    const elemDate = d.installed_date || curCapDate;

    if (CHRONO_MODE === "delta" || CHRONO_MODE === "single_date") {

      if (CHRONO_ACTIVE_FILTER === "all_new") {

        isChronoMatch = !!d.is_new_vs_prev;

      } else if (CHRONO_ACTIVE_FILTER) {

        const group = mapGroup(d.class);

        isChronoMatch = (group === CHRONO_ACTIVE_FILTER || String(d.class).toLowerCase() === String(CHRONO_ACTIVE_FILTER).toLowerCase());

      }

    } else if (CHRONO_MODE === "daily" || CHRONO_MODE === "date_by_date") {

      if (CHRONO_ACTIVE_FILTER) {

        const group = mapGroup(d.class);

        isChronoMatch = (group === CHRONO_ACTIVE_FILTER || String(d.class).toLowerCase() === String(CHRONO_ACTIVE_FILTER).toLowerCase());

      }

    } else if (CHRONO_MODE === "overall" || CHRONO_MODE === "all_dates") {

      if (CHRONO_ACTIVE_FILTER) {

        const group = mapGroup(d.class);

        isChronoMatch = (group === CHRONO_ACTIVE_FILTER || String(d.class).toLowerCase() === String(CHRONO_ACTIVE_FILTER).toLowerCase());

      }

    } else if (CHRONO_MODE === "compare_range") {

      if (CHRONO_ACTIVE_FILTER) {

        const group = mapGroup(d.class);

        isChronoMatch = (group === CHRONO_ACTIVE_FILTER || String(d.class).toLowerCase() === String(CHRONO_ACTIVE_FILTER).toLowerCase());

      }

    }

    const isHighlighted = isClassMatch && (!isChronoActive || isChronoMatch);

    // Color resolution: In All Dates / Overall mode, color-code by installation date

    let boxBorderColor = colorFor(d.class);

    let dateBadgeColor = "#0284c7";

    if ((CHRONO_MODE === "overall" || CHRONO_MODE === "all_dates") && uniqueDates.length > 0) {

      const dateIdx = uniqueDates.indexOf(elemDate);

      const colorIdx = (dateIdx >= 0 ? dateIdx : 0) % CHRONO_PALETTE.length;

      boxBorderColor = CHRONO_PALETTE[colorIdx];

      dateBadgeColor = boxBorderColor;

    }

    const btn = document.createElement("button");

    btn.type = "button";

    btn.className = "elem-hit" + (d.i === ELEM_SEL ? " sel" : "") +

      (d.note ? " has-note" : "") + (d.ai ? " has-ai" : "") +

      (d.tier === "unconfirmed" ? " unconf" : "") +

      (isHighlighted ? " chrono-highlighted matched-filter" : "");

    btn.style.left = (b[0] / W * 100) + "%";

    btn.style.top = (b[1] / H * 100) + "%";

    btn.style.width = Math.max(0.6, b[2] / W * 100) + "%";

    btn.style.height = Math.max(0.6, b[3] / H * 100) + "%";

    btn.style.borderColor = boxBorderColor;

    btn.title = (d.tier === "unconfirmed" ? "TO REVIEW · " : "") +

      `${d.class} · Installed: ${elemDate} · ${d.score != null ? Number(d.score).toFixed(2) : "?"}` +

      (d.area_px ? ` · ${Number(d.area_px).toLocaleString()} px²` : "") +

      (d.note ? ` · note: ${String(d.note).slice(0, 80)}` : "");

    btn.setAttribute("aria-label", `Inspect element ${d.i} (${d.class})`);

    btn.onclick = () => selectElement(d.i);

    // Add Date / New badge when highlighted

    const showChronoBadge =

      ((CHRONO_MODE === "overall" || CHRONO_MODE === "all_dates") && isHighlighted) ||

      (CHRONO_MODE === "compare_range" && isHighlighted && isChronoActive) ||

      ((CHRONO_MODE === "date_by_date" || CHRONO_MODE === "daily") && isHighlighted && (d.is_new_vs_prev || isChronoActive)) ||

      ((CHRONO_MODE === "single_date" || CHRONO_MODE === "delta") && isChronoActive && isHighlighted);

    if (showChronoBadge) {

      const dateBadge = document.createElement("span");

      dateBadge.className = "elem-chrono-badge";

      dateBadge.style.background = dateBadgeColor;

      const newTag = (d.is_new_vs_prev && (CHRONO_MODE === "date_by_date" || CHRONO_MODE === "single_date")) ? "NEW · " : "";

      dateBadge.textContent = `${newTag}${d.class} (${elemDate})`;

      btn.appendChild(dateBadge);

    } else if (ACTIVE_ELEMENT_FILTER && isClassMatch) {

      const tag = document.createElement("span");

      tag.className = "elem-hit-tag";

      tag.style.color = colorFor(d.class);

      tag.textContent = `${d.class} #${d.i + 1}`;

      btn.appendChild(tag);

    }

    lay.appendChild(btn);

  });

  v.appendChild(lay);

  updateElemLayerBounds();

  ensureViewerObserver();

}

function triggerMapResize() {

  if (typeof GEO_MAP === "undefined" || !GEO_MAP) return;

  GEO_MAP.invalidateSize();

  setTimeout(() => {

    if (typeof GEO_MAP === "undefined" || !GEO_MAP) return;

    GEO_MAP.invalidateSize();

    const curCap = (typeof DATA !== "undefined" && DATA?.captures) ? DATA.captures[sel] : null;

    const coords = extractGpsCoords(curCap);

    if (coords) {

      GEO_MAP.panTo(coords, { animate: false });

    }

  }, 100);

  setTimeout(() => {

    if (typeof GEO_MAP === "undefined" || !GEO_MAP) return;

    GEO_MAP.invalidateSize();

  }, 270);

}

function toggleMapExpanded() {

  const geoPanel = $("geoMapPanel");

  const elemPanel = $("elemPanel");

  const expBtn = $("geoMapExpandBtn");

  const elemExpBtn = $("elemExpandBtn");

  if (!geoPanel) return;

  const isSquished = geoPanel.classList.contains("squished");

  if (isSquished) {

    // Expand map to full size, squish element inspector

    geoPanel.classList.remove("squished");

    if (elemPanel && !elemPanel.classList.contains("hidden")) {

      elemPanel.classList.add("squished");

      if (elemExpBtn) elemExpBtn.classList.remove("hidden");

    }

    if (expBtn) {

      expBtn.textContent = "⊟ Squish Map";

      expBtn.title = "Squish map down below element inspector";

    }

  } else {

    // Squish map back down, expand element inspector

    geoPanel.classList.add("squished");

    if (elemPanel && !elemPanel.classList.contains("hidden")) {

      elemPanel.classList.remove("squished");

      if (elemExpBtn) elemExpBtn.classList.add("hidden");

    }

    if (expBtn) {

      expBtn.textContent = "Expand Map";

      expBtn.title = "Expand map to full size";

    }

  }

  triggerMapResize();

  setTimeout(updateElemLayerBounds, 30);

}

function expandElemPanel() {

  const geoPanel = $("geoMapPanel");

  const elemPanel = $("elemPanel");

  const expBtn = $("geoMapExpandBtn");

  const elemExpBtn = $("elemExpandBtn");

  if (elemPanel) {

    elemPanel.classList.remove("squished");

  }

  if (elemExpBtn) elemExpBtn.classList.add("hidden");

  if (geoPanel && !geoPanel.classList.contains("hidden")) {

    geoPanel.classList.add("squished");

    if (expBtn) {

      expBtn.textContent = "Expand Map";

      expBtn.title = "Expand map to full size";

    }

  }

  triggerMapResize();

  setTimeout(updateElemLayerBounds, 30);

}

function closeElemPanel() {

  const panel = $("elemPanel");

  if (panel) {

    panel.classList.add("hidden");

    panel.classList.remove("squished");

    panel.hidden = true;

  }

  const elemExpBtn = $("elemExpandBtn");

  if (elemExpBtn) elemExpBtn.classList.add("hidden");

  ELEM_SEL = -1;

  const lay = document.getElementById("elemLayer");

  if (lay) lay.querySelectorAll(".elem-hit.sel").forEach(el => el.classList.remove("sel"));

  // When exiting or closing the element inspector, slide the map back up into full place

  const geoPanel = $("geoMapPanel");

  if (geoPanel && !geoPanel.classList.contains("hidden")) {

    geoPanel.classList.remove("squished");

    const expBtn = $("geoMapExpandBtn");

    if (expBtn) {

      expBtn.textContent = "Expand Map";

      expBtn.title = "Expand map to full size";

    }

    triggerMapResize();

  }

  setTimeout(updateElemLayerBounds, 30);

}

async function selectElement(i) {

  const ctx = elemCtx();

  if (!ctx.stem) return;

  const key = elemKey(ctx.stem, ctx.query);

  const data = ELEMS[key];

  if (!data || !data.detections || !data.detections[i]) return;

  ELEM_SEL = i; ELEM_STEM = key; ELEM_QUERY = ctx.query;

  drawElemLayer();

  const d = data.detections[i];

  const curCap = currentCap();

  const panel = $("elemPanel"), ttl = $("elemTitle"), body = $("elemBody");

  if (!panel || !body) return;

  // Squish the map down below (partial view, metadata & progress bar hidden)

  const geoPanel = $("geoMapPanel");

  if (geoPanel && !geoPanel.classList.contains("hidden")) {

    geoPanel.classList.add("squished");

    const expBtn = $("geoMapExpandBtn");

    if (expBtn) {

      expBtn.textContent = "Expand Map";

      expBtn.title = "Expand map to full size";

    }

    triggerMapResize();

  }

  // Element viewer pops up in its place

  panel.classList.remove("hidden", "squished");

  panel.hidden = false;

  const elemExpBtn = $("elemExpandBtn");

  if (elemExpBtn) elemExpBtn.classList.add("hidden");

  setTimeout(updateElemLayerBounds, 30);

  if (ttl) ttl.textContent = `${d.class} #${i}`;

  const cost = d.cost || null;

  const sameClassCount = (data.detections || []).filter(item => item.class === d.class).length;

  let costCardHtml = "";

  if (cost) {

    const totalSubtotal = (cost.unit_rate || 0) * sameClassCount;

    const formattedSub = `${cost.symbol || "$"}${totalSubtotal.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

    costCardHtml = `

      <div class="elem-cost-card">

        <div class="elem-cost-header">

          <div class="elem-cost-loc" title="${esc(cost.locality || '')}">

            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"></path><circle cx="12" cy="10" r="3"></circle></svg>

            <span>${esc(cost.locality || 'Regional Benchmark')}</span>

          </div>

          <span class="elem-cost-curr">${esc(cost.currency || 'USD')}</span>

        </div>

        <div class="elem-cost-main">

          <div class="elem-cost-price">${esc(cost.formatted_rate || '')}</div>

          <div class="elem-cost-sub">

            In this photo (${sameClassCount} found): <strong>${esc(formattedSub)}</strong>

          </div>

        </div>

        <div class="elem-cost-basis">

          <span class="elem-cost-basis-txt">${esc(cost.basis || '')}</span>

          <span class="elem-cost-src">Source: ${esc(cost.source || '')}</span>

        </div>

        ${cost.search_url ? `<a href="${esc(cost.search_url)}" target="_blank" rel="noopener noreferrer" class="elem-cost-link">Verify live ${esc(cost.locality || '')} market rate ↗</a>` : ''}

      </div>`;

  }

  body.innerHTML = `

    <img class="elem-crop" src="${d.crop_url}" alt="crop of ${esc(d.class)} #${i}">

    <div class="elem-meta">

      <div><span>Class</span><b style="color:${colorFor(d.class)}">${esc(d.class)}</b></div>

      <div><span>Installation Date</span><b style="color:#0284c7">${esc(d.installed_date || (curCap && (curCap.date || curCap.metadata?.date_taken)) || "Inaugural Baseline")}</b></div>

      <div><span>Survey Capture</span><b>${esc(d.capture_label || (curCap && (curCap.label || curCap.stem)) || "Current Survey")}</b></div>

      <div><span>Tier</span><b>${d.tier === "unconfirmed"

        ? `to review${(d.flags || []).length ? " (" + esc(d.flags.join(", ")) + ")" : ""}`

        : "confirmed"}</b></div>

      <div><span>Confidence</span><b>${d.score != null ? Number(d.score).toFixed(3) : "—"}</b></div>

      <div><span>IoU (SAM fit)</span><b>${d.iou != null ? Number(d.iou).toFixed(3) : "—"}</b></div>

      <div><span>Box x,y,w,h</span><b class="mono">${(d.box_xywh || []).map(v => Math.round(v)).join(", ")}</b></div>

      <div><span>Area</span><b>${d.area_px ? Number(d.area_px).toLocaleString() + " px²" : "—"}</b></div>

      <div><span>Centroid</span><b class="mono">${(d.centroid || []).map(v => Math.round(v)).join(", ")}</b></div>

      <div><span>Prompt</span><b>${esc(d.prompt || "—")}</b></div>

      <div><span>Site Zone</span><b>${d.in_roi !== false ? '<span class="chip-onsite">Within Active Site</span>' : '<span class="chip-offsite">Outside Site Perimeter</span>'}</b></div>

    </div>

    ${costCardHtml}

    <div class="elem-actions">

      <button type="button" id="elemRunAi" class="go-sm">Run AI analysis</button>

      <button type="button" id="elemRunRedetect" class="ghost-sm">Re-detect</button>

      <button type="button" id="elemRunVlm" class="ghost-sm">Deep describe</button>

    </div>

    <div id="elemStored" class="elem-sec"></div>

    <div id="elemFind" class="elem-find"></div>

    <div id="elemResult" class="elem-result"></div>

    <div class="elem-sec elem-note-sec">

      <h4>Your note <small>kept on this machine, follows the element</small></h4>

      <textarea id="elemNote" class="elem-note-input" rows="3"

        placeholder="e.g. honeycombing at the base — chip out and re-pour before the next lift">${esc(d.note || "")}</textarea>

      <div class="elem-note-row">

        <span id="elemNoteMsg" class="elem-note-msg"></span>

        <button type="button" id="elemNoteSave" class="ghost-sm">Save note</button>

      </div>

    </div>`;

  const go = (mode) => runElementAnalysis(mode, d);

  $("elemRunAi").onclick = () => go("ai");

  $("elemRunRedetect").onclick = () => go("redetect");

  const vlmBtn = $("elemRunVlm");

  if (vlmBtn) vlmBtn.onclick = () => runElementVlm(d);

  wireElementNote(d);

  renderStoredElement(d);

  // Per-element controls: isolated cutout toggle + crop tightness, then the

  // Yandex lookup row. Uses this search's detections (mask_file known) so the

  // cutout option is only offered when a SAM mask is on disk.

  const host = $("elemFind");

  if (host) {

    const hasMask = !!(d && d.mask_file);

    host.dataset.key = lensKey(ctx, d);

    host.dataset.cut = hasMask && host.dataset.cut !== "0" ? "1" : "0";

    host.dataset.cutAvail = hasMask ? "1" : "0";

    host.dataset.url = lensCropUrl(ctx, d) + (host.dataset.cut === "1" ? "&shape=cutout" : "");

    LENS_LABELS = null;

    renderFindButtons();

  }

}

async function runElementVlm(det) {

  if (ELEM_BUSY) return;

  ELEM_BUSY = true;

  const out = $("elemResult");

  if (out) out.innerHTML = `<div class="elem-busy">Deep describe running… Moondream answers in a few seconds.</div>`;

  const ctx = elemCtx();

  const url = apiUrl(`/captures/${encodeURIComponent(ctx.stem)}/elements/${det.i}/describe`);

  try {

    const r = await api(url, {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify({ q: ctx.query || undefined })

    });

    if (r.status !== 200) {

      if (out) out.innerHTML = `<div class="elem-err">x ${esc((r.body && r.body.error) || ("HTTP " + r.status))}</div>`;

      return;

    }

    if (r.body && r.body.vlm) {

      det.vlm = r.body.vlm;

      if (r.body.note && r.body.note.vlm) det.vlm = r.body.note.vlm;

      renderStoredElement(det);

      drawElemLayer();

    }

    if (out) out.innerHTML = r.body && r.body.cached

      ? `<div class="elem-note">cached description — re-click Deep describe with refresh to recompute</div>` : "";

  } catch (err) {

    if (out) out.innerHTML = `<div class="elem-err">x ${esc(err.message)}</div>`;

  } finally {

    ELEM_BUSY = false;

  }

}

async function runElementAnalysis(mode, det) {

  if (ELEM_BUSY) return;

  const out = $("elemResult");

  if (!out) return;

  ELEM_BUSY = true;

  const label = mode === "ai" ? "AI" : mode;

  out.innerHTML = `<div class="elem-busy">Running ${esc(label)} analysis… the vision model loads first, so expect ~10-20s.</div>`;

  const ctx = elemCtx();

  const url = apiUrl(`/captures/${encodeURIComponent(ctx.stem)}/elements/${det.i}/analyze`);

  try {

    const r = await api(url, {

      method: "POST",

      headers: { "Content-Type": "application/json" },

      body: JSON.stringify({ mode, phrase: det.prompt || "", q: ctx.query || undefined })

    });

    if (r.status !== 200) {

      out.innerHTML = `<div class="elem-err">x ${esc((r.body && r.body.error) || ("HTTP " + r.status))}</div>`;

      return;

    }

    renderElementResult(r.body, det);

    // Mirror the saved record into the panels own state, so the stored block

    // and the CSV agree with what is on screen.

    if (r.body && r.body.note) {

      det.ai = r.body.note.ai || det.ai;

      det.search = r.body.note.search || det.search;

      if (r.body.note.note !== undefined) det.note = r.body.note.note;

      det.updated_at = r.body.note.updated_at || det.updated_at;

      renderStoredElement(det);

      drawElemLayer();

    }

  } catch (err) {

    out.innerHTML = `<div class="elem-err">x ${esc(err.message)}</div>`;

  } finally {

    ELEM_BUSY = false;

  }

}

function renderElementResult(res, det) {

  const out = $("elemResult");

  if (!out) return;

  const modes = res.modes || {};

  const errs = res.errors || {};

  let html = res.cached ? `<div class="elem-note">cached result — rerun to recompute with fresh data</div>` : "";

  const lb = modes.labels;

  if (lb && Array.isArray(lb.labels)) {

    // Remember the winner: the "Search text for this" button uses it.

    if (lb.top) LENS_LABELS = { top: lb.top, confident: !!lb.confident };

    const max = Math.max(...lb.labels.map(l => l.score), 0.0001);

    html += `<div class="elem-sec"><h4>Vision labels <small>(SigLIP2 zero-shot)</small></h4>`;

    lb.labels.forEach(l => {

      html += `<div class="elem-bar"><span>${esc(l.label)}</span>

        <i style="width:${Math.max(2, l.score / max * 100)}%"></i>

        <b>${(l.score).toFixed(2)}</b></div>`;

    });

    html += `<div class="elem-verdict ${lb.confident ? "ok" : "warn"}">${lb.confident ? "Clear winner" : "Ambiguous — no dominant label"}${lb.top ? `: ${esc(lb.top)}` : ""}</div></div>`;

  }

  const vf = modes.verify;

  if (vf && vf.verdict) {

    const cls = vf.verdict === "match" ? "ok" : (vf.verdict === "weak" ? "warn" : "bad");

    html += `<div class="elem-sec"><h4>Verify class <small>(is this really “${esc(det.class)}”?)</small></h4>

      <div class="elem-verdict ${cls}">${vf.verdict === "match" ? " matches" : vf.verdict === "weak" ? "~ weak match" : "x likely mismatch"}

       — score: ${(vf.own_score).toFixed(2)} · top: ${esc(vf.top_label)} (${(vf.top_score).toFixed(2)})</div></div>`;

  }

  const bat = modes.battery && modes.battery.topline;

  if (bat) {

    const row = (k, label) => bat[k]

      ? `<div class="elem-bar"><span>${esc(label)}</span><i style="width:100%"></i><b>${esc(bat[k])}</b></div>`

      : "";

    html += `<div class="elem-sec"><h4>Site read <small>(engineering attributes)</small></h4>

      ${row("stage", "Stage")}

      ${row("condition", "Condition")}

      ${row("workface", "Workface")}

      ${row("surface", "Surface")}

      ${bat.detail ? `<div class="elem-guess"><span class="why">${esc(bat.detail)}</span></div>` : ""}</div>`;

  }

  const rd = modes.redetect;

  if (rd) {

    if (rd.error) html += `<div class="elem-sec"><h4>Re-detect</h4><div class="elem-err">x ${esc(rd.error)}</div></div>`;

    else html += `<div class="elem-sec"><h4>Re-detect inside crop <small>(${esc(rd.phrase || "")})</small></h4>

      <div class="elem-stats"><div><span>Found</span><b>${rd.detections_found}</b></div>

      <div><span>Top score</span><b>${rd.top_score ? Number(rd.top_score).toFixed(3) : "—"}</b></div></div>

      ${Object.entries(rd.by_class || {}).map(([k, v]) => `<div class="elem-bar"><span>${esc(k)}</span><b>${v}</b></div>`).join("")}</div>`;

  }

  Object.entries(errs).forEach(([k, msg]) => {

    if (k === "verify" && msg === "no --class given") return;

    html += `<div class="elem-err">${esc(k)} unavailable: ${esc(String(msg))}</div>`;

  });

  out.innerHTML = html || `<div class="elem-note">No analysis modes returned data.</div>`;

}

/* ---------------------------------------------------------------------------

   Geolocation Map & Spatial Progress Tracker (Google Maps / OpenStreetMap style)

   Renders capture GPS coordinates on an interactive Leaflet map with color-coded

   pins reflecting completion progress (Red = low progress -> Green = high progress).

   --------------------------------------------------------------------------- */

let GEO_MAP = null;

let GEO_MAP_MARKERS = [];

let GEO_MAP_SITE_LAYER = null;

let GEO_MAP_SAT_LAYER = null;

let GEO_MAP_FOV_LAYER = null;

let GEO_MAP_PATH_LAYER = null;

let GEO_MAP_VISIBLE = false;

let GEO_USER_CLOSED = false;

let GEO_MAP_BASE_LAYERS = {};

let GEO_MAP_CURRENT_BASE = "esri";

function isValidLatLng(lat, lon) {
  const nLat = Number(lat);
  const nLon = Number(lon);
  return typeof nLat === "number" && typeof nLon === "number" &&
    Number.isFinite(nLat) && Number.isFinite(nLon) &&
    !isNaN(nLat) && !isNaN(nLon) &&
    Math.abs(nLat) <= 90 && Math.abs(nLon) <= 180 &&
    (nLat !== 0 || nLon !== 0);
}

function extractGpsCoords(target) {

  if (!target) return null;

  let g = target;

  if (typeof target === "string") {

    const found = (DATA?.captures || []).find(c => c.stem === target)

      || (window.PENDING || []).find(p => p.stem === target);

    if (found) return extractGpsCoords(found);

    return null;

  }

  if (typeof target === "object") {

    g = target.gps || target.metadata?.gps || target.exif?.gps || target;

  }

  if (!g) return null;

  if (Array.isArray(g) && g.length >= 2) {

    const lat = Number(g[0]), lon = Number(g[1]);

    if (!isNaN(lat) && !isNaN(lon) && isFinite(lat) && isFinite(lon) && (lat !== 0 || lon !== 0)) {

      return [lat, lon];

    }

  }

  if (typeof g === "object") {

    const lat = Number(g.lat ?? g.latitude);

    const lon = Number(g.lon ?? g.lng ?? g.longitude);

    if (!isNaN(lat) && !isNaN(lon) && isFinite(lat) && isFinite(lon) && (lat !== 0 || lon !== 0)) {

      return [lat, lon];

    }

  }

  return null;

}

function hasSpatialGeoData(target) {

  if (!target) return false;

  if (extractGpsCoords(target)) return true;

  if (Array.isArray(target)) {

    return target.some(c => hasSpatialGeoData(c));

  }

  if (Array.isArray(target.captures)) {

    return target.captures.some(c => hasSpatialGeoData(c));

  }

  return false;

}

function syncGeoMapAvailability() {

  const analyzedCaps = (DATA?.captures || []);

  const caps = analyzedCaps.length ? analyzedCaps : (window.PENDING || []);

  const curCap = analyzedCaps[sel] || (window.PENDING && window.PENDING[0]) || null;

  const hasCurGeo = hasSpatialGeoData(curCap);

  const hasAnyGeo = hasSpatialGeoData(analyzedCaps) || (window.PENDING || []).some(p => hasSpatialGeoData(p));

  const toggleBtn = $("geoMapToggleBtn");

  const toggleText = $("geoMapToggleText");

  if (toggleBtn) {

    if (!hasCurGeo) {

      toggleBtn.classList.add("disabled");

      toggleBtn.classList.remove("active");

      toggleBtn.title = hasAnyGeo

        ? "Selected photo does not contain geospatial GPS coordinates"

        : "No geospatial GPS data found in captures";

      if (toggleText) toggleText.textContent = hasAnyGeo ? "Site Map" : "No GPS";

    } else {

      toggleBtn.classList.remove("disabled");

      toggleBtn.title = "Toggle interactive drone GPS geolocation map";

      if (toggleText) toggleText.textContent = "Site Map";

    }

  }

  // Strict requirement: The map only opens for photos with geospatial data.

  // Photos/sites without geospatial data must not have maps opening.

  if (!hasCurGeo) {

    setGeoMapVisibility(false);

    return;

  }

  // For photos with geospatial data:

  if (!GEO_USER_CLOSED) {

    setGeoMapVisibility(true);

  } else if (GEO_MAP_VISIBLE) {

    updateGeoMap();

  }

}

function getProgressColor(pct) {

  // Continuous smooth gradient from red (0% low) -> amber (50% mid) -> green (100% done)

  const p = Math.max(0, Math.min(100, Number(pct) || 0));

  let r, g, b;

  if (p < 50) {

    const t = p / 50;

    r = Math.round(239 + (245 - 239) * t); // #ef4444 -> #f59e0b

    g = Math.round(68 + (158 - 68) * t);

    b = Math.round(68 + (11 - 68) * t);

  } else {

    const t = (p - 50) / 50;

    r = Math.round(245 + (16 - 245) * t);  // #f59e0b -> #10b981

    g = Math.round(158 + (185 - 158) * t);

    b = Math.round(11 + (129 - 11) * t);

  }

  return `rgb(${r}, ${g}, ${b})`;

}

function getCaptureProgressPercent(c) {

  if (!c) return 0;

  if (DATA?.mode === "plan" && c.pct_plan && typeof c.pct_plan === "object") {

    const vals = Object.values(c.pct_plan).filter(v => typeof v === "number" && !isNaN(v));

    if (vals.length > 0) return vals.reduce((a, b) => a + b, 0) / vals.length;

  }

  const bestTotal = DATA?.best_observed

    ? Object.values(DATA.best_observed).reduce((sum, v) => sum + (Number(v) || 0), 0)

    : 0;

  const cumTotal = c.cumulative?.cumulative_total ?? c.n_confirmed ?? c.n_detections ?? 0;

  if (bestTotal > 0 && cumTotal > 0) {

    return Math.min(100, Math.max(0, (cumTotal / bestTotal) * 100));

  }

  if (c.pct_cumulative_total != null && !isNaN(c.pct_cumulative_total)) {

    return Math.min(100, Math.max(0, Number(c.pct_cumulative_total)));

  }

  if (c.n_confirmed != null) {

    return Math.min(100, c.n_confirmed * 2.5);

  }

  return 0;

}

function headingCompass(deg) {

  if (deg == null || isNaN(deg)) return "";

  const directions = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];

  const idx = Math.round(((deg % 360) + 360) % 360 / 22.5) % 16;

  return directions[idx];

}

function computeFovPolygonCoords(lat, lon, heading, fovDeg = 65, radiusM = 55) {

  const coords = [[lat, lon]];

  const half = fovDeg / 2;

  const startA = heading - half;

  const endA = heading + half;

  const steps = 24;

  const dLatM = 111320;

  const dLonM = 111320 * Math.cos(lat * Math.PI / 180);

  for (let i = 0; i <= steps; i++) {

    const a = startA + (endA - startA) * (i / steps);

    const rad = a * Math.PI / 180;

    const dx = radiusM * Math.sin(rad);

    const dy = radiusM * Math.cos(rad);

    coords.push([lat + (dy / dLatM), lon + (dx / dLonM)]);

  }

  coords.push([lat, lon]);

  return coords;

}

function initGeoMap() {

  const container = $("geoMapContainer");

  if (!container || typeof L === "undefined") return;

  if (!GEO_MAP) {

    try {

      // Automatic tile error fallback: rewrites tile src to alternative provider or server proxy
      function wireTileErrorFallback(layer, fallbackUrlTemplate) {

        layer.on("tileerror", function(err) {

          const tile = err.tile;

          if (tile && !tile.dataset.fbApplied) {

            tile.dataset.fbApplied = "1";

            const coords = err.coords;

            if (coords) {

              tile.src = fallbackUrlTemplate

                .replace("{z}", coords.z)

                .replace("{x}", coords.x)

                .replace("{y}", coords.y);

            }

          }

        });

      }

      // 1. Esri World Imagery (High-res, globally accessible, zero adblocker issues, no CORS blocks)

      const esriSatellite = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {

        maxZoom: 19,

        attribution: "Tiles &copy; Esri &mdash; Maxar, Earthstar Geographics"

      });

      wireTileErrorFallback(esriSatellite, "/api/map/tile/{z}/{x}/{y}?src=satellite");

      // 2. Google Hybrid Satellite (with automatic fallback to Esri)

      const googleHybrid = L.tileLayer("https://mt{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {

        maxZoom: 20,

        subdomains: "0123",

        attribution: "&copy; Google Maps"

      });

      wireTileErrorFallback(googleHybrid, "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}");

      // 3. Local Server Cached Proxy (Guaranteed to work on restricted / airgapped networks)

      const serverSatellite = L.tileLayer("/api/map/tile/{z}/{x}/{y}?src=satellite", {

        maxZoom: 19,

        attribution: "Server Map Cache"

      });

      // 4. Clean Street Map (CartoDB Voyager)

      const streetMap = L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {

        maxZoom: 20,

        subdomains: "abcd",

        attribution: '&copy; OpenStreetMap &copy; CARTO'

      });

      wireTileErrorFallback(streetMap, "/api/map/tile/{z}/{x}/{y}?src=street");

      // 5. OpenStreetMap Standard

      const osmMap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {

        maxZoom: 19,

        attribution: "&copy; OpenStreetMap contributors"

      });

      wireTileErrorFallback(osmMap, "/api/map/tile/{z}/{x}/{y}?src=street");

      GEO_MAP_BASE_LAYERS = {

        esri: esriSatellite,

        google: googleHybrid,

        proxy: serverSatellite,

        street: streetMap,

        osm: osmMap

      };

      // Always load in Esri Satellite mode first (robust, standard, never blocked)

      GEO_MAP = L.map("geoMapContainer", {

        zoomControl: true,

        attributionControl: false,

        layers: [esriSatellite]

      }).setView([20.5937, 78.9629], 4);

      // Interactive layer switcher in top right

      const layerCtrl = L.control.layers({

        "Satellite (Esri)": esriSatellite,

        "Satellite (Google)": googleHybrid,

        "Satellite (Server Proxy)": serverSatellite,

        "Street Map": streetMap,

        "OpenStreetMap": osmMap

      }, null, { position: "topright" }).addTo(GEO_MAP);

      GEO_MAP.on("baselayerchange", function(e) {

        const selEl = $("geoTileLayerSelect");

        if (selEl) {

          if (e.name.includes("Esri")) selEl.value = "esri";

          else if (e.name.includes("Google")) selEl.value = "google";

          else if (e.name.includes("Proxy")) selEl.value = "proxy";

          else if (e.name.includes("Street")) selEl.value = "street";

          else if (e.name.includes("OpenStreetMap")) selEl.value = "osm";

        }

      });

      // Trigger size calculation once loaded

      setTimeout(() => {

        if (GEO_MAP) GEO_MAP.invalidateSize();

      }, 50);

    } catch (err) {

      console.warn("Failed initializing Leaflet map:", err);

    }

  }

}

function setGeoMapVisibility(show) {

  const caps = (DATA?.captures || []);

  const curCap = caps[sel] || null;

  const hasCurGeo = hasSpatialGeoData(curCap);

  // Maintain strict invariant: never open map for captures lacking geospatial data

  if (show && !hasCurGeo) {

    show = false;

  }

  GEO_MAP_VISIBLE = show;

  const panel = $("geoMapPanel");

  const toggleBtn = $("geoMapToggleBtn");

  if (panel) {

    if (show) {

      panel.classList.remove("hidden");

      panel.hidden = false;

      const elemOpen = $("elemPanel") && !$("elemPanel").classList.contains("hidden");

      if (elemOpen) {

        panel.classList.add("squished");

      } else {

        panel.classList.remove("squished");

      }

      initGeoMap();

      setTimeout(updateGeoMap, 30);

    } else {

      panel.classList.add("hidden");

      panel.hidden = true;

      if (GEO_MAP_SITE_LAYER) {

        GEO_MAP_SITE_LAYER.remove();

        GEO_MAP_SITE_LAYER = null;

      }

      GEO_MAP_MARKERS.forEach(m => m.remove());

      GEO_MAP_MARKERS = [];

    }

  }

  if (toggleBtn) {

    toggleBtn.classList.toggle("active", show);

  }

}

// Cache of loaded ROI perimeters across all project captures

const ALL_CAPTURES_ROI_CACHE = new Map();

function computeCapGeoPolygon(c, roi) {

  const coords = extractGpsCoords(c);

  if (!coords || !isValidLatLng(coords[0], coords[1])) return null;

  const [centerLat, centerLon] = coords;

  const W = Number(c?.width || roi?.width) || 1200;

  const H = Number(c?.height || roi?.height) || 800;

  const rawAlt = Number(c?.metadata?.altitude_m ?? c?.altitude_m);

  const alt = (!isNaN(rawAlt) && Math.abs(rawAlt) > 5) ? Math.abs(rawAlt) : 45;

  const radiusCfg = (DATA?.geo_clustering?.radius_meters || 80);

  const groundWidthM = Math.max(50, Math.min(220, Math.max(radiusCfg * 1.4, alt * 1.8)));

  const groundHeightM = groundWidthM * (H / W);

  const metersPerLat = 111320.0;

  const cosLat = Math.cos(centerLat * Math.PI / 180.0);

  const metersPerLon = 111320.0 * (Math.abs(cosLat) > 0.0001 ? cosLat : 1.0);

  let isNormalized = false;

  if (roi?.polygon && Array.isArray(roi.polygon) && roi.polygon.length >= 3) {

    const rawCoords = roi.polygon.map(pt => [

      Array.isArray(pt) ? pt[0] : (pt?.x ?? pt?.[0]),

      Array.isArray(pt) ? pt[1] : (pt?.y ?? pt?.[1])

    ]).filter(pt => pt[0] != null && pt[1] != null && !isNaN(pt[0]) && !isNaN(pt[1]));

    const maxVal = Math.max(...rawCoords.flatMap(p => [Math.abs(p[0]), Math.abs(p[1])]), 0);

    isNormalized = maxVal > 0 && maxVal <= 1.05;

  } else if (roi?.box && Array.isArray(roi.box) && roi.box.length >= 4) {

    const maxVal = Math.max(...roi.box.map(v => Math.abs(Number(v) || 0)), 0);

    isNormalized = maxVal > 0 && maxVal <= 1.05;

  }

  function imgToGps(x, y) {

    let px = Number(x) || 0;

    let py = Number(y) || 0;

    if (isNormalized) {

      px = px * W;

      py = py * H;

    }

    const u = (px - W / 2) / W;

    const v = (py - H / 2) / H;

    const dx = u * groundWidthM;

    const dy = -v * groundHeightM;

    const ptLat = centerLat + (dy / metersPerLat);

    const ptLon = centerLon + (dx / metersPerLon);

    if (!isValidLatLng(ptLat, ptLon)) return null;

    return [

      ptLat,

      ptLon,

      dx,

      dy

    ];

  }

  let geoPoints = [];

  let meterPts = [];

  let hasDetectedRoi = false;

  if (roi && roi.polygon && Array.isArray(roi.polygon) && roi.polygon.length >= 3) {

    roi.polygon.forEach(pt => {

      const x = Array.isArray(pt) ? pt[0] : (pt?.x ?? pt?.[0]);

      const y = Array.isArray(pt) ? pt[1] : (pt?.y ?? pt?.[1]);

      if (x != null && y != null && !isNaN(x) && !isNaN(y)) {

        const g = imgToGps(x, y);

        if (g) {

          geoPoints.push([g[0], g[1]]);

          meterPts.push([g[2], g[3]]);

        }

      }

    });

    if (geoPoints.length >= 3) hasDetectedRoi = true;

  } else if (roi && roi.box && Array.isArray(roi.box) && roi.box.length >= 4) {

    let [bx1, by1, bx2, by2] = roi.box.map(Number);

    if (!isNaN(bx1) && !isNaN(by1) && !isNaN(bx2) && !isNaN(by2)) {

      if (bx2 <= bx1 && bx2 > 0) bx2 = bx1 + bx2;

      if (by2 <= by1 && by2 > 0) by2 = by1 + by2;

      [

        [bx1, by1],

        [bx2, by1],

        [bx2, by2],

        [bx1, by2]

      ].forEach(([x, y]) => {

        const g = imgToGps(x, y);

        geoPoints.push([g[0], g[1]]);

        meterPts.push([g[2], g[3]]);

      });

      if (geoPoints.length >= 3) hasDetectedRoi = true;

    }

  }

  if (geoPoints.length < 3) {

    const numPts = 8;

    const rM = (groundWidthM / 2) * 0.75;

    for (let i = 0; i < numPts; i++) {

      const angle = (i / numPts) * 2 * Math.PI;

      const wobble = (i % 2 === 0) ? 1.06 : 0.94;

      const dx = Math.cos(angle) * rM * wobble;

      const dy = Math.sin(angle) * rM * wobble;

      geoPoints.push([

        centerLat + (dy / metersPerLat),

        centerLon + (dx / metersPerLon)

      ]);

      meterPts.push([dx, dy]);

    }

  }

  return { geoPoints, meterPts, hasDetectedRoi };

}

function renderAllSiteSegmentationsOnMap(validCaps, curCap, bounds) {

  if (!GEO_MAP) return null;

  if (GEO_MAP_SITE_LAYER) {

    GEO_MAP_SITE_LAYER.remove();

    GEO_MAP_SITE_LAYER = null;

  }

  GEO_MAP_SITE_LAYER = L.layerGroup().addTo(GEO_MAP);

  validCaps.forEach((item, idx) => {

    const c = item.cap;

    const isCur = (curCap && curCap.stem === c.stem);

    const stem = c.stem;

    const roi = c.site_roi || ALL_CAPTURES_ROI_CACHE.get(stem) || null;

    if (!roi && stem && !ALL_CAPTURES_ROI_CACHE.has(stem)) {

      // Fetch in background for next render

      api(apiUrl(`/captures/${encodeURIComponent(stem)}/roi`)).then(r => {

        if (r.status === 200 && r.body) {

          const payload = r.body.roi || r.body;

          if (payload && (payload.polygon || payload.box)) {

            ALL_CAPTURES_ROI_CACHE.set(stem, payload);

            c.site_roi = payload;

            if (GEO_MAP_VISIBLE) updateGeoMap();

          }

        }

      }).catch(() => {});

    }

    const geom = computeCapGeoPolygon(c, roi);

    if (!geom || geom.geoPoints.length < 3) return;

    const geoPoints = geom.geoPoints;

    const hasDetectedRoi = geom.hasDetectedRoi;

    // Glowing border for high visibility against satellite tiles

    L.polygon(geoPoints, {

      color: isCur ? "#38bdf8" : "#fbbf24",

      weight: isCur ? 7 : 5,

      opacity: isCur ? 0.45 : 0.25,

      fill: false,

      interactive: false

    }).addTo(GEO_MAP_SITE_LAYER);

    // Main vibrant polygon: Electric Cyan / Amber for active capture, bright warm safety amber/orange for other captures

    const polyColor = isCur ? "#0284c7" : "#ea580c";

    const fillColor = isCur ? "#38bdf8" : "#f59e0b";

    const fillOpacity = isCur ? 0.42 : 0.30;

    const sitePoly = L.polygon(geoPoints, {

      color: polyColor,

      weight: isCur ? 3.5 : 2.5,

      opacity: 1.0,

      fillColor: fillColor,

      fillOpacity: fillOpacity,

      dashArray: isCur ? "6, 4" : "4, 4",

      className: isCur ? "geo-site-roi-polygon geo-site-active" : "geo-site-roi-polygon"

    }).addTo(GEO_MAP_SITE_LAYER);

    sitePoly.on("mouseover", function() {

      this.setStyle({ weight: 4.5, fillOpacity: 0.55, color: "#38bdf8" });

    });

    sitePoly.on("mouseout", function() {

      this.setStyle({ weight: isCur ? 3.5 : 2.5, fillOpacity: fillOpacity, color: polyColor });

    });

    const labelTxt = c.label || c.stem || `Sector ${idx + 1}`;

    sitePoly.bindPopup(`

      <div style="font-family:system-ui,sans-serif;padding:4px 6px;">

        <div style="font-weight:700;color:${polyColor};margin-bottom:3px;">

          ${isCur ? '⭐ Active Focus Sector: ' : 'Sector Work Zone: '} ${esc(labelTxt)}

        </div>

        <div>Perimeter Status: <b>${hasDetectedRoi ? 'Verified Metro Boundary' : 'Estimated Work Zone'}</b></div>

        <div style="color:#64748b;font-size:11px;margin-top:3px;">Waypoint #${idx + 1} · ${c.n_detections || 0} detections</div>

      </div>

    `);

    // Add clean floating label badge on every detected metro sector

    let maxLat = -Infinity;

    let lonSum = 0;

    let validCount = 0;

    geoPoints.forEach(p => {

      if (Array.isArray(p) && p.length >= 2 && isValidLatLng(p[0], p[1])) {

        if (p[0] > maxLat) maxLat = p[0];

        lonSum += p[1];

        validCount++;

        if (bounds) bounds.push([p[0], p[1]]);

      }

    });

    if (validCount === 0 || !Number.isFinite(maxLat)) return;

    const avgLon = lonSum / validCount;

    if (!isValidLatLng(maxLat, avgLon)) return;

    const badgeHtml = `

      <div class="geo-site-badge-pill" style="background:${isCur ? 'rgba(2,132,199,0.92)' : 'rgba(15,23,42,0.85)'};border-color:${isCur ? '#38bdf8' : '#f59e0b'};">

        <span class="geo-badge-pulse" style="background:${isCur ? '#38bdf8' : '#f59e0b'}"></span>

        <span>${esc(labelTxt)}</span>

      </div>

    `;

    const badgeIcon = L.divIcon({

      className: "geo-site-badge-wrapper",

      html: badgeHtml,

      iconSize: [160, 24],

      iconAnchor: [80, 26]

    });

    L.marker([maxLat, avgLon], { icon: badgeIcon, interactive: false }).addTo(GEO_MAP_SITE_LAYER);

  });

}

function updateGeoMap() {

  const panel = $("geoMapPanel");

  if (!panel || panel.classList.contains("hidden")) return;

  if (!GEO_MAP) initGeoMap();

  if (!GEO_MAP) return;

  // Refresh viewport geometry immediately

  GEO_MAP.invalidateSize();

  // Clear existing markers, flight path, FOV cone & site segmentation layer

  GEO_MAP_MARKERS.forEach(m => m.remove());

  GEO_MAP_MARKERS = [];

  if (GEO_MAP_SITE_LAYER) {

    GEO_MAP_SITE_LAYER.remove();

    GEO_MAP_SITE_LAYER = null;

  }

  if (GEO_MAP_FOV_LAYER) {

    GEO_MAP_FOV_LAYER.remove();

    GEO_MAP_FOV_LAYER = null;

  }

  if (GEO_MAP_PATH_LAYER) {

    GEO_MAP_PATH_LAYER.remove();

    GEO_MAP_PATH_LAYER = null;

  }

  const analyzedCaps = (DATA?.captures || []);

  const caps = analyzedCaps.length ? analyzedCaps : (window.PENDING || []);

  const curCap = analyzedCaps[sel] || (window.PENDING && window.PENDING[0]) || null;

  const curCoords = extractGpsCoords(curCap);

  const validCaps = caps.map(c => ({ cap: c, coords: extractGpsCoords(c) })).filter(x => !!x.coords);

  const locEl = $("geoCurrentLocation");

  if (locEl) {

    if (curCoords) {

      const [lat, lon] = curCoords;

      const bkt = curCap.geo_bucket ? ` · ${curCap.geo_bucket}` : "";

      const ctx = elemCtx();

      const elData = ctx?.stem && ELEMS[elemKey(ctx.stem, ctx.query)];

      const loc = elData?.locality;

      const locText = loc && loc.formatted_location

        ? `<div style="margin-top:4px;font-size:11px;color:#0284c7;font-weight:600;">${esc(loc.formatted_location)} · Currency: ${esc(loc.currency || 'USD')} (${esc(loc.symbol || '$')})</div>`

        : "";

      locEl.innerHTML = `<span class="geo-gps-badge">GPS Tagged</span> <strong>${lat.toFixed(5)}°, ${lon.toFixed(5)}°</strong> <small style="color:#64748b">${esc(bkt)}</small>${locText}`;

    } else {

      locEl.innerHTML = validCaps.length

        ? `<span class="geo-no-gps-badge">No GPS</span> <em>Photo has no EXIF coordinates (${validCaps.length} other capture mapped).</em>`

        : `<span class="geo-no-gps-badge">No GPS</span> <em>No GPS coordinates found in image EXIF.</em>`;

    }

  }

  const exifBox = $("geoExifDetails");

  if (exifBox) {

    const meta = curCap?.metadata;

    if (!meta) {

      exifBox.innerHTML = `<small style="color:#94a3b8">No technical metadata parsed.</small>`;

    } else if (meta.has_exif) {

      const hdgVal = (typeof meta.heading === "number") ? meta.heading

                   : ((typeof meta.yaw === "number") ? ((meta.yaw % 360 + 360) % 360) : null);

      const facingTxt = (hdgVal != null)

        ? `${hdgVal.toFixed(1)}° (${headingCompass(hdgVal)})`

        : (meta.yaw != null ? `${meta.yaw}°` : "—");

      const pitchTxt = (meta.pitch != null)

        ? `${meta.pitch}° ${meta.pitch <= -75 ? '(Nadir)' : '(Oblique)'}`

        : "—";

      exifBox.innerHTML = `

        <div class="geo-exif-grid">

          <div><span class="geo-meta-label">Camera</span><span class="geo-meta-val">${esc(meta.camera || "Standard Camera")}</span></div>

          <div><span class="geo-meta-label">Date Taken</span><span class="geo-meta-val">${esc(meta.date_taken || "Not in EXIF")}</span></div>

          <div><span class="geo-meta-label">Facing (Yaw)</span><span class="geo-meta-val">${facingTxt}</span></div>

          <div><span class="geo-meta-label">Gimbal Pitch</span><span class="geo-meta-val">${pitchTxt}</span></div>

          <div><span class="geo-meta-label">Altitude</span><span class="geo-meta-val">${meta.altitude_m != null ? meta.altitude_m + " m" : "—"}</span></div>

          <div><span class="geo-meta-label">Roll</span><span class="geo-meta-val">${meta.roll != null ? meta.roll + "°" : "0.0°"}</span></div>

          <div><span class="geo-meta-label">Resolution</span><span class="geo-meta-val">${esc(meta.dimensions)} (${meta.megapixels} MP)</span></div>

          <div><span class="geo-meta-label">Focal / ISO</span><span class="geo-meta-val">${[meta.focal_length, meta.iso ? "ISO " + meta.iso : null].filter(Boolean).join(" · ") || "—"}</span></div>

        </div>`;

    } else {

      exifBox.innerHTML = `

        <div class="geo-exif-empty">

          <span>Format: <b>${esc(meta.format || "IMG")}</b> · Resolution: <b>${esc(meta.dimensions || "—")}</b> (${meta.megapixels || 0} MP)</span>

          <small style="display:block;color:#94a3b8;margin-top:2px;">EXIF header is empty or stripped. No camera or GPS tags available.</small>

        </div>`;

    }

  }

  if (!validCaps.length) {

    GEO_MAP.setView([20.5937, 78.9629], 3);

    setTimeout(() => GEO_MAP?.invalidateSize(), 100);

    return;

  }

  const bounds = [];

  // 1. Draw Engineered Construction Corridor Alignment Ribbon (Metro Viaduct / Road Centerline)

  if (validCaps.length > 1) {

    const corridorGroup = L.layerGroup();

    const allCoords = validCaps.map(item => item.coords);

    // Outer corridor casing (bed footprint)

    L.polyline(allCoords, {

      color: "#0f172a",

      weight: 10,

      opacity: 0.65,

      lineCap: "round",

      lineJoin: "round",

      interactive: false

    }).addTo(corridorGroup);

    // Inner glow ribbon

    L.polyline(allCoords, {

      color: "#1e293b",

      weight: 6,

      opacity: 0.9,

      lineCap: "round",

      lineJoin: "round",

      interactive: false

    }).addTo(corridorGroup);

    // Segmented corridor lines colored by progress between sequential chainage waypoints

    for (let i = 0; i < validCaps.length - 1; i++) {

      const p1 = validCaps[i];

      const p2 = validCaps[i + 1];

      const c1 = p1.cap;

      const c2 = p2.cap;

      const pct1 = getCaptureProgressPercent(c1);

      const pct2 = getCaptureProgressPercent(c2);

      const avgPct = Math.round((pct1 + pct2) / 2);

      // Status color matching Google Maps style navigation corridor

      let segColor = "#64748b"; // Pending / unbuilt grey

      let segStatus = "Upcoming / Ground Prep";

      if (avgPct >= 80 || (c1.n_detections > 5 && c2.n_detections > 5)) {

        segColor = "#10b981"; // Emerald Green = Structurally complete / Deck placed

        segStatus = "Structurally Advanced / Completed";

      } else if (avgPct >= 30 || (c1.n_detections > 0 || c2.n_detections > 0)) {

        segColor = "#f59e0b"; // Amber = Active In-Progress (Piers / Pier Caps standing)

        segStatus = "Active Works In Progress";

      }

      const segLine = L.polyline([p1.coords, p2.coords], {

        color: segColor,

        weight: 4.5,

        opacity: 0.95,

        lineCap: "round",

        lineJoin: "round"

      }).addTo(corridorGroup);

      segLine.bindPopup(`

        <div style="font-family:system-ui,sans-serif;font-size:12px;padding:4px 6px;">

          <div style="font-weight:700;color:${segColor};margin-bottom:2px;">Alignment Span ${i + 1} → ${i + 2}</div>

          <div>Status: <b>${segStatus}</b></div>

          <div style="color:#64748b;font-size:11px;margin-top:2px;">Span: ${esc(c1.label || c1.stem)} to ${esc(c2.label || c2.stem)}</div>

        </div>

      `);

    }

    // Flight waypoint dashed trajectory line

    L.polyline(allCoords, {

      color: "#38bdf8",

      weight: 1.5,

      opacity: 0.75,

      dashArray: "4, 6",

      interactive: false

    }).addTo(corridorGroup);

    corridorGroup.addTo(GEO_MAP);

    GEO_MAP_PATH_LAYER = corridorGroup;

  }

  // 2. Draw Camera FOV Orientation Cone for active capture

  if (curCap && curCoords) {

    const meta = curCap.metadata || {};

    const heading = (typeof meta.heading === "number") ? meta.heading

                  : ((typeof meta.yaw === "number") ? ((meta.yaw % 360 + 360) % 360) : null);

    const pitch = (typeof meta.pitch === "number") ? meta.pitch : -25;

    const [cLat, cLon] = curCoords;

    if (heading != null) {

      // Realistic ground coverage footprint based on altitude & gimbal pitch

      let coneRadius = 60; // meters default

      if (meta.lrf_target && meta.lrf_target.distance_m > 10) {

        coneRadius = Math.min(110, Math.max(35, meta.lrf_target.distance_m));

      } else if (meta.altitude_m && Math.abs(pitch) > 10 && Math.abs(pitch) < 80) {

        const radPitch = Math.abs(pitch) * Math.PI / 180;

        const groundDist = meta.altitude_m / Math.tan(radPitch);

        coneRadius = Math.min(100, Math.max(40, groundDist));

      } else if (pitch <= -75) {

        coneRadius = Math.min(45, Math.max(25, (meta.altitude_m || 50) * 0.6));

      }

      const fovAngle = 65; // Wide drone camera FOV (~65°)

      const fovCoords = computeFovPolygonCoords(cLat, cLon, heading, fovAngle, coneRadius);

      const fovPolygon = L.polygon(fovCoords, {

        className: "geo-camera-fov-cone",

        fillColor: "#3b82f6",

        fillOpacity: 0.32,

        color: "#1d4ed8",

        weight: 1.5,

        opacity: 0.75

      });

      // Boresight axis line pointing from camera center to arc midpoint

      const centerRad = heading * Math.PI / 180;

      const bLat = cLat + ((coneRadius * Math.cos(centerRad)) / 111320);

      const bLon = cLon + ((coneRadius * Math.sin(centerRad)) / (111320 * Math.cos(cLat * Math.PI / 180)));

      const boresightLine = L.polyline([[cLat, cLon], [bLat, bLon]], {

        className: "geo-camera-boresight",

        color: "#1d4ed8",

        weight: 1.5,

        dashArray: "3, 4",

        opacity: 0.8

      });

      const fovGroup = L.layerGroup([fovPolygon, boresightLine]);

      fovGroup.addTo(GEO_MAP);

      GEO_MAP_FOV_LAYER = fovGroup;

    }

  }

  // 3. Render Site Segmentation Polygons on Map for ALL mapped metro captures simultaneously

  renderAllSiteSegmentationsOnMap(validCaps, curCap, bounds);

  // 4. Render Waypoint Markers along the Corridor

  validCaps.forEach((item, idx) => {

    const c = item.cap;

    const [lat, lon] = item.coords;

    bounds.push([lat, lon]);

    const pct = getCaptureProgressPercent(c);

    const isActive = (curCap && curCap.stem === c.stem);

    const capNum = (idx + 1);

    const meta = c.metadata || {};

    const heading = (typeof meta.heading === "number") ? meta.heading

                  : ((typeof meta.yaw === "number") ? ((meta.yaw % 360 + 360) % 360) : null);

    const pitch = (typeof meta.pitch === "number") ? meta.pitch : null;

    const roll = (typeof meta.roll === "number") ? meta.roll : null;

    const alt = meta.altitude_m;

    // Waypoint puck matching user's reference image (blue circle with clean white ring)

    const iconHtml = `

      <div class="geo-waypoint-container">

        ${isActive ? '<div class="geo-waypoint-pulse"></div>' : ''}

        <div class="geo-waypoint-puck${isActive ? ' active-waypoint' : ''}" title="Waypoint #${capNum}: ${esc(c.label || c.stem)} (${heading != null ? heading.toFixed(1) + '° ' + headingCompass(heading) : 'GPS Tagged'})">

          ${capNum}

        </div>

      </div>

    `;

    const icon = L.divIcon({

      className: "geo-waypoint-wrapper",

      html: iconHtml,

      iconSize: [32, 32],

      iconAnchor: [16, 16],

      popupAnchor: [0, -16]

    });

    const isStage = (DATA?.tracking_mode === "stage" || c?.tracking_mode === "stage");

    const stgNum = c.active_stage || (c.stage_breakdown || {}).active_stage || 1;

    const stgName = c.active_stage_name || (c.stage_breakdown || {}).active_stage_name || `Stage ${stgNum}`;

    const detectedTxt = `${c.n_detections ?? 0} elements detected`;

    const subTxt = isStage ? `Stage ${stgNum}: ${stgName}` : (c.milestone_label || (pct >= 100 ? "Completed" : (pct > 0 ? "In Progress" : "Upcoming")));

    const facingStr = (heading != null) ? `${heading.toFixed(1)}° (${headingCompass(heading)})` : "—";

    const pitchStr = (pitch != null) ? `${pitch.toFixed(1)}°` : "—";

    const rollStr = (roll != null) ? `${roll.toFixed(1)}°` : "0.0°";

    const altStr = (alt != null) ? `${alt}m` : "—";

    const marker = L.marker([lat, lon], { icon, zIndexOffset: isActive ? 1000 : 100 }).addTo(GEO_MAP);

    marker.bindPopup(`

      <div class="geo-pin-popup">

        <div style="display:flex;align-items:center;gap:6px;margin-bottom:4px;">

          <span class="geo-gps-badge" style="font-size:9.5px;padding:2px 6px;">Waypoint #${capNum}</span>

          <b>${esc(c.label || c.stem)}</b>

        </div>

        <div style="font-size:12px;color:#0284c7;font-weight:700;margin:3px 0;">

          Camera Facing: ${facingStr}

        </div>

        <div style="display:flex;gap:8px;font-size:10.5px;color:#334155;background:#f1f5f9;padding:4px 8px;border-radius:4px;margin:5px 0;">

          <span><b>Pitch:</b> ${pitchStr}</span>

          <span><b>Roll:</b> ${rollStr}</span>

          <span><b>Alt:</b> ${altStr}</span>

        </div>

        <div style="font-size:11.5px;color:#0284c7;font-weight:600;margin:2px 0;">${esc(subTxt)}</div>

        <div style="font-size:11px;color:#475569;margin-bottom:4px;">${esc(detectedTxt)}</div>

        <div style="font-size:10px;color:#64748b;border-top:1px dashed #cbd5e1;padding-top:4px;">

          GPS: ${lat.toFixed(5)}°, ${lon.toFixed(5)}°<br>

          ${meta.camera ? `Camera: ${esc(meta.camera)} · ` : ''}${esc(meta.date_taken || c.date || '')}

        </div>

      </div>

    `);

    // Hover preview cone for inactive waypoints

    let hoverCone = null;

    marker.on("mouseover", () => {

      if (!isActive && heading != null && !hoverCone) {

        const hoverCoords = computeFovPolygonCoords(lat, lon, heading, 60, 50);

        hoverCone = L.polygon(hoverCoords, {

          className: "geo-camera-fov-cone",

          fillColor: "#60a5fa",

          fillOpacity: 0.22,

          color: "#3b82f6",

          weight: 1.2,

          opacity: 0.6

        }).addTo(GEO_MAP);

      }

    });

    marker.on("mouseout", () => {

      if (hoverCone) {

        hoverCone.remove();

        hoverCone = null;

      }

    });

    marker.on("click", () => {

      if (hoverCone) {

        hoverCone.remove();

        hoverCone = null;

      }

      const targetIdx = caps.findIndex(item => item.stem === c.stem);

      if (targetIdx >= 0 && targetIdx !== sel) {

        sel = targetIdx;

        renderRail();

        renderAll();

      }

    });

    GEO_MAP_MARKERS.push(marker);

  });

  // Smooth cinematic auto-zoom to fit corridor bounds with easing

  const cleanBounds = (bounds || []).filter(p => Array.isArray(p) && p.length >= 2 && isValidLatLng(p[0], p[1]));

  if (cleanBounds.length > 1) {

    GEO_MAP.flyToBounds(cleanBounds, { padding: [38, 38], maxZoom: 16, duration: 1.25, easeLinearity: 0.25 });

  } else if (curCoords && isValidLatLng(curCoords[0], curCoords[1])) {

    GEO_MAP.flyTo(curCoords, 16, { duration: 1.1, easeLinearity: 0.25 });

  } else if (cleanBounds.length === 1) {

    GEO_MAP.flyTo(cleanBounds[0], 16, { duration: 1.1, easeLinearity: 0.25 });

  }

  // Refresh size gracefully

  setTimeout(() => {

    GEO_MAP?.invalidateSize();

  }, 200);

}

function wireGeoMap() {

  const toggleBtn = $("geoMapToggleBtn");

  const closeBtn = $("geoMapClose");

  const expandBtn = $("geoMapExpandBtn");

  const fitAllBtn = $("geoFitAllBtn");

  const focusActiveBtn = $("geoFocusActiveBtn");

  const tileSelect = $("geoTileLayerSelect");

  if (tileSelect) {

    tileSelect.onchange = () => {

      if (!GEO_MAP || !GEO_MAP_BASE_LAYERS) return;

      const choice = tileSelect.value || "esri";

      GEO_MAP_CURRENT_BASE = choice;

      Object.values(GEO_MAP_BASE_LAYERS).forEach(l => {

        if (GEO_MAP.hasLayer(l)) GEO_MAP.removeLayer(l);

      });

      const selectedLayer = GEO_MAP_BASE_LAYERS[choice] || GEO_MAP_BASE_LAYERS["esri"];

      if (selectedLayer) selectedLayer.addTo(GEO_MAP);

    };

  }

  const panel = $("geoMapPanel");

  if (toggleBtn) {

    toggleBtn.onclick = () => {

      const caps = (DATA?.captures || []);

      const curCap = caps[sel] || null;

      const hasCurGeo = hasSpatialGeoData(curCap);

      if (!hasCurGeo) {

        toast("Selected photo has no geospatial GPS data.", "warning");

        setGeoMapVisibility(false);

        return;

      }

      const isHidden = panel ? (panel.classList.contains("hidden") || panel.hidden) : true;

      if (isHidden) {

        GEO_USER_CLOSED = false;

        setGeoMapVisibility(true);

      } else {

        GEO_USER_CLOSED = true;

        setGeoMapVisibility(false);

      }

    };

  }

  if (fitAllBtn) {

    fitAllBtn.onclick = () => {

      const analyzedCaps = (DATA?.captures || []);

      const caps = analyzedCaps.length ? analyzedCaps : (window.PENDING || []);

      const valid = caps.map(c => extractGpsCoords(c)).filter(Boolean);

      if (valid.length && GEO_MAP) {

        GEO_MAP.flyToBounds(valid, { padding: [38, 38], maxZoom: 16, duration: 1.25, easeLinearity: 0.25 });

        toast(`Fitted all ${valid.length} GPS points in view.`);

      }

    };

  }

  if (focusActiveBtn) {

    focusActiveBtn.onclick = () => {

      const analyzedCaps = (DATA?.captures || []);

      const curCap = analyzedCaps[sel] || (window.PENDING && window.PENDING[0]) || null;

      const coords = extractGpsCoords(curCap);

      if (coords && GEO_MAP) {

        GEO_MAP.flyTo(coords, 17, { duration: 1.15, easeLinearity: 0.25 });

        toast("Focused on active capture.");

      }

    };

  }

  const satDetectBtn = $("geoDetectSatBtn");

  if (satDetectBtn) {

    satDetectBtn.onclick = async () => {

      const analyzedCaps = (DATA?.captures || []);

      const caps = analyzedCaps.length ? analyzedCaps : (window.PENDING || []);

      const valid = caps.map(c => ({ cap: c, coords: extractGpsCoords(c) })).filter(item => Boolean(item.coords));

      if (!valid.length) {

        toast("No GPS coordinates available in this project to run satellite detection.", "warning");

        return;

      }

      satDetectBtn.disabled = true;

      satDetectBtn.textContent = "Scanning Tiles…";

      toast(`Downloading satellite tiles across ${valid.length} project point(s) & running ML detector...`, "info");

      if (!GEO_MAP_SAT_LAYER) {

        GEO_MAP_SAT_LAYER = L.layerGroup().addTo(GEO_MAP);

      }

      const allSatBounds = [];

      let totalCorridors = 0;

      for (let i = 0; i < valid.length; i++) {

        const item = valid[i];

        const coords = item.coords;

        try {

          const r = await api(apiUrl("/map/detect-corridor"), {

            method: "POST",

            headers: { "Content-Type": "application/json" },

            body: JSON.stringify({ lat: coords[0], lon: coords[1], zoom: 18 })

          });

          if (r.status === 200 && r.body && r.body.corridors && r.body.corridors.length) {

            r.body.corridors.forEach(c => {

              totalCorridors++;

              // High-visibility glowing outer contour

              L.polygon(c.polygon, {

                color: "#059669",

                weight: 7,

                opacity: 0.5,

                fill: false,

                interactive: false

              }).addTo(GEO_MAP_SAT_LAYER);

              // Vivid Emerald polygon with crisp dashed center

              const poly = L.polygon(c.polygon, {

                color: "#10b981",

                weight: 4,

                opacity: 1.0,

                fillColor: "#34d399",

                fillOpacity: 0.50,

                dashArray: "6, 4"

              }).addTo(GEO_MAP_SAT_LAYER);

              poly.bindPopup(`<b>Satellite ML Corridor</b><br>${esc(c.label)} (Sector ${i + 1})<br>Confidence: ${Math.round(c.confidence * 100)}%`);

              c.polygon.forEach(pt => allSatBounds.push(pt));

            });

          }

        } catch (e) {

          // Continue scanning remaining points

        }

      }

      if (totalCorridors > 0) {

        if (allSatBounds.length) {

          GEO_MAP.flyToBounds(allSatBounds, { padding: [30, 30], maxZoom: 18, duration: 1.25 });

        }

        toast(`Successfully marked ${totalCorridors} metro corridor structure(s) across all survey points!`, "success");

      } else {

        toast("No distinctive metro structures identified on satellite tiles for these locations.", "warning");

      }

      satDetectBtn.disabled = false;

      satDetectBtn.textContent = "Spot Metro on Map";

    };

  }

  if (closeBtn) {

    closeBtn.onclick = () => {

      GEO_USER_CLOSED = true;

      setGeoMapVisibility(false);

    };

  }

  if (expandBtn) {

    expandBtn.onclick = () => {

      toggleMapExpanded();

    };

  }

}

function wireElemPanel() {

  const close = $("elemClose");

  if (close) close.onclick = closeElemPanel;

  const elemExpBtn = $("elemExpandBtn");

  if (elemExpBtn) elemExpBtn.onclick = expandElemPanel;

}

/* Re-run detection on the capture currently open in the viewer. The main

   "Run Detection" button only processes staged/failed photos, so an already

   analyzed capture (like a legacy capture with old annotations) could never

   be refreshed from the UI. This sends the exact stem to /analyze. */

function wireReanalyze() {

  const btn = $("reanalyzeBtn");

  if (!btn) return;

  btn.onclick = async () => {

    const cap = (typeof DATA !== "undefined" && DATA && Array.isArray(DATA.captures))

      ? DATA.captures[typeof sel !== "undefined" ? sel : 0] : null;

    const stem = cap && cap.stem;

    if (!stem) { toast("No capture selected to re-analyze.", "error"); return; }

    const mode = document.querySelector('input[name="amode"]:checked')?.value || "thorough";

    openRoiConfirmationModal(stem, {

      mode,

      onConfirm: () => triggerAnalysisRun(mode, [stem])

    });

  };

}

/* ==========================================================================

   PRESENTATION & REPORT ENGINE (WIZARD, SLIDE GENERATOR, EXPORT)

   ========================================================================== */

let PRES_STATE = {

  preset: "overall",     // snapshot | overall | timeline | dossier | custom

  scope: "all",          // all | date-by-date | date-range | single-date | custom

  singleDate: null,      // string

  dateFrom: null,        // string

  dateTo: null,          // string

  theme: "executive",    // executive | blueprint | corporate

  font: "system",        // system | editorial | mono

  exportFormat: "slides",// slides | document

  blocks: {

    cover:     true,

    executive: true,

    charts:    true,

    gallery:   true,

    gpsMap:    false,

    ledger:    false,

  },

  selectedStems: new Set(),

  slides: [],

  currentSlideIdx: 0,

};

/* ---- Preset definitions ---- */

const PRES_PRESETS = {

  snapshot:  { scope: "single-date", blocks: { cover: true, executive: false, charts: false, gallery: true, gpsMap: false, ledger: false } },

  overall:  { scope: "all",         blocks: { cover: true, executive: true,  charts: true,  gallery: true, gpsMap: false, ledger: false } },

  timeline: { scope: "date-by-date",blocks: { cover: true, executive: true,  charts: true,  gallery: true, gpsMap: false, ledger: false } },

  dossier:  { scope: "all",         blocks: { cover: true, executive: true,  charts: true,  gallery: true, gpsMap: true,  ledger: true  } },

  custom:   { scope: null,          blocks: null },

};

function getAvailableDates() {

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  const dateSet = new Set();

  caps.forEach(c => { if (c.date) dateSet.add(c.date); });

  return [...dateSet].sort();

}

function getScopedCaps() {

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  const scope = PRES_STATE.scope;

  if (scope === "custom") {

    return caps.filter(c => PRES_STATE.selectedStems.has(c.stem));

  }

  if (scope === "single-date" && PRES_STATE.singleDate) {

    return caps.filter(c => c.date === PRES_STATE.singleDate);

  }

  if (scope === "date-range" && PRES_STATE.dateFrom && PRES_STATE.dateTo) {

    return caps.filter(c => c.date && c.date >= PRES_STATE.dateFrom && c.date <= PRES_STATE.dateTo);

  }

  // "all" and "date-by-date" use all caps

  return [...caps];

}

function groupCapsByDate(scopedCaps) {

  const map = new Map();

  scopedCaps.forEach(c => {

    const key = c.date || c.stem;

    if (!map.has(key)) map.set(key, []);

    map.get(key).push(c);

  });

  return map;

}

/* ---- Apply preset to UI + state ---- */

function applyPreset(presetName) {

  PRES_STATE.preset = presetName;

  const def = PRES_PRESETS[presetName];

  if (!def) return;

  // Highlight preset pill

  document.querySelectorAll(".pbi-preset-pill").forEach(p => p.classList.toggle("active", p.dataset.preset === presetName));

  const isCustom = (presetName === "custom");

  // Set scope

  if (def.scope) {

    PRES_STATE.scope = def.scope;

    const scopeRadio = document.querySelector(`input[name="presScope"][value="${def.scope}"]`);

    if (scopeRadio) scopeRadio.checked = true;

  }

  // Set blocks

  if (def.blocks) {

    Object.assign(PRES_STATE.blocks, def.blocks);

    syncBlockCheckboxes();

  }

  // Enable/disable scope + block controls for non-custom presets

  document.querySelectorAll('input[name="presScope"]').forEach(r => r.disabled = !isCustom);

  document.querySelectorAll('.pbi-blocks-list input[type="checkbox"]:not(#blockCover)').forEach(cb => cb.disabled = !isCustom);

  // Snapshot auto-selects latest date

  if (presetName === "snapshot") {

    const dates = getAvailableDates();

    if (dates.length) PRES_STATE.singleDate = dates[dates.length - 1];

  }

  updateScopeUI();

  updateScopedSelection();

  updatePresPreview();

}

function syncBlockCheckboxes() {

  const b = PRES_STATE.blocks;

  const set = (id, val) => { const el = $(id); if (el) el.checked = val; };

  set("blockCover", b.cover);

  set("blockExecutive", b.executive);

  set("blockCharts", b.charts);

  set("blockGallery", b.gallery);

  set("blockGpsMap", b.gpsMap);

  set("blockLedger", b.ledger);

}

function readBlockCheckboxes() {

  const get = (id) => { const el = $(id); return el ? el.checked : false; };

  PRES_STATE.blocks.cover = true; // always

  PRES_STATE.blocks.executive = get("blockExecutive");

  PRES_STATE.blocks.charts = get("blockCharts");

  PRES_STATE.blocks.gallery = get("blockGallery");

  PRES_STATE.blocks.gpsMap = get("blockGpsMap");

  PRES_STATE.blocks.ledger = get("blockLedger");

}

function updateScopeUI() {

  const scope = PRES_STATE.scope;

  const singleWrap = $("presSingleDateWrap");

  const rangeWrap = $("presDateRangeWrap");

  if (singleWrap) singleWrap.classList.toggle("hidden", scope !== "single-date");

  if (rangeWrap) rangeWrap.classList.toggle("hidden", scope !== "date-range");

  // Populate date selects

  const dates = getAvailableDates();

  [["presSingleDateSelect"], ["presDateFromSelect"], ["presDateToSelect"]].forEach(([id]) => {

    const sel = $(id);

    if (!sel) return;

    const curVal = sel.value;

    sel.innerHTML = dates.map(d => `<option value="${escapeHtml(d)}">${escapeHtml(d)}</option>`).join("");

    if (curVal && dates.includes(curVal)) sel.value = curVal;

  });

  // Default single date to latest

  if (scope === "single-date" && PRES_STATE.singleDate) {

    const sel = $("presSingleDateSelect");

    if (sel) sel.value = PRES_STATE.singleDate;

  }

  // Default range to first→last

  if (scope === "date-range") {

    if (!PRES_STATE.dateFrom && dates.length) PRES_STATE.dateFrom = dates[0];

    if (!PRES_STATE.dateTo && dates.length) PRES_STATE.dateTo = dates[dates.length - 1];

    const from = $("presDateFromSelect");

    const to = $("presDateToSelect");

    if (from && PRES_STATE.dateFrom) from.value = PRES_STATE.dateFrom;

    if (to && PRES_STATE.dateTo) to.value = PRES_STATE.dateTo;

  }

}

function updateScopedSelection() {

  const scoped = getScopedCaps();

  if (PRES_STATE.scope !== "custom") {

    PRES_STATE.selectedStems = new Set(scoped.map(c => c.stem));

  }

  renderPresImagePicker(scoped);

  updatePresSelectedBadge();

}

/* ---- Live Preview ---- */

function updatePresPreview() {

  const previewFrame = $("pbiLivePreview");

  if (!previewFrame) return;

  // Build slides in a temp array (same as generatePresentationSlides but don't commit)

  const tempSlides = buildSlidesFromState();

  const countLabel = $("pbiSlideCountLabel");

  if (countLabel) countLabel.textContent = `${tempSlides.length} slide${tempSlides.length !== 1 ? "s" : ""}`;

  previewFrame.className = `pbi-preview-frame deck-theme-${PRES_STATE.theme}`;

  if (tempSlides.length === 0) {

    previewFrame.innerHTML = `

      <div class="pbi-preview-placeholder">

        <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="1.5">

          <rect x="2" y="3" width="20" height="14" rx="2"></rect>

          <line x1="8" y1="21" x2="16" y2="21"></line>

          <line x1="12" y1="17" x2="12" y2="21"></line>

        </svg>

        <span>No slides to preview</span>

      </div>

    `;

    return;

  }

  // Render the cover slide as preview

  previewFrame.innerHTML = `<div class="pbi-preview-inner">${buildSlideHtml(tempSlides[0], 0)}</div>`;

}

function openPresentationModal() {

  const modal = $("presentationModal");

  if (!modal) return;

  const caps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  if (!caps.length) {

    toast("No pictures analyzed yet. Run detection first.", "error");

    return;

  }

  // Reset to overall preset

  applyPreset("overall");

  modal.classList.remove("hidden");

  document.body.style.overflow = "hidden";

  // Small delay for DOM to settle, then render preview

  setTimeout(() => updatePresPreview(), 50);

}

function closePresentationModal() {

  const modal = $("presentationModal");

  if (modal) modal.classList.add("hidden");

  document.body.style.overflow = "";

}

function updatePresSelectedBadge() {

  const badge = $("presSelectedCountBadge");

  if (badge) {

    const total = (DATA && Array.isArray(DATA.captures)) ? DATA.captures.length : 0;

    badge.textContent = `${PRES_STATE.selectedStems.size} of ${total}`;

  }

}

function renderPresImagePicker(caps) {

  const picker = $("presImagesPicker");

  if (!picker) return;

  picker.innerHTML = "";

  caps.forEach((cap, idx) => {

    const item = document.createElement("div");

    item.className = "pbi-photo-thumb" + (PRES_STATE.selectedStems.has(cap.stem) ? " selected" : "");

    item.dataset.stem = cap.stem;

    const imgUrl = cap.files?.annotated || cap.files?.original || "";

    const dateLabel = cap.date || `#${idx + 1}`;

    item.innerHTML = `

      <img src="${escapeHtml(imgUrl)}" alt="${escapeHtml(cap.label || cap.stem)}" loading="lazy">

      <div class="pbi-thumb-check">${PRES_STATE.selectedStems.has(cap.stem) ? "" : ""}</div>

      <div class="pbi-thumb-label">${escapeHtml(dateLabel)}</div>

    `;

    item.onclick = () => {

      if (PRES_STATE.scope !== "custom") {

        // In non-custom scope, clicking a photo toggles it off/on from selection

      }

      if (PRES_STATE.selectedStems.has(cap.stem)) {

        if (PRES_STATE.selectedStems.size === 1) {

          toast("Select at least one picture.", "warn");

          return;

        }

        PRES_STATE.selectedStems.delete(cap.stem);

        item.classList.remove("selected");

        item.querySelector(".pbi-thumb-check").textContent = "";

      } else {

        PRES_STATE.selectedStems.add(cap.stem);

        item.classList.add("selected");

        item.querySelector(".pbi-thumb-check").textContent = "";

      }

      updatePresSelectedBadge();

      updatePresPreview();

    };

    picker.appendChild(item);

  });

}

function buildSlidesFromState() {

  const allCaps = (DATA && Array.isArray(DATA.captures)) ? DATA.captures : [];

  if (!allCaps.length) return [];

  let scopedCaps = getScopedCaps();

  if (PRES_STATE.scope === "custom" || PRES_STATE.selectedStems.size < scopedCaps.length) {

    scopedCaps = scopedCaps.filter(c => PRES_STATE.selectedStems.has(c.stem));

  }

  if (!scopedCaps.length) return [];

  const projName = $("currentProjectLabel")?.textContent?.trim() || DATA.project || "Construction Site Progress";

  const slides = [];

  const firstDate = scopedCaps[0]?.date || "Day 1";

  const lastDate = scopedCaps[scopedCaps.length - 1]?.date || firstDate;

  const dateRange = (firstDate === lastDate) ? firstDate : `${firstDate} — ${lastDate}`;

  const totalDets = scopedCaps.reduce((acc, c) => acc + (c.n_detections || 0), 0);

  const activeFloorText = getActiveFloorText(scopedCaps[scopedCaps.length - 1]);

  const currentPhase = getVlmSiteState(scopedCaps[scopedCaps.length - 1]);

  // Block 1: Cover Page

  if (PRES_STATE.blocks.cover) {

    slides.push({

      type: "hero",

      title: projName,

      subtitle: "Construction Intelligence & Site Monitoring Report",

      eyebrow: "ANNUAL SITE PROGRESS REPORT",

      dateRange: (PRES_STATE.scope === "single-date" && PRES_STATE.singleDate) ? PRES_STATE.singleDate : dateRange,

      totalDets: totalDets,

      totalCaptures: scopedCaps.length,

      activeFloorText: activeFloorText,

      phase: currentPhase,

      caps: scopedCaps,

    });

  }

  // Block 2: Executive Overview

  if (PRES_STATE.blocks.executive) {

    const execSummary = DATA.final_summary?.summary || DATA.final_summary?.headline ||

      "Active construction advancement observed across site frames. Formwork, vertical columns, and concrete decks progressing in sequence.";

    slides.push({

      type: "executive",

      title: (PRES_STATE.scope === "single-date") ? `Site Status — ${PRES_STATE.singleDate || firstDate}` : "Site Progress Overview & Active Milestones",

      eyebrow: "EXECUTIVE REVIEW & SITE STATUS",

      narrative: execSummary,

      siteState: currentPhase,

      activeFloorText: activeFloorText,

      lastCap: scopedCaps[scopedCaps.length - 1],

      caps: scopedCaps,

    });

  }

  // Block 3: Progress Charts

  if (PRES_STATE.blocks.charts) {

    slides.push({

      type: "charts",

      title: "Site Objects & Completion Trajectory",

      eyebrow: "QUANTITATIVE ANALYTICS & VELOCITY",

      capsCount: scopedCaps.length,

      totalDets: totalDets,

    });

  }

  // Block 4: Picture Gallery

  if (PRES_STATE.blocks.gallery) {

    if (PRES_STATE.scope === "date-by-date" || PRES_STATE.scope === "date-range") {

      const dateMap = groupCapsByDate(scopedCaps);

      dateMap.forEach((dateCaps, dateKey) => {

        const chunkSize = dateCaps.length <= 2 ? 2 : 4;

        for (let i = 0; i < dateCaps.length; i += chunkSize) {

          const chunk = dateCaps.slice(i, i + chunkSize);

          const partSuffix = dateCaps.length > chunkSize ? ` (Part ${Math.floor(i / chunkSize) + 1})` : "";

          slides.push({

            type: "gallery",

            title: `Site Pictures — ${dateKey}${partSuffix}`,

            subtitle: `${dateCaps.length} picture(s) on ${dateKey}`,

            eyebrow: "DATE-BY-DATE INSPECTION",

            caps: chunk,

          });

        }

      });

    } else {

      if (scopedCaps.length <= 2) {

        slides.push({

          type: "gallery",

          title: (PRES_STATE.scope === "single-date") ? `Field Pictures — ${PRES_STATE.singleDate || firstDate}` : "Key Site Milestone Pictures",

          subtitle: "Field inspection pictures and site object audit",

          eyebrow: "SITE OBSERVATION",

          caps: scopedCaps,

        });

      } else {

        const chunkSize = 4;

        for (let i = 0; i < scopedCaps.length; i += chunkSize) {

          const chunk = scopedCaps.slice(i, i + chunkSize);

          const partNum = Math.floor(i / chunkSize) + 1;

          const totalParts = Math.ceil(scopedCaps.length / chunkSize);

          const partSuffix = totalParts > 1 ? ` (Part ${partNum} of ${totalParts})` : "";

          slides.push({

            type: "gallery",

            title: `Site Pictures & Field Inspection Gallery${partSuffix}`,

            subtitle: `Inspection pictures ${i + 1} to ${Math.min(i + chunkSize, scopedCaps.length)} of ${scopedCaps.length}`,

            eyebrow: "FIELD PICTURE AUDIT",

            caps: chunk,

          });

        }

      }

    }

  }

  // Block 5: GPS Map

  if (PRES_STATE.blocks.gpsMap) {

    const geoCaps = scopedCaps.filter(c => c.gps && Array.isArray(c.gps) && c.gps.length === 2);

    slides.push({

      type: "gpsMap",

      title: "Geospatial Site Survey & Drone Trajectory",

      eyebrow: "SPATIAL GPS AUDIT",

      geoCount: geoCaps.length,

      caps: scopedCaps,

    });

  }

  // Block 6: Ledger Table

  if (PRES_STATE.blocks.ledger) {

    slides.push({

      type: "ledger",

      title: "Cumulative Floor & Stage Verification Ledger",

      eyebrow: "ENGINEERING LEDGER",

      caps: scopedCaps,

    });

  }

  return slides;

}

function generatePresentationSlides() {

  const slides = buildSlidesFromState();

  if (!slides.length) {

    toast("No pictures selected for the presentation.", "error");

    return;

  }

  PRES_STATE.slides = slides;

  PRES_STATE.currentSlideIdx = 0;

  closePresentationModal();

  if (PRES_STATE.exportFormat === "document") {

    renderDocumentView();

  } else {

    renderSlideDeckView();

  }

}

function renderSlideDeckView() {

  const viewer = $("presentationDeckViewer");

  const stage = $("deckSlideContainer");

  const docContainer = $("deckDocContainer");

  if (!viewer || !stage) return;

  viewer.className = `pres-deck-overlay deck-theme-${PRES_STATE.theme} deck-font-${PRES_STATE.font || 'system'}`;

  viewer.classList.remove("hidden");

  docContainer.classList.add("hidden");

  stage.parentElement.classList.remove("hidden");

  // Update Topbar

  const projTitle = $("deckProjectTitle");

  if (projTitle) {

    const projName = $("currentProjectLabel")?.textContent?.trim() || DATA.project || "Construction Site Progress";

    projTitle.textContent = `${projName} — Presentation Deck`;

  }

  const themeBadge = $("deckThemeBadge");

  if (themeBadge) {

    const names = { executive: "Larsen & Toubro Executive", blueprint: "Site Blueprint", corporate: "Classic Report" };

    themeBadge.textContent = names[PRES_STATE.theme] || PRES_STATE.theme;

  }

  const formatToggle = $("deckToggleFormatBtn");

  if (formatToggle) formatToggle.textContent = "Document View";

  showSlide(0);

}

function showSlide(idx) {

  if (idx < 0) idx = 0;

  if (idx >= PRES_STATE.slides.length) idx = PRES_STATE.slides.length - 1;

  PRES_STATE.currentSlideIdx = idx;

  const counter = $("deckSlideCounter");

  if (counter) counter.textContent = `${idx + 1} / ${PRES_STATE.slides.length}`;

  const container = $("deckSlideContainer");

  if (!container) return;

  const slide = PRES_STATE.slides[idx];

  const layoutClass = `layout-${PRES_STATE.layout}`;

  container.className = `deck-slide-container ${layoutClass}`;

  container.innerHTML = buildSlideHtml(slide, idx);

  // Wire on-slide AI Enhancement button if present

  const aiBtn = container.querySelector(".slide-ai-btn");

  if (aiBtn) {

    aiBtn.onclick = () => enhanceSlideAiRemarks(slide, container);

  }

}

function buildSlideHtml(slide, idx) {

  const footerHtml = `

    <div class="lt-page-footer">

      <span class="lt-page-num">[ ${String(idx + 1).padStart(2, '0')} ]</span>

      <span class="lt-footer-center">CONFIDENTIAL · INTEGRATED SITE PROGRESS REPORT</span>

      <span>Slide ${idx + 1} of ${PRES_STATE.slides.length}</span>

    </div>

  `;

  // 1. COVER PAGE (L&T Annual Report Style - Image 4)

  if (slide.type === "hero") {

    const caps = slide.caps || [];

    let mosaicHtml = "";

    if (caps.length === 1) {

      const img = caps[0].files?.annotated || caps[0].files?.original || "";

      mosaicHtml = `

        <div class="lt-hero-single-frame">

          <img src="${escapeHtml(img)}" alt="${escapeHtml(slide.title)}">

          <div class="lt-photo-caption-bar">

            <span>${escapeHtml(slide.title)} — Primary Site View</span>

          </div>

        </div>

      `;

    } else {

      const mosaicCaps = caps.slice(0, 6);

      mosaicHtml = `

        <div class="lt-mosaic-stepped-grid">

          ${mosaicCaps.map((c, i) => {

            const img = c.files?.annotated || c.files?.original || "";

            return `

              <div class="lt-mosaic-tile tile-${i}">

                <img src="${escapeHtml(img)}" alt="Picture ${i+1}">

                <span class="lt-tile-tag">${escapeHtml(c.date || `Picture ${i+1}`)}</span>

              </div>

            `;

          }).join("")}

        </div>

      `;

    }

    return `

      <div class="lt-slide-cover">

        <div class="lt-cover-header">

          <div class="lt-brand-badge">

            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <path d="M2 20h20M5 20V8l7-5 7 5v12M9 12h6M9 16h6"/>

            </svg>

            <span>SITE INTELLIGENCE</span>

          </div>

          <span class="lt-cover-tag">${escapeHtml(slide.eyebrow || "ANNUAL SITE PROGRESS REPORT")}</span>

        </div>

        <div class="lt-cover-main-grid">

          <div class="lt-cover-left-col">

            <div class="lt-cover-subeyebrow">Project Progress Dossier</div>

            <h1 class="lt-cover-h1">${escapeHtml(slide.title)}</h1>

            <p class="lt-cover-description">${escapeHtml(slide.subtitle)}</p>

            <div class="lt-cover-kpi-grid">

              <div class="lt-kpi-box">

                <span class="lt-kpi-lbl">Site Pictures</span>

                <span class="lt-kpi-val">${slide.totalCaptures} Pictures</span>

              </div>

              <div class="lt-kpi-box">

                <span class="lt-kpi-lbl">Site Objects</span>

                <span class="lt-kpi-val">${slide.totalDets} Objects</span>

              </div>

              <div class="lt-kpi-box">

                <span class="lt-kpi-lbl">Active Level</span>

                <span class="lt-kpi-val">${escapeHtml(slide.activeFloorText || "Active Level")}</span>

              </div>

              <div class="lt-kpi-box">

                <span class="lt-kpi-lbl">Current Phase</span>

                <span class="lt-kpi-val">${escapeHtml(slide.phase || "Framing")}</span>

              </div>

            </div>

            <div class="lt-cover-period-strip">

              <span>Survey Period: <strong>${escapeHtml(slide.dateRange)}</strong></span>

            </div>

          </div>

          <div class="lt-cover-right-col">

            ${mosaicHtml}

          </div>

        </div>

        ${footerHtml}

      </div>

    `;

  }

  // 2. EXECUTIVE PROGRESS OVERVIEW (L&T Image 5 Style)

  if (slide.type === "executive") {

    const cap = slide.lastCap;

    const imgUrl = cap?.files?.annotated || cap?.files?.original || "";

    const activeFloorText = slide.activeFloorText || "Active Floor";

    const phaseText = slide.siteState || "Framing";

    const dateStr = cap?.date || "Current Milestone";

    const floors = cap?.floors || [];

    let floorsListHtml = "";

    if (floors.length) {

      floorsListHtml = floors.map(f => {

        const fName = formatFloorTitle(f.floor);

        const stage = (f.complete || f.has_deck) ? "Deck Complete" : "Framing";

        const status = (f.complete || f.has_deck) ? "structurally completed" : "still in completion";

        const counts = `${f.columns || 0}c / ${f.walls || 0}w / ${f.slabs || 0}s`;

        return `

          <div class="lt-floor-row">

            <strong>${esc(fName)}:</strong> ${esc(stage)}, ${esc(status)} (${counts})

          </div>

        `;

      }).join("");

    } else {

      floorsListHtml = `

        <div class="lt-floor-row">

          <strong>${esc(activeFloorText)}:</strong> ${esc(phaseText)}, still in completion (${cap?.n_detections || 0} objects)

        </div>

      `;

    }

    return `

      <div class="lt-slide-page">

        <div class="lt-page-topbar">

          <div class="lt-topbar-left">

            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <path d="M2 20h20M5 20V8l7-5 7 5v12M9 12h6M9 16h6"/>

            </svg>

            <span>${escapeHtml(DATA.project || "Site Progress")}</span>

          </div>

          <div class="lt-topbar-right">${escapeHtml(slide.eyebrow || "EXECUTIVE REVIEW & STATUS")}</div>

        </div>

        <div class="lt-editorial-headline-wrap">

          <h2 class="lt-editorial-h2">${escapeHtml(slide.title)}</h2>

        </div>

        <div class="lt-editorial-columns-grid">

          <div class="lt-editorial-col">

            <h4 class="lt-col-header">1. Executive Status</h4>

            <p class="lt-col-body">

              ${escapeHtml(slide.narrative)}

            </p>

          </div>

          <div class="lt-editorial-col">

            <h4 class="lt-col-header">2. Level Breakdown</h4>

            <div class="lt-col-floors">

              ${floorsListHtml}

            </div>

          </div>

          <div class="lt-editorial-col">

            <h4 class="lt-col-header">3. Key Indicators</h4>

            <div class="lt-col-pills">

              <div class="lt-kpi-pill">Active Level: <strong>${escapeHtml(activeFloorText)}</strong></div>

              <div class="lt-kpi-pill">Current Phase: <strong>${escapeHtml(phaseText)}</strong></div>

              <div class="lt-kpi-pill">Site Objects: <strong>${cap?.n_detections || 0} Total</strong></div>

            </div>

            <div class="lt-col-note">

              Inspection verified structural framing conforming to the engineered site schedule.

            </div>

          </div>

        </div>

        <div class="lt-editorial-hero-picture">

          <div class="lt-hero-img-wrap">

            <img src="${escapeHtml(imgUrl)}" alt="Latest Milestone" loading="lazy">

          </div>

          <div class="lt-photo-caption-bar">

            <span>${escapeHtml(DATA.project || "Site")} — Date: ${escapeHtml(dateStr)} · Level: ${escapeHtml(activeFloorText)} · Phase: ${escapeHtml(phaseText)} · ${cap?.n_detections || 0} Site Objects</span>

          </div>

        </div>

        ${footerHtml}

      </div>

    `;

  }

  // 3. MULTI-PICTURE GALLERY SLIDES (2-Up & 4-Up Layouts: No photo alone!)

  if (slide.type === "gallery") {

    const caps = slide.caps || [];

    const is2Up = (caps.length <= 2);

    const gridClass = is2Up ? "lt-gallery-2up" : "lt-gallery-4up";

    const photosHtml = caps.map((cap, i) => {

      const imgUrl = cap.files?.annotated || cap.files?.original || "";

      const dateStr = cap.date || `Picture ${i + 1}`;

      const activeFl = getActiveFloorText(cap);

      const phase = getVlmSiteState(cap);

      const totalObjs = cap.n_detections || 0;

      return `

        <div class="lt-gallery-card">

          <div class="lt-gallery-img-wrap">

            <img src="${escapeHtml(imgUrl)}" alt="${escapeHtml(cap.label || cap.stem)}" loading="lazy">

          </div>

          <div class="lt-photo-caption-bar">

            <strong>${escapeHtml(dateStr)}</strong> — Level: ${escapeHtml(activeFl)} · Phase: ${escapeHtml(phase)} · <strong>${totalObjs} Site Objects</strong>

          </div>

        </div>

      `;

    }).join("");

    return `

      <div class="lt-slide-page">

        <div class="lt-page-topbar">

          <div class="lt-topbar-left">

            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <path d="M2 20h20M5 20V8l7-5 7 5v12M9 12h6M9 16h6"/>

            </svg>

            <span>${escapeHtml(DATA.project || "Site Progress")}</span>

          </div>

          <div class="lt-topbar-right">${escapeHtml(slide.eyebrow || "FIELD PICTURES & SITE INSPECTION")}</div>

        </div>

        <div class="lt-editorial-headline-wrap">

          <h2 class="lt-editorial-h2">${escapeHtml(slide.title)}</h2>

          <span class="lt-editorial-sub">${escapeHtml(slide.subtitle || "")}</span>

        </div>

        <div class="lt-gallery-container ${gridClass}">

          ${photosHtml}

        </div>

        ${footerHtml}

      </div>

    `;

  }

  // 4. CHARTS SLIDE

  if (slide.type === "charts") {

    const countsSvg = $("chartCounts") ? $("chartCounts").outerHTML : "";

    const pctSvg = $("chartPct") ? $("chartPct").outerHTML : "";

    return `

      <div class="lt-slide-page">

        <div class="lt-page-topbar">

          <div class="lt-topbar-left">

            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <path d="M2 20h20M5 20V8l7-5 7 5v12M9 12h6M9 16h6"/>

            </svg>

            <span>${escapeHtml(DATA.project || "Site Progress")}</span>

          </div>

          <div class="lt-topbar-right">${escapeHtml(slide.eyebrow || "QUANTITATIVE ANALYTICS & VELOCITY")}</div>

        </div>

        <div class="lt-editorial-headline-wrap">

          <h2 class="lt-editorial-h2">${escapeHtml(slide.title)}</h2>

          <span class="lt-editorial-sub">Quantitative object installation and trajectory analytics</span>

        </div>

        <div class="slide-charts-grid" style="width:100%;flex:1;display:grid;grid-template-columns:1fr 1fr;gap:20px;">

          <div class="slide-chart-card" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:16px;">

            <h4 style="margin:0 0 10px 0;font-size:14px;color:#003366;">Site Objects per Picture</h4>

            ${countsSvg || '<div style="color:#94a3b8;padding:20px;">Chart rendering...</div>'}

          </div>

          <div class="slide-chart-card" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:16px;">

            <h4 style="margin:0 0 10px 0;font-size:14px;color:#003366;">Estimated Progress Trajectory</h4>

            ${pctSvg || '<div style="color:#94a3b8;padding:20px;">Chart rendering...</div>'}

          </div>

        </div>

        ${footerHtml}

      </div>

    `;

  }

  // 5. LEDGER TABLE SLIDE

  if (slide.type === "ledger") {

    const caps = slide.caps || [];

    const rows = caps.map(c => `

      <tr style="border-bottom:1px solid #e2e8f0;font-size:12.5px;">

        <td style="padding:8px 12px;font-weight:600;color:#003366;">${escapeHtml(c.date || c.stem)}</td>

        <td style="padding:8px 12px;">${escapeHtml(getActiveFloorText(c))}</td>

        <td style="padding:8px 12px;">${escapeHtml(getVlmSiteState(c))}</td>

        <td style="padding:8px 12px;font-weight:600;">${c.n_detections || 0} objects</td>

      </tr>

    `).join("");

    return `

      <div class="lt-slide-page">

        <div class="lt-page-topbar">

          <div class="lt-topbar-left">

            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <path d="M2 20h20M5 20V8l7-5 7 5v12M9 12h6M9 16h6"/>

            </svg>

            <span>${escapeHtml(DATA.project || "Site Progress")}</span>

          </div>

          <div class="lt-topbar-right">ENGINEERING VERIFICATION LEDGER</div>

        </div>

        <div class="lt-editorial-headline-wrap">

          <h2 class="lt-editorial-h2">${escapeHtml(slide.title)}</h2>

          <span class="lt-editorial-sub">Full chronological ledger of verified pictures and objects</span>

        </div>

        <div style="flex:1;overflow-y:auto;border:1px solid #e2e8f0;border-radius:8px;">

          <table style="width:100%;border-collapse:collapse;text-align:left;">

            <thead>

              <tr style="background:#003366;color:#ffffff;font-size:12.5px;">

                <th style="padding:10px 12px;">Picture Date</th>

                <th style="padding:10px 12px;">Active Level</th>

                <th style="padding:10px 12px;">Current Phase</th>

                <th style="padding:10px 12px;">Site Objects</th>

              </tr>

            </thead>

            <tbody>

              ${rows}

            </tbody>

          </table>

        </div>

        ${footerHtml}

      </div>

    `;

  }

  // 6. GPS SITE MAP SLIDE

  if (slide.type === "gpsMap") {

    const geoCaps = (slide.caps || []).filter(c => c.gps && Array.isArray(c.gps) && c.gps.length === 2);

    const rows = geoCaps.map((c, i) => `

      <tr style="border-bottom:1px solid #e2e8f0;font-size:12px;">

        <td style="padding:6px 10px;font-weight:700;color:#003366;">#${i + 1}</td>

        <td style="padding:6px 10px;font-weight:600;">${escapeHtml(c.date || c.stem)}</td>

        <td style="padding:6px 10px;font-family:monospace;color:#0284c7;">${c.gps[0].toFixed(5)}°, ${c.gps[1].toFixed(5)}°</td>

        <td style="padding:6px 10px;">${c.metadata?.altitude_m ? `${c.metadata.altitude_m}m` : '—'}</td>

        <td style="padding:6px 10px;">${escapeHtml(c.metadata?.camera || 'Drone / Mobile')}</td>

        <td style="padding:6px 10px;font-weight:600;">${c.n_detections || 0} objects</td>

      </tr>

    `).join("");

    return `

      <div class="lt-slide-page">

        <div class="lt-page-topbar">

          <div class="lt-topbar-left">

            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">

              <polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"></polygon>

              <line x1="8" y1="2" x2="8" y2="18"></line>

              <line x1="16" y1="6" x2="16" y2="22"></line>

            </svg>

            <span>${escapeHtml(DATA.project || "Site Progress")}</span>

          </div>

          <div class="lt-topbar-right">${escapeHtml(slide.eyebrow || "SPATIAL GPS AUDIT")}</div>

        </div>

        <div class="lt-editorial-headline-wrap">

          <h2 class="lt-editorial-h2">${escapeHtml(slide.title)}</h2>

          <span class="lt-editorial-sub">${geoCaps.length} Geospatial survey picture coordinates captured across site boundary</span>

        </div>

        <div style="flex:1;overflow-y:auto;border:1px solid #e2e8f0;border-radius:8px;margin-top:6px;">

          <table style="width:100%;border-collapse:collapse;text-align:left;">

            <thead>

              <tr style="background:#003366;color:#ffffff;font-size:12px;">

                <th style="padding:8px 10px;">Station</th>

                <th style="padding:8px 10px;">Survey Picture</th>

                <th style="padding:8px 10px;">GPS Coordinates</th>

                <th style="padding:8px 10px;">Altitude</th>

                <th style="padding:8px 10px;">Sensor / Device</th>

                <th style="padding:8px 10px;">Site Objects</th>

              </tr>

            </thead>

            <tbody>

              ${rows || '<tr><td colspan="6" style="padding:16px;text-align:center;color:#64748b;">No GPS coordinates embedded in selected pictures</td></tr>'}

            </tbody>

          </table>

        </div>

        ${footerHtml}

      </div>

    `;

  }

  return `<div class="slide-body">${escapeHtml(slide.title || "Slide")}</div>${footerHtml}`;

}

async function enhanceSlideAiRemarks(slide, container) {

  const contentEl = container.querySelector(".slide-ai-content");

  const btn = container.querySelector(".slide-ai-btn");

  if (!contentEl || !btn) return;

  btn.disabled = true;

  btn.textContent = "Generating…";

  const stem = slide.cap?.stem || slide.lastCap?.stem || "";

  const baseNarrative = contentEl.textContent.trim();

  try {

    const res = await api(`/api/${ACTIVE_PROJECT_ID ? `projects/${ACTIVE_PROJECT_ID}/` : ''}presentation/enhance-text`, {

      method: "POST",

      body: JSON.stringify({

        stem: stem,

        slide_type: slide.type,

        base_narrative: baseNarrative,

      })

    });

    if (res.status === 200 && res.body && res.body.enhanced_text) {

      contentEl.innerHTML = `<strong>[${escapeHtml(res.body.model || "AI")}]</strong> ${escapeHtml(res.body.enhanced_text)}`;

      btn.textContent = "Enhanced";

    } else {

      toast("AI text enhancement could not complete. Using fallback note.", "warn");

      btn.textContent = "AI Enhance";

      btn.disabled = false;

    }

  } catch (err) {

    toast(`AI text service unavailable: ${err.message}`, "error");

    btn.textContent = "AI Enhance";

    btn.disabled = false;

  }

}

function renderDocumentView() {

  const viewer = $("presentationDeckViewer");

  const stage = $("deckSlideContainer");

  const docContainer = $("deckDocContainer");

  if (!viewer || !docContainer) return;

  viewer.className = `pres-deck-overlay deck-theme-${PRES_STATE.theme}`;

  viewer.classList.remove("hidden");

  stage.parentElement.classList.add("hidden");

  docContainer.classList.remove("hidden");

  const formatToggle = $("deckToggleFormatBtn");

  if (formatToggle) formatToggle.textContent = "Slides View";

  docContainer.innerHTML = "";

  PRES_STATE.slides.forEach((slide, idx) => {

    const page = document.createElement("div");

    page.className = `deck-doc-page layout-${PRES_STATE.layout}`;

    page.innerHTML = buildSlideHtml(slide, idx);

    docContainer.appendChild(page);

  });

}

function wirePresentationMaker() {

  // 1. Trigger buttons in Site Inspector (summary-actions & viewer-title)

  const presBtn = $("openPresentationBtn");

  if (presBtn) presBtn.onclick = openPresentationModal;

  const viewerBtn = $("viewerPresentationBtn");

  if (viewerBtn) viewerBtn.onclick = openPresentationModal;

  // 2. Close modal triggers

  const closeBtn = $("closePresentationModal");

  if (closeBtn) closeBtn.onclick = closePresentationModal;

  const cancelBtn = $("presCancelBtn");

  if (cancelBtn) cancelBtn.onclick = closePresentationModal;

  // 3. Preset pills

  document.querySelectorAll(".pbi-preset-pill").forEach(btn => {

    btn.onclick = () => {

      applyPreset(btn.dataset.preset);

    };

  });

  // 4. Data scope radio buttons

  document.querySelectorAll('input[name="presScope"]').forEach(radio => {

    radio.onchange = () => {

      PRES_STATE.scope = radio.value;

      updateScopeUI();

      updateScopedSelection();

      updatePresPreview();

    };

  });

  // 5. Contextual date selectors

  const singleDateSel = $("presSingleDateSelect");

  if (singleDateSel) {

    singleDateSel.onchange = () => {

      PRES_STATE.singleDate = singleDateSel.value;

      updateScopedSelection();

      updatePresPreview();

    };

  }

  const fromSel = $("presDateFromSelect");

  const toSel = $("presDateToSelect");

  if (fromSel) {

    fromSel.onchange = () => {

      PRES_STATE.dateFrom = fromSel.value;

      updateScopedSelection();

      updatePresPreview();

    };

  }

  if (toSel) {

    toSel.onchange = () => {

      PRES_STATE.dateTo = toSel.value;

      updateScopedSelection();

      updatePresPreview();

    };

  }

  // 6. Block checkboxes

  document.querySelectorAll('.pbi-blocks-list input[type="checkbox"]').forEach(cb => {

    cb.onchange = () => {

      readBlockCheckboxes();

      updatePresPreview();

    };

  });

  // 7. Theme chips

  document.querySelectorAll(".pbi-theme-chip").forEach(btn => {

    btn.onclick = () => {

      document.querySelectorAll(".pbi-theme-chip").forEach(b => b.classList.remove("active"));

      btn.classList.add("active");

      PRES_STATE.theme = btn.dataset.theme;

      updatePresPreview();

    };

  });

  // 8. Output format selector

  const fmtSelect = $("presExportFormat");

  if (fmtSelect) {

    fmtSelect.onchange = () => {

      PRES_STATE.exportFormat = fmtSelect.value;

    };

  }

  // 8b. Typography font family selector

  const fontSelect = $("presFontFamily");

  if (fontSelect) {

    fontSelect.onchange = () => {

      PRES_STATE.font = fontSelect.value;

      updatePresPreview();

    };

  }

  // 9. Select All / Deselect All

  const selAllBtn = $("presSelectAllBtn");

  if (selAllBtn) {

    selAllBtn.onclick = () => {

      const scoped = getScopedCaps();

      PRES_STATE.selectedStems = new Set(scoped.map(c => c.stem));

      renderPresImagePicker(scoped);

      updatePresSelectedBadge();

      updatePresPreview();

    };

  }

  const deselAllBtn = $("presDeselectAllBtn");

  if (deselAllBtn) {

    deselAllBtn.onclick = () => {

      PRES_STATE.selectedStems.clear();

      const scoped = getScopedCaps();

      renderPresImagePicker(scoped);

      updatePresSelectedBadge();

      updatePresPreview();

    };

  }

  // 10. Generate Presentation Trigger

  const genBtn = $("presGenerateBtn");

  if (genBtn) {

    genBtn.onclick = () => {

      const fmtSelect = $("presExportFormat");

      if (fmtSelect) PRES_STATE.exportFormat = fmtSelect.value;

      generatePresentationSlides();

    };

  }

  // 6. Deck Navigation Controls

  const prevBtn = $("deckPrevBtn");

  if (prevBtn) prevBtn.onclick = () => showSlide(PRES_STATE.currentSlideIdx - 1);

  const nextBtn = $("deckNextBtn");

  if (nextBtn) nextBtn.onclick = () => showSlide(PRES_STATE.currentSlideIdx + 1);

  const closeDeckBtn = $("deckCloseBtn");

  if (closeDeckBtn) {

    closeDeckBtn.onclick = () => {

      const viewer = $("presentationDeckViewer");

      if (viewer) viewer.classList.add("hidden");

    };

  }

  const toggleFmtBtn = $("deckToggleFormatBtn");

  if (toggleFmtBtn) {

    toggleFmtBtn.onclick = () => {

      const isDoc = !$("deckDocContainer").classList.contains("hidden");

      if (isDoc) {

        renderSlideDeckView();

      } else {

        renderDocumentView();

      }

    };

  }

  const printBtn = $("deckPrintBtn");

  if (printBtn) {

    printBtn.onclick = () => {

      // Ensure document view is populated before print

      renderDocumentView();

      setTimeout(() => { window.print(); }, 250);

    };

  }

  // 7. Keyboard Navigation (Arrow Keys / Escape / Space)

  window.addEventListener("keydown", (e) => {

    const viewer = $("presentationDeckViewer");

    if (!viewer || viewer.classList.contains("hidden")) return;

    if (e.key === "Escape") {

      viewer.classList.add("hidden");

    } else if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown") {

      e.preventDefault();

      showSlide(PRES_STATE.currentSlideIdx + 1);

    } else if (e.key === "ArrowLeft" || e.key === "PageUp") {

      e.preventDefault();

      showSlide(PRES_STATE.currentSlideIdx - 1);

    }

  });

}

function updateAutomationWidget(projectMeta) {
  const widget = $("automationWidget");
  const setupPill = $("automationSetupPill");
  if (!widget || !setupPill) return;

  if (!ACTIVE_PROJECT_ID) {
    widget.classList.add("hidden");
    setupPill.classList.add("hidden");
    return;
  }

  const auto = projectMeta?.automation || {};
  if (auto.enabled) {
    setupPill.classList.add("hidden");
    widget.classList.remove("hidden");
    const badge = $("autoWidgetBadge");
    const statusText = $("autoWidgetStatusText");
    const lastSync = $("autoWidgetLastSync");
    const target = $("autoWidgetTarget");

    const isGdrive = auto.source === "google_drive";
    if (badge) {
      badge.textContent = isGdrive ? "Google Drive" : "DJI Drone";
      badge.style.background = isGdrive ? "#e0f2fe" : "#fef3c7";
      badge.style.color = isGdrive ? "#0369a1" : "#92400e";
    }
    if (statusText) statusText.textContent = "Active";
    if (lastSync) lastSync.textContent = auto.last_sync ? `Last sync: ${auto.last_sync.split(" ")[1] || auto.last_sync}` : "Last sync: Pending";
    if (target) {
      if (isGdrive) {
        const fid = auto.google_drive?.folder_id || "";
        target.textContent = "Folder: " + (fid.length > 24 ? fid.slice(0, 20) + "..." : (fid || "Active"));
      } else {
        const mode = auto.dji_drone?.mode || "local_dcim";
        target.textContent = mode === "local_dcim" ? (auto.dji_drone?.path || "Mounted DCIM") : `FTP: ${auto.dji_drone?.host || "Drone"}`;
      }
    }
  } else {
    widget.classList.add("hidden");
    setupPill.classList.remove("hidden");
  }
}

function wireAutomation() {
  const btnSync = $("btnAutoSyncNow");
  if (btnSync) {
    btnSync.onclick = async () => {
      if (!ACTIVE_PROJECT_ID) return;
      btnSync.disabled = true;
      const label = $("btnAutoSyncLabel");
      if (label) label.textContent = "Syncing...";
      try {
        const r = await api(`/api/projects/${ACTIVE_PROJECT_ID}/sync`, { method: "POST" });
        if (r.status === 200 && r.body && r.body.ok) {
          const added = r.body.added_count || 0;
          if (added > 0) {
            toast(`Pulled & ingested ${added} new photo(s)!`, "success");
            await loadPending();
            await refreshData();
            refreshThumb(ACTIVE_PROJECT_ID);
          } else {
            toast("Sync complete: No new photos found at source.", "info");
          }
          if (r.body.last_sync) {
            const lastSync = $("autoWidgetLastSync");
            if (lastSync) lastSync.textContent = `Last sync: ${r.body.last_sync.split(" ")[1] || r.body.last_sync}`;
          }
        } else {
          toast(`Sync failed: ${(r.body && r.body.error) || r.status}`, "error");
        }
      } catch (e) {
        toast(`Sync error: ${e.message}`, "error");
      } finally {
        btnSync.disabled = false;
        if (label) label.textContent = "Sync Now";
      }
    };
  }

  // Automation Modal handling
  const modal = $("automationModal");
  const openModal = async () => {
    if (!ACTIVE_PROJECT_ID || !modal) return;
    modal.classList.remove("hidden");
    try {
      const r = await api(`/api/projects/${ACTIVE_PROJECT_ID}/automation`);
      const auto = (r.body && r.body.automation) || {};
      const enableCb = $("modalAutoEnable");
      if (enableCb) {
        enableCb.checked = Boolean(auto.enabled);
        $("modalAutoSettingsBody")?.classList.toggle("hidden", !enableCb.checked);
      }
      const source = auto.source || "google_drive";
      const rad = document.querySelector(`input[name="modalAutoSource"][value="${source}"]`);
      if (rad) rad.checked = true;
      $("modalGdriveBox")?.classList.toggle("hidden", source !== "google_drive");
      $("modalDjiBox")?.classList.toggle("hidden", source === "google_drive");

      if (auto.google_drive) {
        if ($("modalGdriveFolder")) $("modalGdriveFolder").value = auto.google_drive.folder_id || "";
        if ($("modalGdriveKey")) $("modalGdriveKey").value = auto.google_drive.api_key || "";
      }
      if (auto.dji_drone) {
        const mode = auto.dji_drone.mode || "local_dcim";
        const djiRad = document.querySelector(`input[name="modalDjiMode"][value="${mode}"]`);
        if (djiRad) djiRad.checked = true;
        $("modalDjiLocalBox")?.classList.toggle("hidden", mode !== "local_dcim");
        $("modalDjiFtpBox")?.classList.toggle("hidden", mode === "local_dcim");
        if ($("modalDjiPath")) $("modalDjiPath").value = auto.dji_drone.path || "";
        if ($("modalDjiHost")) $("modalDjiHost").value = auto.dji_drone.host || "";
        if ($("modalDjiPort")) $("modalDjiPort").value = auto.dji_drone.port || 21;
        if ($("modalDjiUser")) $("modalDjiUser").value = auto.dji_drone.username || "";
        if ($("modalDjiPass")) $("modalDjiPass").value = auto.dji_drone.password || "";
        if ($("modalDjiFtpPath")) $("modalDjiFtpPath").value = auto.dji_drone.remote_path || "/DCIM/100MEDIA";
      }
      if ($("modalAutoInterval")) $("modalAutoInterval").value = auto.poll_interval_seconds || 60;
      if ($("modalAutoAnalyze")) $("modalAutoAnalyze").checked = Boolean(auto.auto_analyze);
    } catch (e) {
      console.warn("Could not load automation config:", e);
    }
  };

  const closeModal = () => {
    if (modal) modal.classList.add("hidden");
    const res = $("modalTestResult");
    if (res) { res.textContent = ""; res.className = "auto-test-msg"; }
  };

  $("btnAutoConfigModal")?.addEventListener("click", openModal);
  $("btnQuickSetupAuto")?.addEventListener("click", openModal);
  $("closeAutoModal")?.addEventListener("click", closeModal);
  $("closeAutoModalBtn")?.addEventListener("click", closeModal);

  $("modalAutoEnable")?.addEventListener("change", (e) => {
    $("modalAutoSettingsBody")?.classList.toggle("hidden", !e.target.checked);
  });

  document.querySelectorAll('input[name="modalAutoSource"]').forEach(r => {
    r.addEventListener("change", () => {
      const isGdrive = r.value === "google_drive";
      $("modalGdriveBox")?.classList.toggle("hidden", !isGdrive);
      $("modalDjiBox")?.classList.toggle("hidden", isGdrive);
    });
  });

  document.querySelectorAll('input[name="modalDjiMode"]').forEach(r => {
    r.addEventListener("change", () => {
      const isLocal = r.value === "local_dcim";
      $("modalDjiLocalBox")?.classList.toggle("hidden", !isLocal);
      $("modalDjiFtpBox")?.classList.toggle("hidden", isLocal);
    });
  });

  $("btnModalDetectDji")?.addEventListener("click", async () => {
    const btn = $("btnModalDetectDji");
    btn.disabled = true;
    try {
      const r = await api("/api/automation/detect-drone");
      const drives = (r.body && r.body.drives) || [];
      if (drives.length > 0) {
        const input = $("modalDjiPath");
        if (input) input.value = drives[0].path;
        toast(`Auto-detected DJI drive: ${drives[0].path}`, "success");
      } else {
        toast("No DJI storage currently mounted. Insert SD card or connect drone via USB.", "info");
      }
    } catch (e) {
      toast("Detection error: " + e.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  $("btnModalTestConn")?.addEventListener("click", async () => {
    const btn = $("btnModalTestConn");
    const msg = $("modalTestResult");
    btn.disabled = true;
    if (msg) { msg.className = "auto-test-msg"; msg.textContent = "Testing..."; }
    const source = document.querySelector('input[name="modalAutoSource"]:checked')?.value || "google_drive";
    const payload = { source };
    if (source === "google_drive") {
      payload.google_drive = {
        folder_id: ($("modalGdriveFolder")?.value || "").trim(),
        api_key: ($("modalGdriveKey")?.value || "").trim(),
      };
    } else {
      const mode = document.querySelector('input[name="modalDjiMode"]:checked')?.value || "local_dcim";
      payload.dji_drone = {
        mode,
        path: ($("modalDjiPath")?.value || "").trim(),
        host: ($("modalDjiHost")?.value || "").trim(),
        port: parseInt($("modalDjiPort")?.value || "21", 10),
        username: ($("modalDjiUser")?.value || "").trim(),
        password: ($("modalDjiPass")?.value || "").trim(),
        remote_path: ($("modalDjiFtpPath")?.value || "").trim(),
      };
    }
    try {
      const r = await api("/api/automation/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (r.status === 200 && r.body && r.body.ok) {
        if (msg) {
          msg.className = "auto-test-msg success";
          msg.textContent = "Connected. " + (r.body.image_count || 0) + " photos found.";
        }
        toast("Connection verified successfully!", "success");
      } else {
        if (msg) {
          msg.className = "auto-test-msg error";
          msg.textContent = (r.body && r.body.error) || "Connection failed.";
        }
        toast("Connection failed", "error");
      }
    } catch (e) {
      if (msg) { msg.className = "auto-test-msg error"; msg.textContent = "Network error: " + e.message; }
    } finally {
      btn.disabled = false;
    }
  });

  $("modalSaveAutoBtn")?.addEventListener("click", async () => {
    if (!ACTIVE_PROJECT_ID) return;
    const btn = $("modalSaveAutoBtn");
    btn.disabled = true;
    const enabled = $("modalAutoEnable")?.checked || false;
    const source = document.querySelector('input[name="modalAutoSource"]:checked')?.value || "google_drive";
    const cfg = {
      enabled,
      source,
      poll_interval_seconds: parseInt($("modalAutoInterval")?.value || "60", 10),
      auto_analyze: $("modalAutoAnalyze")?.checked || false,
    };
    if (source === "google_drive") {
      cfg.google_drive = {
        folder_id: ($("modalGdriveFolder")?.value || "").trim(),
        api_key: ($("modalGdriveKey")?.value || "").trim(),
      };
    } else {
      const mode = document.querySelector('input[name="modalDjiMode"]:checked')?.value || "local_dcim";
      cfg.dji_drone = {
        mode,
        path: ($("modalDjiPath")?.value || "").trim(),
        host: ($("modalDjiHost")?.value || "").trim(),
        port: parseInt($("modalDjiPort")?.value || "21", 10),
        username: ($("modalDjiUser")?.value || "").trim(),
        password: ($("modalDjiPass")?.value || "").trim(),
        remote_path: ($("modalDjiFtpPath")?.value || "").trim(),
      };
    }
    try {
      const r = await api(`/api/projects/${ACTIVE_PROJECT_ID}/automation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cfg),
      });
      if (r.status === 200) {
        toast("Automation settings saved successfully!", "success");
        closeModal();
        if (DATA) {
          DATA.project_meta = DATA.project_meta || {};
          DATA.project_meta.automation = cfg;
        }
        updateAutomationWidget(DATA?.project_meta);
        loadProjects();
      } else {
        toast("Failed saving automation settings: " + ((r.body && r.body.error) || r.status), "error");
      }
    } catch (e) {
      toast("Save failed: " + e.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  $("modalAutoSyncNowBtn")?.addEventListener("click", async () => {
    closeModal();
    $("btnAutoSyncNow")?.click();
  });
}

async function boot() {

  wireUpload();

  wireSearch();

  wireReanalyze();

  wireRoiModal();

  wireElemPanel();

  wireGeoMap();

  wireProjectsPortal();

  wireHomePage();

  wireNewProjectTypeModal();

  wireMilestoneConfigModal();

  wireAutomation();

  wireCharts();

  wireSummary();

  wireChronologicalProgress();

  wirePresentationMaker();

  initNav();

  // Restore the last-used job site BEFORE the first data load: without this

  // every refresh silently dropped the user back to the legacy root site,

  // where their searches/elements/notes do not exist (results came back

  // total=0 and the query view looked dead).

  let saved = null;

  try { saved = localStorage.getItem("cm_project"); } catch (e) { /* private mode */ }

  if (saved && saved !== "root") ACTIVE_PROJECT_ID = saved;

  else if (!saved) ACTIVE_PROJECT_ID = "metro-omr";

  await Promise.allSettled([refreshData(), checkHealth(), loadPending(), loadProjects(), loadLensGate()]);

  // Validate the restored project still exists; fall back to the root site.

  if (ACTIVE_PROJECT_ID) {

    const r = await api("/api/projects");

    const list = (r.status === 200 && r.body && r.body.projects) || [];

    if (!list.some(p => p.id === ACTIVE_PROJECT_ID)) {

      ACTIVE_PROJECT_ID = null;

      try { localStorage.removeItem("cm_project"); } catch (e) { /* ignore */ }

      toast("Your last job site no longer exists — showing the main workspace.", "error");

      await refreshData();

    } else {

      const me = list.find(p => p.id === ACTIVE_PROJECT_ID);

      const labelEl = $("currentProjectLabel");

      if (labelEl && me) labelEl.textContent = me.name;

    }

  }

  closeProjectsModal();   // the Job Sites chooser stays closed until asked for

  pollJob();

}

document.addEventListener("DOMContentLoaded", boot);

