"""Photo-to-photo construction progress summaries.

Each analyzed photo is compared only with the immediately previous photo.
This module intentionally does not infer floors or carry the old floor
ledger into the new summaries. A lower count is reported as reduced
visibility, not as confirmed physical removal.
"""

from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Iterable


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _counts(cap: dict | None) -> dict[str, int]:
    raw = (cap or {}).get("by_group") or {}
    return {str(k): _int(v) for k, v in raw.items()}


def _groups(current: dict, previous: dict) -> list[str]:
    preferred = ["columns", "walls", "floors"]
    seen = set(preferred)
    return [g for g in preferred if g in current or g in previous] + sorted(
        (set(current) | set(previous)) - seen
    )


def _label(group: str) -> str:
    return {
        "columns": "column",
        "walls": "wall",
        "floors": "floor/roof slab",
    }.get(group, group.replace("_", " "))


def _plural(n: int, word: str) -> str:
    return word if abs(n) == 1 else word + "s"


def _delta_text(deltas: dict[str, int]) -> str:
    parts = []
    for group in _groups(deltas, deltas):
        n = _int(deltas.get(group, 0))
        if n:
            parts.append(f"{n:+d} {_plural(n, _label(group))}")
    return ", ".join(parts) or "no net change"


def _count_text(groups: dict[str, int]) -> str:
    parts = []
    for group in _groups(groups, groups):
        n = _int(groups.get(group, 0))
        if n:
            parts.append(f"{n} {_plural(n, _label(group))}")
    return ", ".join(parts) or "no structural elements"


def compare_captures(current: dict, previous: dict | None) -> dict:
    """Return auditable current-vs-previous counts and deltas."""
    now = _counts(current)
    before = _counts(previous)
    groups = _groups(now, before)
    if previous is None:
        deltas = {g: None for g in groups}
        net = None
        additions = {g: 0 for g in groups}
        reduction = {g: 0 for g in groups}
    else:
        deltas = {g: _int(now.get(g, 0)) - _int(before.get(g, 0)) for g in groups}
        net = sum(deltas.values())
        additions = {g: max(0, n) for g, n in deltas.items()}
        reduction = {g: max(0, -n) for g, n in deltas.items()}
    return {
        "previous_stem": (previous or {}).get("stem"),
        "previous_label": (previous or {}).get("label") or (previous or {}).get("stem"),
        "current_stem": current.get("stem"),
        "current_label": current.get("label") or current.get("stem"),
        "groups": groups,
        "previous_counts": before,
        "current_counts": now,
        "delta_by_group": deltas,
        "net_delta_total": net,
        "additions_by_group": additions,
        "additions_total": sum(additions.values()) if previous is not None else sum(now.values()),
        "reduction_by_group": reduction,
        "reduction_total": sum(reduction.values()),
    }


