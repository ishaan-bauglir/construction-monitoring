"""Progress narrative generator: construction site progress summaries.

Generates clear, professional construction progress summaries comparing
site captures against prior milestones.  Written for all stakeholders:
site owners, project managers, site engineers, and structural engineers.

Integrates with local Ollama if an instruction/chat model is available
(e.g. llama3.2, qwen2.5, phi3, mistral). Falls back gracefully to a
deterministic, traceable summary if Ollama is offline or only has
vision models (like moondream).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

# Known non-text / vision-only models to avoid for pure text synthesis
VISION_ONLY_MODELS = {"moondream", "llava", "bakllava"}


def get_available_ollama_text_models(timeout: float = 1.5) -> list[str]:
    """Return names of local Ollama models suitable for text generation."""
    try:
        req = urllib.request.Request(f"{OLLAMA_HOST}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = data.get("models") or []
            candidates = []
            for m in models:
                name = m.get("name") or m.get("model") or ""
                base = name.split(":")[0].lower()
                if base and base not in VISION_ONLY_MODELS:
                    candidates.append(name)
            return candidates
    except Exception:
        return []


def _fmt_delta(n) -> str:
    """Signed delta for prose: '+3', '-2', or 'no change'."""
    n = int(n or 0)
    return "no change" if n == 0 else f"{n:+d}"


def synthesize_deterministic_summary(cap: dict, prev: dict | None) -> dict:
    """Narrative for one capture, read by owners, PMs and engineers alike.

    Headline numbers come from the cumulative floor ledger (a finished lower
    floor never regresses when the camera moves up to the rising floor); the
    raw visible per-photo counts sit beside them so the trace stays honest.
    """
    cum = cap.get("cumulative") or {}
    floors_done = int(cum.get("floors_completed", 0) or 0)
    rising_floor = int(cum.get("active_floor", cum.get("rising_floor", 0)) or 0)
    active_new = int(cum.get("active_floor_new", 0) or 0)
    active_delta = cum.get("active_floor_delta") or {}
    active_transition = bool(cap.get("floor_transition"))
    rising = cum.get("rising") or {}
    r_cols = int(rising.get("columns", 0) or 0)
    r_walls = int(rising.get("walls", 0) or 0)
    cum_cols = int(cum.get("cumulative_columns", 0) or 0)
    cum_walls = int(cum.get("cumulative_walls", 0) or 0)
    cum_slabs = int(cum.get("cumulative_slabs", 0) or 0)
    cum_total = int(cum.get("cumulative_total", 0) or 0)
    # Only floors the ledger has observations for: the old rising_floor + 1
    # guard re-inflated this into arithmetic floor numbers nobody saw.
    floors_seen = max(1, int(cum.get("floors_seen", 0) or 0))
    levels = floors_seen
    cur_date = cap.get("date") or "Undated"
    label = cap.get("label") or cap.get("stem") or "Capture"
    visible_total = int(cap.get("n_confirmed") or cap.get("n_detections") or 0)
    mean_score = float(cap.get("mean_score") or 0.0)
    cov_dict = cap.get("coverage_by_group") or {}
    slab_cov = float(cov_dict.get("floors", 0.0)) * 100.0
    col_cov = float(cov_dict.get("columns", 0.0)) * 100.0

    pct_cum = cap.get("pct_cumulative") or {}

    def _pct(group: str) -> float:
        """pct_cumulative entries may be None when no target is configured."""
        try:
            return float(pct_cum.get(group) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    pct_cols = _pct("columns")
    pct_slabs = _pct("floors")
    pct_walls = _pct("walls")

    storey_info = cap.get("storey_info") or {}
    storey_txt = ""
    if storey_info.get("label"):
        origin = str(storey_info.get("source") or "auto")
        provenance = "manual entry" if origin == "manual" else f"{origin} reading, unverified"
        storey_txt = (f" Framing the {storey_info.get('label')} floor"
                      f" ({provenance}).")

    active_unit = "element" if active_new == 1 else "elements"
    active_status = (f" Active construction is on F{rising_floor}"
                     + (f" with {active_new} new {active_unit} in this capture."
                        if active_new else " with no new elements in this capture."))

    if not prev:
        text = (
            f"<strong>Site Inspection Baseline ({cur_date} — {label}):</strong> "
            f"Initial survey logged <strong>{cum_total} structural elements</strong> "
            f"({cum_cols} columns, {cum_walls} walls, {cum_slabs} slabs) "
            f"across <strong>{levels} floor level{'s' if levels > 1 else ''}</strong> "
            f"(with {floors_done} of {floors_seen} visible floors completed)."
            f"{active_status} "
            f"{storey_txt} "
            f"This survey establishes the starting baseline for vertical construction tracking."
        )
        highlights = [
            {"label": f"Baseline: {cum_total} elements", "type": "neutral"},
            {"label": f"Active: Floor {rising_floor}", "type": "neutral"},
            {"label": f"Columns: {cum_cols}", "type": "col"},
            {"label": f"Slabs: {cum_slabs}", "type": "slab"},
            {"label": f"Walls: {cum_walls}", "type": "wall"},
            {"label": f"{floors_done}/{floors_seen} floors complete", "type": "neutral"},
        ]
        if storey_info.get("label"):
            highlights.append({"label": f"Framing: {storey_info['label']}",
                               "type": "neutral"})
        return {
            "title": f"Site Progress — {label} ({cur_date})",
            "text": text,
            "highlights": highlights,
            "source": "deterministic",
            "model": None,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        }

    pcum = prev.get("cumulative") or {}
    d_cum_cols = cum_cols - int(pcum.get("cumulative_columns", 0))
    d_cum_walls = cum_walls - int(pcum.get("cumulative_walls", 0))
    d_cum_slabs = cum_slabs - int(pcum.get("cumulative_slabs", 0))
    d_cum_total = cum_total - int(pcum.get("cumulative_total", 0))
    d_floors_done = floors_done - int(pcum.get("floors_completed", 0))
    d_floors_seen = floors_seen - int(pcum.get("floors_seen", 0))
    prev_rising = int(pcum.get("active_floor", pcum.get("rising_floor", 0)) or 0)
    prev_date = prev.get("date") or "prior survey"
    prev_label = prev.get("label") or prev.get("stem") or "prior milestone"

    work_items = []
    c_add = int(active_delta.get("columns", 0) or 0)
    w_add = int(active_delta.get("walls", 0) or 0)
    s_add = int(active_delta.get("slabs", 0) or 0)
    if c_add > 0:
        work_items.append(f"<strong>{c_add} new column{'s' if c_add > 1 else ''}</strong>")
    if w_add > 0:
        work_items.append(f"<strong>{w_add} new wall section{'s' if w_add > 1 else ''}</strong>")
    if s_add > 0:
        work_items.append(f"<strong>{s_add} new floor/deck slab{'s' if s_add > 1 else ''}</strong>")

    floor_str = f"Floor {rising_floor}"

    if active_transition or rising_floor != prev_rising:
        change_txt = f"Work advanced vertically to <strong>{floor_str}</strong>."
        if work_items:
            change_txt += f" Active progress observed: {', '.join(work_items)} poured/erected."
    elif work_items:
        change_txt = f"Progress observed on <strong>{floor_str}</strong>: {', '.join(work_items)} poured/erected since {prev_label}."
    elif active_new > 0:
        change_txt = f"Progress observed on <strong>{floor_str}</strong>: <strong>{active_new} new elements</strong> added since {prev_label}."
    else:
        change_txt = f"No new structural elements added on <strong>{floor_str}</strong> since {prev_label} (steady state / ongoing curing or rebar prep)."

    cum_str = f"Total site progress stands at <strong>{cum_total} elements</strong>"
    if d_cum_total != 0:
        cum_str += f" ({d_cum_total:+d} overall)"
    cum_str += f", with <strong>{floors_done} of {floors_seen} floors</strong> structurally completed."

    framing_str = f" Current camera angle frames the <strong>{storey_info.get('label')} floor</strong>." if storey_info.get("label") else ""

    text = (
        f"<strong>Progress Update ({cur_date} — {label}):</strong> "
        f"{change_txt} {cum_str}{framing_str}"
    )

    highlights = [
        {"label": f"Floor {rising_floor} (+{active_new} new)" if active_new else f"Floor {rising_floor} (steady)",
         "type": "up" if active_new else "neutral"},
        {"label": f"Site Total: {cum_total}" + (f" ({d_cum_total:+d})" if d_cum_total else ""),
         "type": "up" if d_cum_total > 0 else "neutral"},
    ]
    if c_add:
        highlights.append({"label": f"+{c_add} Columns", "type": "col"})
    if s_add:
        highlights.append({"label": f"+{s_add} Slabs", "type": "slab"})
    if w_add:
        highlights.append({"label": f"+{w_add} Walls", "type": "wall"})
    highlights.append({"label": f"{floors_done}/{floors_seen} floors done", "type": "neutral"})

    return {
        "title": f"Site Progress — {label} ({cur_date})",
        "text": text,
        "highlights": highlights,
        "source": "deterministic",
        "model": None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }


def query_ollama_summary(cap: dict, prev: dict | None, model: str, timeout: float = 20.0) -> str | None:
    """Query local Ollama LLM to synthesize a clear construction progress summary for all stakeholders."""
    cols = (cap.get("by_group") or {}).get("columns") or 0
    walls = (cap.get("by_group") or {}).get("walls") or 0
    slabs = (cap.get("by_group") or {}).get("floors") or 0
    cum = cap.get("cumulative") or {}
    active_floor = int(cum.get("active_floor", cum.get("rising_floor", 0)) or 0)
    # Prompt context counts floors with ledger observations - not camera
    # bands, and not "active floor + 1" arithmetic.
    levels = max(1, int(cum.get("floors_seen", 0) or 0))
    active_new = int(cum.get("active_floor_new", 0) or 0)
    active_delta = cum.get("active_floor_delta") or {}
    active_transition = bool(cap.get("floor_transition"))
    total = cap.get("n_detections") or 0
    mean_score = cap.get("mean_score") or 0.0
    label = cap.get("label") or "Current capture"
    cur_date = cap.get("date") or "Undated"
    site_total = int(cum.get("cumulative_total", total) or 0)

    cov_dict = cap.get("coverage_by_group") or {}
    slab_cov = float(cov_dict.get("floors", 0.0)) * 100.0

    prev_info = "This is the first site survey (baseline)."
    if prev:
        prev_date = prev.get("date") or "prior survey"
        prev_label = prev.get("label") or "prior milestone"
        prev_active = int((prev.get("cumulative") or {}).get("active_floor", 0) or 0)
        prev_info = (
            f"Compared to previous survey on {prev_date} ({prev_label}): "
            f"active floor changed F{prev_active} → F{active_floor}; "
            f"{active_new} new elements were added to the active floor; "
            f"site cumulative total is {site_total}."
        )

    prompt = (
        f"You are a site engineer giving a quick, natural verbal update to your project manager about what happened on site for {label} ({cur_date}).\n"
        f"Speak naturally and casually, like an engineer talking to a colleague on site. Do NOT use robotic or academic jargon.\n"
        f"Never say things like 'diagnostic only', 'reframing is not removal', or 'unverified reading'.\n\n"
        f"What was built:\n"
        f"- Active Level: Floor {active_floor}\n"
        f"- New elements added on this floor: {active_new} (Columns: {int(active_delta.get('columns', 0) or 0)}, Walls: {int(active_delta.get('walls', 0) or 0)}, Slabs: {int(active_delta.get('slabs', 0) or 0)})\n"
        f"- Total site count: {site_total} elements across {levels} floors\n"
        f"- {prev_info}\n\n"
        f"Give a straightforward 2-3 sentence update explaining what got poured or built, what floor the crew is currently working on, and what stage they're in. Keep it concise, friendly, and practical."
    )

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2, "num_predict": 220},
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_HOST}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            resp_text = (data.get("response") or "").strip()
            resp_text = re.sub(r"^[\"']|[\"']$", "", resp_text).strip()
            if len(resp_text) >= 30 and not resp_text.startswith("["):
                return resp_text
    except Exception as exc:
        print(f"[summary] Ollama call to {model} failed: {exc}", file=sys.stderr)
    return None


def generate_summary(cap: dict, prev: dict | None, prefer_llm: bool = True) -> dict:
    """Generate construction progress summary, querying local Ollama if text models are present."""
    deterministic = synthesize_deterministic_summary(cap, prev)

    if prefer_llm:
        text_models = get_available_ollama_text_models()
        if text_models:
            chosen_model = text_models[0]
            print(f"[summary] Querying local Ollama model: {chosen_model}")
            llm_text = query_ollama_summary(cap, prev, chosen_model)
            if llm_text:
                deterministic["text"] = llm_text
                deterministic["source"] = "ollama"
                deterministic["model"] = chosen_model

    return deterministic