def summarize_capture(current: dict, previous: dict | None) -> dict:
    """Create the per-photo summary shown when that photo is selected.

    Written in natural, field-ready language that a site engineer or project
    manager would actually write or say: clear status of what was poured/built,
    which floor is active, and cumulative milestones. No academic jargon.
    """
    change = compare_captures(current, previous)
    label = escape(str(current.get("label") or current.get("stem") or "Capture"))
    date = escape(str(current.get("date") or "Undated"))
    current_groups = change["current_counts"]
    current_total = sum(current_groups.values())

    cum = current.get("cumulative") or {}
    storey_info = current.get("storey_info") or {}
    tracking_mode = current.get("tracking_mode", "floor")
    is_stage_mode = (tracking_mode == "stage")

    active_floor = cum.get("active_floor", cum.get("rising_floor"))
    active_new = _int(cum.get("active_floor_new", cum.get("active_stage_new", 0)))
    active_delta = cum.get("active_floor_delta") or {}
    cum_total = _int(cum.get("cumulative_total", 0)) or current_total

    active_stg_num = current.get("active_stage", cum.get("active_stage"))
    active_stg_name = current.get("active_stage_name", cum.get("active_stage_name", f"Stage {active_stg_num}"))
    stages_done = _int(cum.get("stages_completed", 0))
    stages_total = _int(cum.get("stages_total", len(current.get("stages") or [])))

    floors_done = _int(cum.get("floors_completed", 0))
    floors_seen = max(1, _int(cum.get("floors_seen", 0)))

    floor_name = ""
    if storey_info.get("label"):
        raw_lbl = str(storey_info["label"])
        floor_name = raw_lbl if "floor" in raw_lbl.lower() else f"{raw_lbl} floor"

    storey_provenance = ""
    if floor_name:
        origin = str(storey_info.get("source") or "auto")
        provenance = "manual entry" if origin == "manual" else f"{origin} reading, unverified"
        storey_provenance = f" Framing the <strong>{escape(floor_name)}</strong> ({escape(provenance)})."

    if previous is None:
        if is_stage_mode and active_stg_num is not None:
            counts_str = _count_text(current_groups)
            breakdown = f" ({counts_str})" if counts_str else ""
            text = f"<strong>As of {date}:</strong> Initial baseline inspection for Stage {active_stg_num}: {escape(active_stg_name)}{breakdown}.{storey_provenance} Upload subsequent inspection captures to track installation deltas over time."
            highlights = [
                {"label": f"As of: {date}", "type": "neutral"},
                {"label": f"Stage {active_stg_num}: {active_stg_name}", "type": "neutral"},
                {"label": f"Site Total: {current_total} elements", "type": "neutral"},
            ]
        else:
            counts_str = _count_text(current_groups)
            breakdown = f"the number of {counts_str}." if counts_str else f"{current_total} structural elements recorded."
            text = f"<strong>As of {date}:</strong> {breakdown}{storey_provenance} Upload subsequent inspection captures to track installation deltas over time."
            highlights = [
                {"label": f"As of: {date}", "type": "neutral"},
                {"label": f"Site Total: {current_total} elements", "type": "neutral"},
            ]
        if storey_info.get("label"):
            origin = str(storey_info.get("source") or "auto")
            lbl_type = "neutral" if origin == "manual" else "warn"
            highlights.append({"label": f"Level: {storey_info['label']}" + (" (unverified)" if origin != "manual" else ""), "type": lbl_type})
        for g, cnt in current_groups.items():
            if cnt > 0:
                highlights.append({"label": f"{g.title()}: {cnt}", "type": "neutral"})
    else:
        previous_label = escape(str(change["previous_label"] or "previous inspection"))
        prev_cum_total = _int((previous.get("cumulative") or {}).get("cumulative_total", 0))
        d_cum = cum_total - prev_cum_total if prev_cum_total else None

        if is_stage_mode and active_stg_num is not None:
            prev_stg = previous.get("active_stage", (previous.get("cumulative") or {}).get("active_stage"))
            stg_advanced = (prev_stg is not None and active_stg_num > prev_stg)
            add_txt = f"<strong>{change['additions_total']} new elements</strong> verified" if change['additions_total'] else "steady state"
            if stg_advanced:
                headline = f"Site advanced from <strong>Stage {prev_stg}</strong> to <strong>Stage {active_stg_num}: {escape(active_stg_name)}</strong> ({add_txt} since {previous_label})."
            else:
                headline = f"Active works ongoing at <strong>Stage {active_stg_num}: {escape(active_stg_name)}</strong> ({add_txt} since {previous_label})."

            cum_str = f"Total site infrastructure count stands at <strong>{cum_total} elements</strong>"
            if d_cum is not None and d_cum != 0:
                cum_str += f" ({d_cum:+d} net change)"
            cum_str += f", with <strong>{stages_done} of {stages_total} sequential stages</strong> verified complete."

            text = f"<strong>Progress Update ({date} — {label}):</strong> {headline} {cum_str}"

            highlights = [
                {"label": f"Stage {active_stg_num}: {active_stg_name}", "type": "up" if stg_advanced else "neutral"},
                {"label": f"Total: {cum_total}" + (f" ({d_cum:+d})" if d_cum else ""), "type": "up" if (d_cum or 0) > 0 else "neutral"},
                {"label": f"{stages_done}/{stages_total} Stages Complete", "type": "neutral"}
            ]
            for g, cnt in change.get("additions_by_group", {}).items():
                if cnt > 0:
                    highlights.append({"label": f"+{cnt} {g.title()}", "type": "col"})
        else:
            work_items = []
            c_add = _int(active_delta.get("columns", 0))
            w_add = _int(active_delta.get("walls", 0))
            s_add = _int(active_delta.get("slabs", 0))
            if c_add > 0:
                work_items.append(f"<strong>{c_add} new column{'s' if c_add > 1 else ''}</strong>")
            if w_add > 0:
                work_items.append(f"<strong>{w_add} new wall section{'s' if w_add > 1 else ''}</strong>")
            if s_add > 0:
                work_items.append(f"<strong>{s_add} new floor/deck slab{'s' if s_add > 1 else ''}</strong>")

            floor_str = f"Floor {active_floor}" if active_floor is not None else "the active floor"
            floors_roster = [f.get("floor") for f in current.get("floors") or [] if isinstance(f, dict)]

            if active_floor is not None and floors_roster and active_floor not in floors_roster:
                headline = f"<strong>Floor {active_floor}</strong> was not detected as a credible band in this capture (out of frame or occluded)."
            elif work_items:
                work_str = ", ".join(work_items)
                headline = f"Progress on <strong>{floor_str}</strong>: {work_str} added since {previous_label}."
            elif active_new > 0:
                headline = f"Progress on <strong>{floor_str}</strong>: <strong>{active_new} new elements</strong> added since {previous_label}."
            else:
                headline = f"Steady state: no new elements added to the active floor (<strong>{floor_str}</strong>) since {previous_label} (ongoing curing or rebar prep)."

            cum_str = f"Total site progress stands at <strong>{cum_total} elements</strong>"
            if d_cum is not None and d_cum != 0:
                cum_str += f" ({d_cum:+d} net overall)"
            cum_str += f", with <strong>{floors_done} of {floors_seen} floors</strong> structurally completed."

            framing_str = f" Current camera angle frames the <strong>{escape(floor_name)}</strong>." if floor_name else ""

            text = (
                f"<strong>Progress Update ({date} — {label}):</strong> "
                f"{headline} {cum_str}{framing_str}"
            )

            highlights = []
            if active_floor is not None:
                highlights.append({
                    "label": f"Floor {active_floor} (+{active_new} new)" if active_new else f"Floor {active_floor} (steady)",
                    "type": "up" if active_new else "neutral"
                })
            highlights.append({
                "label": f"Site Total: {cum_total}" + (f" ({d_cum:+d})" if d_cum else ""),
                "type": "up" if (d_cum or 0) > 0 else "neutral"
            })
            if c_add:
                highlights.append({"label": f"+{c_add} Columns", "type": "col"})
            if s_add:
                highlights.append({"label": f"+{s_add} Slabs", "type": "slab"})
            if w_add:
                highlights.append({"label": f"+{w_add} Walls", "type": "wall"})
            highlights.append({"label": f"{floors_done}/{floors_seen} floors done", "type": "neutral"})

    return {
        "title": f"Site Progress — {current.get('label') or current.get('stem') or 'Capture'}",
        "text": text,
        "highlights": highlights,
        "source": "photo-delta",
        "model": None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "progress_vs_previous": change,
    }


def summarize_sequence(captures: Iterable[dict]) -> dict:
    """Compile all per-photo comparisons into the final project summary."""
    rows = list(captures)
    if not rows:
        return {
            "title": "Final Progress Summary",
            "text": "No analyzed photos are available yet.",
            "highlights": [],
            "source": "photo-delta",
            "steps": [],
        }
    first, last = rows[0], rows[-1]
    first_groups = _counts(first)
    last_groups = _counts(last)
    groups = _groups(last_groups, first_groups)
    net = {g: _int(last_groups.get(g, 0)) - _int(first_groups.get(g, 0)) for g in groups}
    first_cum = first.get("cumulative") or {}
    last_cum = last.get("cumulative") or {}
    first_active = first_cum.get("active_floor", first_cum.get("rising_floor"))
    last_active = last_cum.get("active_floor", last_cum.get("rising_floor"))
    floors_done = _int(last_cum.get("floors_completed", 0))
    floors_seen = max(1, _int(last_cum.get("floors_seen", 0)))
    last_cum_total = (_int(last_cum.get("cumulative_total", 0))
                      or sum(last_groups.values()))
    active_additions = sum(
        _int((row.get("cumulative") or {}).get("active_floor_new", 0))
        for row in rows[1:])
    steps = []
    positive_step_total = 0
    for index, row in enumerate(rows):
        previous = rows[index - 1] if index else None
        change = compare_captures(row, previous)
        row_cum = row.get("cumulative") or {}
        if previous is not None:
            positive_step_total += change["additions_total"]
        steps.append({
            "capture": row.get("stem"),
            "label": row.get("label") or row.get("stem"),
            "date": row.get("date"),
            "previous_capture": change["previous_stem"],
            "active_floor": row_cum.get("active_floor", row_cum.get("rising_floor")),
            "active_floor_new": _int(row_cum.get("active_floor_new", 0)),
            "net_delta_total": change["net_delta_total"],
            "additions_by_group": change["additions_by_group"],
            "additions_total": change["additions_total"],
            "reduction_total": change["reduction_total"],
            "delta_by_group": change["delta_by_group"],
        })
    first_total = sum(first_groups.values())
    last_total = sum(last_groups.values())
    net_total = last_total - first_total
    comparisons = max(0, len(rows) - 1)
    is_stage_mode = any(r.get("tracking_mode") == "stage" for r in rows)
    first_stg = first.get("active_stage", first_cum.get("active_stage"))
    first_stg_name = first.get("active_stage_name", first_cum.get("active_stage_name", f"Stage {first_stg}"))
    last_stg = last.get("active_stage", last_cum.get("active_stage"))
    last_stg_name = last.get("active_stage_name", last_cum.get("active_stage_name", f"Stage {last_stg}"))
    stages_done = _int(last_cum.get("stages_completed", 0))
    stages_total = _int(last_cum.get("stages_total", len(last.get("stages") or [])))

    if len(rows) == 1:
        if is_stage_mode and last_stg is not None:
            text = (
                f"<strong>Baseline Project State ({first.get('date') or 'Initial inspection'}):</strong> "
                f"Recorded <strong>{last_cum_total} infrastructure elements</strong> on site."
                f" Active construction is at <strong>Stage {last_stg}: {escape(last_stg_name)}</strong>."
                f" Upload subsequent milestone photos to track stage completion."
            )
        else:
            text = (
                f"<strong>Baseline Project State ({first.get('date') or 'Initial inspection'}):</strong> "
                f"Recorded <strong>{last_cum_total} structural elements</strong> on site."
                + (f" Active construction is on <strong>Floor {last_active}</strong>." if last_active is not None else "")
                + " Upload subsequent milestone photos to track progress deltas."
            )
    else:
        first_label = escape(str(first.get("label") or first.get("stem") or "Start"))
        last_label = escape(str(last.get("label") or last.get("stem") or "Current"))
        date_start = escape(str(first.get("date") or "initial survey"))
        date_end = escape(str(last.get("date") or "latest survey"))
        date_span = f"from {date_start} to {date_end}" if date_start != date_end else f"on {date_start}"

        if is_stage_mode and first_stg is not None and last_stg is not None:
            if first_stg != last_stg:
                stage_str = f"construction advanced sequentially from <strong>Stage {first_stg} ({escape(first_stg_name)})</strong> to <strong>Stage {last_stg} ({escape(last_stg_name)})</strong>"
            else:
                stage_str = f"construction focused on <strong>Stage {last_stg} ({escape(last_stg_name)})</strong>"
            text = (
                f"<strong>Overall Infrastructure Progress Summary across {len(rows)} Milestones ({date_span}):</strong> "
                f"Over this monitoring window, {stage_str}. "
                f"A total of <strong>{positive_step_total or active_additions} new structural elements</strong> were verified across milestone inspections, "
                f"bringing the cumulative total to <strong>{last_cum_total} elements</strong> with "
                f"<strong>{stages_done} of {stages_total} stages</strong> completed ({first_label} → {last_label})."
            )
        elif first_active is not None and last_active is not None and first_active != last_active:
            stage_str = f"construction advanced vertically from <strong>Floor {first_active}</strong> to <strong>Floor {last_active}</strong>"
            text = (
                f"<strong>Overall Project Summary across {len(rows)} Milestones ({date_span}):</strong> "
                f"Over this period, {stage_str}. "
                f"A total of <strong>{active_additions} new structural elements</strong> were added across the milestones, "
                f"bringing the cumulative site total to <strong>{last_cum_total} elements</strong> with "
                f"<strong>{floors_done} of {floors_seen} floors</strong> structurally completed ({first_label} → {last_label})."
            )
        elif last_active is not None:
            stage_str = f"construction focused primarily on <strong>Floor {last_active}</strong>"
            text = (
                f"<strong>Overall Project Summary across {len(rows)} Milestones ({date_span}):</strong> "
                f"Over this period, {stage_str}. "
                f"A total of <strong>{active_additions} new structural elements</strong> were added across the milestones, "
                f"bringing the cumulative site total to <strong>{last_cum_total} elements</strong> with "
                f"<strong>{floors_done} of {floors_seen} floors</strong> structurally completed ({first_label} → {last_label})."
            )
        else:
            stage_str = "construction progressed across the observed levels"
            text = (
                f"<strong>Overall Project Summary across {len(rows)} Milestones ({date_span}):</strong> "
                f"Over this period, {stage_str}. "
                f"A total of <strong>{active_additions} new structural elements</strong> were added across the milestones, "
                f"bringing the cumulative site total to <strong>{last_cum_total} elements</strong> with "
                f"<strong>{floors_done} of {floors_seen} floors</strong> structurally completed ({first_label} → {last_label})."
            )

    highlights = [
        {"label": f"Milestones: {len(rows)} photos", "type": "neutral"},
    ]
    if is_stage_mode and last_stg is not None:
        highlights.append({"label": f"Active: Stage {last_stg} ({last_stg_name})", "type": "neutral"})
        highlights.append({"label": f"+{positive_step_total or active_additions} Elements Added", "type": "up" if (positive_step_total or active_additions) else "neutral"})
        highlights.append({"label": f"Site Total: {last_cum_total}", "type": "neutral"})
        highlights.append({"label": f"{stages_done} of {stages_total} Stages Complete", "type": "neutral"})
    else:
        highlights.append({"label": (f"Active Level: Floor {last_active}" if last_active is not None else "Active Level: —"), "type": "neutral"})
        highlights.append({"label": f"+{active_additions} Elements Added", "type": "up" if active_additions else "neutral"})
        highlights.append({"label": f"Site Total: {last_cum_total}", "type": "neutral"})
    return {
        "title": "Overall Site Progress Summary",
        "text": text,
        "highlights": highlights,
        "source": "photo-delta",
        "model": None,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "first_capture": first.get("stem"),
        "last_capture": last.get("stem"),
        "first_total": first_total,
        "last_total": last_total,
        "net_delta_total": active_additions,
        "positive_additions_total": positive_step_total,
        "active_additions_total": active_additions,
        "active_floor_first": first_active,
        "active_floor_last": last_active,
        "net_delta_by_group": net,
        "steps": steps,
    }

