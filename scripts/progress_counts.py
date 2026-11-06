"""Per-capture element counts and photo-to-photo deltas for the progress UI.

Reads outputs/*_instances.json (any taxonomy - classes read dynamically),
plus config/captures.json (dates/labels), config/class_labels.json (headline
groups) and config/plan.json (optional expected totals for a true % complete).

The headline progress result is a direct comparison with the previous capture.
`photo_progress_summary` creates the per-capture narrative and final project
summary. Older floor fields are retained for compatibility with existing
consumers, but they are not used as the photo-progress result.

Writes:
  ui/data.json                 full payload consumed by the static UI
  outputs/progress_counts.csv  one row per capture per group (Excel-friendly)

stdlib only (json, csv, os, statistics) - no numpy/Pillow, so this runs
regardless of the Smart App Control DLL situation.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

try:
    import photo_progress_summary
except Exception:
    photo_progress_summary = None

try:
    import site_profiles as SP
except Exception:
    SP = None

OUT_DIR = ROOT / "outputs"
UI_DIR = ROOT / "ui"

LEVEL_GAP_FRAC = 0.12  # bands closer than this of image height merge
PALETTE = [
    "#FF3B30", "#FF9500", "#FFD60A", "#34C759", "#64D2FF",
    "#0A84FF", "#BF5AF2", "#FF375F", "#AC8E68", "#6E6E73",
]


def load_json(path: Path, default):
    # utf-8-sig: a hand-edited captures.json / .storey.json saved by Windows
    # tools carries a BOM, which plain utf-8 would reject as invalid JSON.
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def captures_for(root: Path):
    """(instances, captures_meta, out_dir, ui_dir) for a project root."""
    if (root / "projects").is_dir():
        inst = sorted((root / "outputs").glob("*_instances.json"))
        return (inst,
                load_json(root / "config" / "captures.json", {}),
                root / "outputs", root / "ui")
    inst = sorted((root / "outputs").glob("*_instances.json"))
    return (inst,
            load_json(root / "project.json", {}).get("captures", {}),
            root / "outputs", root / "ui")


# --------------------------------------------------------------------------- #
# Detection field access
#
# *_instances.json records are FLAT: class, score, iou, box_xywh, area_px,
# centroid, prompt, tier.  Older tooling wraps the same fields in a
# "detection" sub-dict, so every read goes through these accessors and both
# shapes keep working.
# --------------------------------------------------------------------------- #

def det_view(d: dict) -> dict:
    inner = d.get("detection")
    if isinstance(inner, dict):
        merged = dict(inner)
        for k, v in d.items():
            if k != "detection" and v is not None:
                merged[k] = v
        return merged
    return d


def det_class(d: dict) -> str:
    return str(det_view(d).get("class", "?"))


def det_tier(d: dict) -> str:
    v = det_view(d).get("tier") or "confirmed"
    return str(v)


def det_score(d: dict) -> float:
    try:
        return float(det_view(d).get("score", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def det_centroid(d: dict):
    c = det_view(d).get("centroid")
    if isinstance(c, (list, tuple)) and len(c) == 2:
        try:
            return float(c[0]), float(c[1])
        except (TypeError, ValueError):
            return None
    return None


def det_box(d: dict):
    b = det_view(d).get("box_xywh")
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            return tuple(float(v) for v in b)
        except (TypeError, ValueError):
            return None
    return None


def map_group(cls: str, labels: dict) -> str:
    mapping = labels.get("mapping") or {}
    for k, v in mapping.items():
        if str(k).lower() == str(cls).lower():
            return v or str(cls)
    if (labels.get("groups") or {}).get(cls):
        return cls
    return str(cls)


def normalize_detections(dets: list) -> list:
    """Flat detection views, skipping non-dict entries."""
    return [det_view(d) for d in (dets or []) if isinstance(d, dict)]


def levels_from_centroids(centroids: list, height: float,
                          slab_bands: list | None = None) -> tuple:
    """Vertical bands with slab-deck anchors: (n_bands, members, band_of).

    Same 1-D clustering as before (bands closer than LEVEL_GAP_FRAC merge),
    but band *indices* are floor numbers counted from the ground up: band 0
    is the lowest band in the image (largest y).  ``band_of`` maps each input
    centroid index -> band index so callers can count per-floor elements.
    When slab deck positions are known, a deck sitting between two would-be
    bands sharpens the boundary into a floor break.
    """
    if not centroids or height <= 0:
        return 0, [], {}
    pts = [(i, c[1]) for i, c in enumerate(centroids)
           if isinstance(c, (list, tuple)) and len(c) == 2]
    if not pts:
        return 0, [], {}
    gap = LEVEL_GAP_FRAC * height
    ordered = sorted(pts, key=lambda t: t[1])          # top -> bottom
    bands_top: list = [[ordered[0]]]
    for idx, y in ordered[1:]:
        last_y = bands_top[-1][-1][1]
        close = y - last_y <= gap
        # A deck line between two near centroids means two floors even when
        # the gap test alone would merge them: the deck IS the floor break.
        cut = bool(slab_bands) and _deck_cut_between(last_y, y, slab_bands, gap)
        if close and not cut:
            bands_top[-1].append((idx, y))
        else:
            bands_top.append([(idx, y)])
    # re-index bottom-up: lowest band (largest y) = floor 0
    bands = list(reversed(bands_top))
    band_of: dict = {}
    sizes: list = []
    for b, members in enumerate(bands):
        sizes.append(len(members))
        for idx, _ in members:
            band_of[idx] = b
    return len(bands), sizes, band_of


def _deck_cut_between(lo: float, hi: float, slab_bands: list, gap: float) -> bool:
    """True when a slab deck y sits between two centroid bands."""
    for sb in slab_bands:
        y = sb[0] if isinstance(sb, (list, tuple)) else float(sb)
        if lo + 0.2 * gap < y < hi - 0.1 * gap:
            return True
    return False


def slab_deck_bands(dets: list, width: float, height: float, labels: dict) -> list:
    """Deck lines: median centroid-y of *confirmed wide horizontal* slabs.

    A deck is a slab whose box is wide (aspect >= 2.5) and spans a good share
    of the image width (>= 0.30); narrow/vertical slab fragments (edge strips,
    parapet bits) never anchor a floor.  Unconfirmed slabs never anchor (they
    are the ones most likely to be clutter).  Returns sorted float y values,
    one per merged deck; callers count "decks below a band" for floor numbers.
    """
    decks = []
    for d in dets:
        if map_group(det_class(d), labels) != "floors":
            continue
        if det_tier(d) != "confirmed":
            continue
        box = det_box(d)
        cen = det_centroid(d)
        if box is None or cen is None or height <= 0:
            continue
        _, _, bw, bh = box
        if bh <= 0 or bw / bh < 2.5:
            continue
        if width > 0 and bw / width < 0.30:
            continue  # a small slab patch is not a whole deck line
        decks.append(float(cen[1]))
    if not decks:
        return []
    decks.sort()
    gap = LEVEL_GAP_FRAC * height
    merged = [[decks[0]]]
    for y in decks[1:]:
        if y - merged[-1][-1] <= gap:
            merged[-1].append(y)
        else:
            merged.append([y])
    return [round(statistics.median(b), 2) for b in merged]


def floor_breakdown(dets: list, width: float, height: float, labels: dict,
                    anchor: dict | None = None) -> list:
    """Per-floor elements with absolute floor numbers (floor 0 = ground).

    Only CONFIRMED detections participate.  Floors come from vertical bands,
    numbered by the deck lines *below* each band (a deck caps the floor under
    it, so the ground floor has no deck below it).  When a storey anchor is
    available - a VLM/manual reading of which floor a photo shows,
    ``{"index": int, "source": str, "label": str}`` - the whole stack is
    shifted so the highest visible band sits on that floor, which keeps floor
    numbers stable across captures when no deck is in frame.  The raw
    geometric number and the shift are kept per row, so every number is
    traceable to its evidence.

    Each row: {"floor", "bands", "columns", "walls", "slabs", "n",
               "has_deck", "complete", "index_geometry", "index_shift"}.
    ``complete`` = this floor's slab was seen (a deck above or inside the
    band); the highest floor that is not complete is the rising one.
    """
    conf_idx = [i for i, d in enumerate(dets) if det_tier(d) == "confirmed"]
    cents: list = []
    order: list = []
    for i in conf_idx:
        cen = det_centroid(dets[i])
        if cen is not None:
            order.append(i)
            cents.append(cen)
    decks = slab_deck_bands(dets, width, height, labels)
    if not cents:
        return []
    n, _sizes, band_of = levels_from_centroids(cents, height, decks)
    gap = LEVEL_GAP_FRAC * height
    band_ys: dict = {}
    for pos, b in band_of.items():
        band_ys.setdefault(b, []).append(cents[pos][1])
    band_mid = {b: statistics.median(v) for b, v in band_ys.items()}

    def decks_below(b: int) -> int:
        """Decks below the band = floors underneath it (ground floor = 0)."""
        return sum(1 for y in decks if y > band_mid[b] + 0.6 * gap)

    def deck_above(b: int) -> bool:
        """A deck above the band: this floor's slab is cast."""
        return any(y < band_mid[b] - 0.6 * gap for y in decks)

    def deck_inside(b: int) -> bool:
        """The band's own slab (deck merged into the band) is cast."""
        ys = band_ys.get(b) or [band_mid[b]]
        lo, hi = min(ys) - 0.5 * gap, max(ys) + 0.5 * gap
        return any(lo <= y <= hi for y in decks)

    geo = {b: decks_below(b) for b in band_mid}
    shift = 0
    if anchor and isinstance(anchor.get("index"), int) and band_mid:
        # The anchor names the floor of the HIGHEST visible band - the active
        # work the capture was taken for - so the stack is shifted onto it
        # counted in band indexes.  Deck lines are only detected on some
        # frames (aerial shots of wide slabs often miss them), while the band
        # split is what every frame has; the raw geometric number stays per
        # row as index_geometry.
        shift = int(anchor["index"]) - max(band_mid)

    rows: list = []
    for b in range(n):
        members = [order[pos] for pos, bb in band_of.items() if bb == b]
        complete = deck_above(b) or deck_inside(b)
        row = {"floor": b + shift, "bands": [b], "columns": 0, "walls": 0,
               "slabs": 0, "n": 0, "has_deck": complete, "complete": complete,
               "index_geometry": geo.get(b, 0), "index_shift": shift}
        for i in members:
            grp = map_group(det_class(dets[i]), labels)
            if grp == "columns":
                row["columns"] += 1
            elif grp == "walls":
                row["walls"] += 1
            elif grp == "floors":
                row["slabs"] += 1
            row["n"] += 1
        rows.append(row)

    # Two bands can land on the same absolute floor (e.g. a slab line that
    # did not merge with its columns): one row per floor, counts summed.
    merged: dict = {}
    for row in rows:
        f = row["floor"]
        prev = merged.get(f)
        if prev is None:
            merged[f] = row
            continue
        for k in ("columns", "walls", "slabs", "n"):
            prev[k] += row[k]
        prev["has_deck"] = prev["has_deck"] or row["has_deck"]
        prev["complete"] = prev["complete"] or row["complete"]
        prev["bands"].extend(row["bands"])
        prev["index_geometry"] = min(prev["index_geometry"], row["index_geometry"])
    return [merged[f] for f in sorted(merged)]


def top_band_elements(dets: list, width: float, height: float, labels: dict,
                      anchor: dict | None = None) -> dict:
    """Confirmed elements of the highest visible floor (the rising one)."""
    fl = floor_breakdown(dets, width, height, labels, anchor)
    if not fl:
        return {"floor": None, "columns": 0, "walls": 0, "slabs": 0, "n": 0,
                "complete": False}
    top = fl[-1]
    return {"floor": top["floor"], "columns": top["columns"],
            "walls": top["walls"], "slabs": top["slabs"], "n": top["n"],
            "complete": bool(top["complete"])}


def stage_breakdown(dets: list, profile: dict) -> dict:
    """Stage-by-stage analysis for infrastructure sites (Metro, Rail, Road, Bridge).

    Determines the active construction stage first, completed prior stages,
    and partitions element counts per stage: 'stage detection first, then element count'.
    """
    stages_def = profile.get("stages") or []
    if not stages_def:
        return {"stages": [], "active_stage": None, "active_stage_name": None, "stages_completed": 0}

    conf_dets = [d for d in dets if det_tier(d) == "confirmed"]
    class_counts: dict[str, int] = {}
    for d in conf_dets:
        c = det_class(d)
        class_counts[c] = class_counts.get(c, 0) + 1

    stage_rows = []
    max_active_stage_num = 1
    has_any_detection = False

    for s_def in stages_def:
        s_num = int(s_def.get("stage", 1))
        s_id = s_def.get("id", "")
        s_name = s_def.get("name", f"Stage {s_num}")
        s_classes = s_def.get("classes", [])
        req_classes = s_def.get("required_for_complete", s_classes)

        by_class = {c: class_counts.get(c, 0) for c in s_classes}
        n_elements = sum(by_class.values())

        # Complete if required element classes have positive detections
        complete = any(class_counts.get(rc, 0) > 0 for rc in req_classes) if req_classes else (n_elements > 0)
        has_elements = n_elements > 0

        stage_rows.append({
            "stage": s_num,
            "id": s_id,
            "name": s_name,
            "classes": s_classes,
            "by_class": by_class,
            "n": n_elements,
            "has_elements": has_elements,
            "complete": complete,
            "status": "pending"  # updated below
        })

    # Sequential milestone progression: stages must proceed in order.
    # A stage cannot be completed if earlier prerequisite stages are incomplete.
    active_stage_num = stages_def[0]["stage"] if stages_def else 1
    active_stage_name = ""
    completed_count = 0

    for s_idx, row in enumerate(stage_rows):
        s_num = row["stage"]
        # If all prior stages were completed and this stage is complete, advance
        if row["complete"] and completed_count == s_idx:
            row["status"] = "completed"
            completed_count += 1
            if s_idx + 1 < len(stage_rows):
                active_stage_num = stage_rows[s_idx + 1]["stage"]
                active_stage_name = stage_rows[s_idx + 1]["name"]
            else:
                active_stage_num = s_num
                active_stage_name = row["name"]
        elif row["has_elements"]:
            # Stage has elements in progress
            row["status"] = "in-progress"
            active_stage_num = s_num
            active_stage_name = row["name"]
            break
        else:
            # Stage has no elements; it is pending
            row["status"] = "pending"
            row["complete"] = False
            active_stage_num = s_num
            active_stage_name = row["name"]
            break

    # Mark remaining stages after active as pending
    for row in stage_rows:
        if row["stage"] > active_stage_num:
            row["status"] = "pending"
            row["complete"] = False
        elif row["stage"] < active_stage_num:
            row["status"] = "completed"
            row["complete"] = True

    return {
        "stages": stage_rows,
        "active_stage": active_stage_num,
        "active_stage_name": active_stage_name,
        "stages_completed": completed_count,
        "stages_total": len(stage_rows)
    }


def cumulative_stages(rows: list, profile: dict) -> list:
    """Stable per-stage ledger with monotonic progress tracking across captures."""
    stages_def = profile.get("stages") or []
    out = []
    stage_ledger: dict[int, dict] = {}

    for r in rows:
        stg_breakdown = r.get("stage_breakdown") or {}
        stg_list = stg_breakdown.get("stages") or []
        visible_map = {int(s["stage"]): s for s in stg_list}
        date = r.get("date") or ""

        for s_num, snap in visible_map.items():
            prev = stage_ledger.get(s_num)
            current_n = int(snap.get("n", 0) or 0)
            if prev is None:
                stage_ledger[s_num] = {
                    "stage": s_num,
                    "id": snap["id"],
                    "name": snap["name"],
                    "n": current_n,
                    "by_class": dict(snap.get("by_class", {})),
                    "complete": bool(snap.get("complete")),
                    "status": snap.get("status", "pending"),
                    "first_seen": date,
                    "last_seen": date,
                    "delta_n": current_n
                }
            else:
                delta_n = max(0, current_n - int(prev.get("n", 0)))
                prev["n"] = max(prev["n"], current_n)
                # merge by_class
                for c, count in (snap.get("by_class") or {}).items():
                    prev["by_class"][c] = max(prev["by_class"].get(c, 0), count)
                prev["complete"] = prev["complete"] or bool(snap.get("complete"))
                if snap.get("status") in ("completed", "in-progress"):
                    prev["status"] = snap["status"]
                prev["last_seen"] = date or prev.get("last_seen", "")
                prev["delta_n"] = delta_n

        active_stg = stg_breakdown.get("active_stage") or 1
        active_stg_name = stg_breakdown.get("active_stage_name") or ""
        snapshots = [dict(v) for v in sorted(stage_ledger.values(), key=lambda v: v["stage"])]
        cum_total = sum(v["n"] for v in stage_ledger.values())
        active_delta_n = int((stage_ledger.get(active_stg) or {}).get("delta_n", 0))

        cum_record = {
            "cumulative_total": cum_total,
            "stages_completed": sum(1 for v in stage_ledger.values() if v.get("status") == "completed"),
            "stages_total": len(stages_def),
            "active_stage": active_stg,
            "active_stage_name": active_stg_name,
            "active_stage_delta_n": active_delta_n,
            "active_stage_new": active_delta_n,
            "stages": snapshots
        }
        r["cumulative"] = cum_record
        r["stage_progress"] = snapshots
        out.append(cum_record)

    previous = None
    for cumulative in out:
        cumulative["delta_cumulative"] = (None if previous is None else
                                         cumulative["cumulative_total"] -
                                         previous["cumulative_total"])
        previous = cumulative
    return out


def evaluate_metro_milestones(rows: list, profile: dict, best_observed: dict | None = None, unique_counts: dict | None = None) -> dict:
    """Evaluate purely visual, finish-centric milestones for Metro construction without planned quantities.

    Milestones track completion ('All _ Finished') rather than beginning to handle
    overlapping and out-of-order workflows (e.g. girders placed while later piers
    are still rising). Uses camera-telemetry deduplicated unique counts to prevent
    double-counting across multi-view drone survey passes.
    """
    if not rows:
        return {
            "site_type": "metro",
            "active_macro_id": "earthwork",
            "active_macro_name": "Earthwork",
            "overall_progress_pct": 0,
            "macro_milestones": []
        }

    macro_defs = profile.get("macro_milestones") or [
        {
            "order": 1, "id": "earthwork", "name": "Earthwork",
            "subtitle": "Site Prep & Foundations", "closing_label": "All Earthwork Finished", "weight": 25,
            "micro_milestones": [
                {"id": "earthwork_activity", "name": "Earthwork & Site Prep", "type": "inception"},
                {"id": "piling_drilling", "name": "Piling Drill Active", "type": "proxy"},
                {"id": "all_earthwork_finished", "name": "All Earthwork Finished", "type": "finish_gate"}
            ]
        },
        {
            "order": 2, "id": "substructure", "name": "Substructure",
            "subtitle": "Piles, Piers & Pier Caps", "closing_label": "Substructure Finished", "weight": 35,
            "micro_milestones": [
                {"id": "first_pile_cap", "name": "First Pile Cap Placed", "type": "inception"},
                {"id": "all_pile_caps_finished", "name": "All Pile Caps Finished", "type": "finish_gate"},
                {"id": "first_pier", "name": "First Pier Placed", "type": "inception"},
                {"id": "all_piers_finished", "name": "All Piers Finished", "type": "finish_gate"},
                {"id": "first_pier_cap", "name": "First Pier Cap Placed", "type": "inception"},
                {"id": "all_pier_caps_finished", "name": "All Pier Caps Finished", "type": "finish_gate"},
                {"id": "all_substructure_finished", "name": "Substructure Finished", "type": "macro_gate"}
            ]
        },
        {
            "order": 3, "id": "superstructure", "name": "Superstructure",
            "subtitle": "Viaduct Girder Erection", "closing_label": "Superstructure Finished", "weight": 25,
            "micro_milestones": [
                {"id": "first_girder", "name": "First Girder Placed", "type": "inception"},
                {"id": "girder_erection_ongoing", "name": "Girder Erection Ongoing", "type": "progress"},
                {"id": "all_girders_finished", "name": "All Girders Finished", "type": "macro_gate"}
            ]
        },
        {
            "order": 4, "id": "rail_deck", "name": "Rail & Deck",
            "subtitle": "Track Plinth & Rail Work", "closing_label": "All Rail Work Finished", "weight": 15,
            "micro_milestones": [
                {"id": "deck_slab_cast", "name": "Viaduct Deck Slab Cast", "type": "inception"},
                {"id": "all_rail_finished", "name": "All Rail Work Finished", "type": "macro_gate"}
            ]
        }
    ]

    running_counts = {
        "pile_cap": 0, "pier": 0, "pier_cap": 0, "girder": 0, "deck_track": 0,
        "piling_rig": 0, "earthwork": 0
    }
    first_seen_date: dict[str, str] = {}

    def _eval_state(counts: dict[str, int], dates: dict[str, str], is_final: bool = False) -> dict:
        c_pc = counts["pile_cap"]
        c_pier = counts["pier"]
        c_pcap = counts["pier_cap"]
        c_girder = counts["girder"]
        c_deck = counts["deck_track"]
        c_rig = counts["piling_rig"]
        c_earth = counts["earthwork"]

        # 1. Earthwork & Piling Foundation
        m_earth_act = bool(c_earth > 0 or c_rig > 0 or c_pc > 0 or c_pier > 0 or c_girder > 0 or c_deck > 0)
        m_piling_act = bool(c_rig > 0 or c_pc > 0 or (c_pier > 0 and c_pc > 0))
        # Earthwork is finished once foundation pile caps are cast and columns rise
        m_earth_done = bool((c_pc >= 2 and (c_pier >= 1 or c_girder >= 1)) or c_pier >= 2)

        # 2. Substructure (Piles, Pier Columns, and Pier Caps/Crossheads)
        m_first_pc = bool(c_pc >= 1)
        m_all_pc_done = bool(c_pc >= 2 and (c_pier >= 1 or c_pcap >= 1))
        m_first_pier = bool(c_pier >= 1)
        m_all_piers_done = bool(c_pier >= 2 and (c_pcap >= 1 or c_girder >= 1))
        m_first_pcap = bool(c_pcap >= 1)
        # All pier caps done requires piers to be capped across the alignment
        m_all_pcaps_done = bool(c_pcap >= max(2, int(c_pier * 0.70)) if c_pier >= 2 else c_pcap >= 1)
        # Substructure completion requires established piers with cured caps
        m_substruct_done = bool(c_pier >= 2 and m_all_pcaps_done and (m_all_piers_done or c_girder >= 2))

        # 3. Superstructure (Viaduct Girder Spans Erection)
        m_first_girder = bool(c_girder >= 1)
        m_girder_ongoing = bool(c_girder >= 2)
        # Superstructure completion requires substructure base and girders bridging the capped piers
        m_all_girders_done = bool(m_substruct_done and c_girder >= max(4, int(c_pcap * 0.75)))

        # 4. Rail & Deck (Track Plinth, Deck Slab)
        m_first_deck = bool(c_deck >= 1)
        # Rail & Deck completion requires superstructure spans to be closed and deck/rail continuously cast
        m_all_rail_done = bool(m_all_girders_done and c_deck >= max(4, int(c_girder * 0.80)))

        micro_states = {
            "earthwork_activity": {
                "achieved": m_earth_act, "date": dates.get("earthwork_activity", ""),
                "status": "completed" if m_earth_act else "pending",
                "evidence": "Ground clearing and excavation footprint verified" if m_earth_act else "Pending excavation detection"
            },
            "piling_drilling": {
                "achieved": m_piling_act, "date": dates.get("piling_drilling", ""),
                "status": "completed" if m_piling_act else "pending",
                "evidence": ("Piling activity confirmed via cast pile cap footings" if c_pc > 0 else "Piling drilling active on site") if m_piling_act else "Pending piling drill detection"
            },
            "all_earthwork_finished": {
                "achieved": m_earth_done, "date": dates.get("all_earthwork_finished", ""),
                "status": "completed" if m_earth_done else ("in-progress" if m_earth_act else "pending"),
                "evidence": "Excavation sealed by cast foundation caps and rising piers" if m_earth_done else "Earthwork ongoing"
            },
            "first_pile_cap": {
                "achieved": m_first_pc, "date": dates.get("first_pile_cap", ""),
                "status": "completed" if m_first_pc else "pending",
                "evidence": f"{c_pc} pile caps confirmed on site" if m_first_pc else "Pending foundation detection"
            },
            "all_pile_caps_finished": {
                "achieved": m_all_pc_done, "date": dates.get("all_pile_caps_finished", ""),
                "status": "completed" if m_all_pc_done else ("in-progress" if m_first_pc else "pending"),
                "evidence": "All pile caps cast; pier columns rising above footings" if m_all_pc_done else f"{c_pc} pile caps active"
            },
            "first_pier": {
                "achieved": m_first_pier, "date": dates.get("first_pier", ""),
                "status": "completed" if m_first_pier else "pending",
                "evidence": f"{c_pier} viaduct piers confirmed erected" if m_first_pier else "Pending pier detection"
            },
            "all_piers_finished": {
                "achieved": m_all_piers_done, "date": dates.get("all_piers_finished", ""),
                "status": "completed" if m_all_piers_done else ("in-progress" if m_first_pier else "pending"),
                "evidence": "All pier shafts cast and capped; bearing pedestals engaged" if m_all_piers_done else f"{c_pier} piers standing"
            },
            "first_pier_cap": {
                "achieved": m_first_pcap, "date": dates.get("first_pier_cap", ""),
                "status": "completed" if m_first_pcap else "pending",
                "evidence": f"{c_pcap} pier caps confirmed" if m_first_pcap else "Pending pier cap detection"
            },
            "all_pier_caps_finished": {
                "achieved": m_all_pcaps_done, "date": dates.get("all_pier_caps_finished", ""),
                "status": "completed" if m_all_pcaps_done else ("in-progress" if m_first_pcap else "pending"),
                "evidence": "All pier caps cast and cured; viaduct girders bearing onto crossheads" if m_all_pcaps_done else f"{c_pcap} pier caps standing"
            },
            "all_substructure_finished": {
                "achieved": m_substruct_done, "date": dates.get("all_substructure_finished", ""),
                "status": "completed" if m_substruct_done else ("in-progress" if (m_first_pc or m_first_pier or m_first_pcap) else "pending"),
                "evidence": "All foundations, piers, and pier caps completed across corridor" if m_substruct_done else "Substructure in-progress"
            },
            "first_girder": {
                "achieved": m_first_girder, "date": dates.get("first_girder", ""),
                "status": "completed" if m_first_girder else "pending",
                "evidence": f"{c_girder} precast girder spans placed" if m_first_girder else "Pending girder placement"
            },
            "girder_erection_ongoing": {
                "achieved": m_girder_ongoing, "date": dates.get("girder_erection_ongoing", ""),
                "status": "completed" if m_all_girders_done else ("in-progress" if m_first_girder else "pending"),
                "evidence": f"{c_girder} girder spans actively launched across corridor" if m_first_girder else "Pending girder launch"
            },
            "all_girders_finished": {
                "achieved": m_all_girders_done, "date": dates.get("all_girders_finished", ""),
                "status": "completed" if m_all_girders_done else ("in-progress" if m_first_girder else "pending"),
                "evidence": "Continuous girder spans bridging all piers; deck casting atop" if m_all_girders_done else f"{c_girder} girders placed"
            },
            "deck_slab_cast": {
                "achieved": m_first_deck, "date": dates.get("deck_slab_cast", ""),
                "status": "completed" if m_first_deck else "pending",
                "evidence": f"{c_deck} deck slab & track plinth sections cast" if m_first_deck else "Pending deck slab detection"
            },
            "all_rail_finished": {
                "achieved": m_all_rail_done, "date": dates.get("all_rail_finished", ""),
                "status": "completed" if m_all_rail_done else ("in-progress" if m_first_deck else "pending"),
                "evidence": f"Viaduct deck slab & track plinth ({c_deck} sections) cast across corridor" if m_all_rail_done else ("Deck plinth installation active" if m_first_deck else "Rail installation upcoming")
            }
        }

        macro_result = []
        overall_pct = 0.0

        for m_def in macro_defs:
            m_id = m_def["id"]
            m_order = m_def["order"]
            m_weight = float(m_def.get("weight", 25))
            m_micros_def = m_def.get("micro_milestones", [])

            resolved_micros = []
            micro_achieved_count = 0
            for mi in m_micros_def:
                mi_id = mi["id"]
                state = micro_states.get(mi_id, {"achieved": False, "status": "pending", "evidence": ""})
                if state["achieved"]:
                    micro_achieved_count += 1
                resolved_micros.append({
                    "id": mi_id,
                    "name": mi["name"],
                    "type": mi.get("type", "step"),
                    "status": state["status"],
                    "achieved": state["achieved"],
                    "date": state.get("date") or "",
                    "evidence": state.get("evidence") or ""
                })

            if m_id == "earthwork":
                m_status = "completed" if m_earth_done else ("in-progress" if m_earth_act else "pending")
            elif m_id == "substructure":
                m_status = "completed" if m_substruct_done else ("in-progress" if (m_first_pc or m_first_pier or m_first_pcap) else "pending")
            elif m_id == "superstructure":
                m_status = "completed" if m_all_girders_done else ("in-progress" if m_first_girder else "pending")
            elif m_id == "rail_deck":
                m_status = "completed" if m_all_rail_done else ("in-progress" if m_first_deck else "pending")
            else:
                m_status = "pending"

            if m_status == "completed":
                m_pct = 100
                overall_pct += m_weight
            elif m_status == "in-progress":
                ratio = micro_achieved_count / max(1, len(m_micros_def))
                m_pct = max(25, min(95, int(ratio * 100)))
                overall_pct += (m_weight * (m_pct / 100.0))
            else:
                m_pct = 0

            macro_result.append({
                "order": m_order,
                "id": m_id,
                "name": m_def["name"],
                "subtitle": m_def.get("subtitle", ""),
                "closing_label": m_def.get("closing_label", f"All {m_def['name']} Finished"),
                "status": m_status,
                "complete": (m_status == "completed"),
                "pct": m_pct,
                "micro_milestones": resolved_micros
            })

        active_macro_id = "earthwork"
        active_macro_name = "Earthwork"
        for mr in macro_result:
            if mr["status"] == "in-progress":
                active_macro_id = mr["id"]
                active_macro_name = mr["name"]
                break
        else:
            for mr in macro_result:
                if mr["status"] == "pending":
                    active_macro_id = mr["id"]
                    active_macro_name = mr["name"]
                    break
            else:
                if macro_result:
                    active_macro_id = macro_result[-1]["id"]
                    active_macro_name = macro_result[-1]["name"]

        return {
            "site_type": "metro",
            "active_macro_id": active_macro_id,
            "active_macro_name": active_macro_name,
            "overall_progress_pct": min(100, int(round(overall_pct))),
            "macro_milestones": macro_result,
            "observed_counts": dict(counts)
        }

    for r in rows:
        c_date = r.get("date") or ""
        by_c = r.get("by_class") or {}
        for k in running_counts:
            n_curr = int(by_c.get(k, 0) or (r.get('by_group_unconfirmed') or {}).get(k, 0) or 0)
            if n_curr > 0:
                if running_counts[k] == 0 and c_date:
                    first_seen_date[k] = c_date
                running_counts[k] = max(running_counts[k], n_curr)

        if running_counts["pile_cap"] > 0 and "first_pile_cap" not in first_seen_date and c_date:
            first_seen_date["first_pile_cap"] = c_date
        if running_counts["pier"] > 0 and "first_pier" not in first_seen_date and c_date:
            first_seen_date["first_pier"] = c_date
        if running_counts["pier_cap"] > 0 and "first_pier_cap" not in first_seen_date and c_date:
            first_seen_date["first_pier_cap"] = c_date
        if running_counts["girder"] > 0 and "first_girder" not in first_seen_date and c_date:
            first_seen_date["first_girder"] = c_date
        if running_counts["deck_track"] > 0 and "deck_slab_cast" not in first_seen_date and c_date:
            first_seen_date["deck_slab_cast"] = c_date

        snap = _eval_state(running_counts, first_seen_date, is_final=False)
        r["metro_milestones"] = snap

    if unique_counts:
        for k in running_counts:
            if k in unique_counts:
                running_counts[k] = int(unique_counts[k] or 0)
    elif best_observed:
        for k in running_counts:
            running_counts[k] = max(running_counts[k], int(best_observed.get(k, 0) or 0))

    final_state = _eval_state(running_counts, first_seen_date, is_final=True)
    return final_state


def evaluate_stage_milestones(rows: list, profile: dict, best_observed: dict | None = None, unique_counts: dict | None = None) -> dict:
    """Evaluate sequential finish-centric milestones dynamically for ANY domain or custom profile.
    
    Supports car assembly, airport runway, highway, bridge, and user-defined sites.
    Tracks progression through sequential physical stages:
      - Stage inception: element first seen
      - Stage progress: multiple elements detected
      - Finish gate: subsequent stage element appears (physical precedence)
    """
    if not rows and not unique_counts and not best_observed:
        return {
            "site_type": profile.get("id", "custom"),
            "site_type_name": profile.get("name", "Custom Site"),
            "active_macro_id": "",
            "active_macro_name": "",
            "overall_progress_pct": 0,
            "macro_milestones": []
        }

    stages_def = list(profile.get("stages") or [])
    macro_defs = list(profile.get("macro_milestones") or [])
    taxonomy = list(profile.get("taxonomy") or [])

    # If macro_milestones is empty, construct it from stages_def or taxonomy
    if not macro_defs:
        if stages_def:
            n_stg = len(stages_def)
            d_weight = round(100.0 / max(1, n_stg), 1)
            for idx, s in enumerate(stages_def, 1):
                s_id = s.get("id") or f"stage_{idx}"
                s_name = s.get("name") or f"Stage {idx}"
                macro_defs.append({
                    "order": idx,
                    "id": s_id,
                    "name": s_name,
                    "subtitle": f"{s_name} Phase",
                    "closing_label": f"{s_name} Completed",
                    "weight": d_weight,
                    "micro_milestones": [
                        {"id": f"{s_id}_start", "name": f"{s_name} Active", "type": "inception"},
                        {"id": f"{s_id}_done", "name": f"{s_name} Finished", "type": "finish_gate" if idx < n_stg else "macro_gate"}
                    ]
                })
        elif taxonomy:
            n_tax = len(taxonomy)
            d_weight = round(100.0 / max(1, n_tax), 1)
            for idx, t in enumerate(taxonomy, 1):
                t_name = t.get("name") or f"item_{idx}"
                label = t_name.replace("_", " ").title()
                macro_defs.append({
                    "order": idx,
                    "id": t_name,
                    "name": label,
                    "subtitle": f"{label} Phase",
                    "closing_label": f"{label} Completed",
                    "weight": d_weight,
                    "micro_milestones": [
                        {"id": f"{t_name}_start", "name": f"{label} Active", "type": "inception"},
                        {"id": f"{t_name}_done", "name": f"{label} Finished", "type": "finish_gate" if idx < n_tax else "macro_gate"}
                    ]
                })

    if not macro_defs:
        return {
            "site_type": profile.get("id", "custom"),
            "site_type_name": profile.get("name", "Custom Site"),
            "active_macro_id": "",
            "active_macro_name": "",
            "overall_progress_pct": 0,
            "macro_milestones": []
        }

    # Aggregate counts across all captures / dedup
    counts: dict[str, int] = {}
    if unique_counts:
        for k, v in unique_counts.items():
            counts[k] = int(v or 0)
    if best_observed:
        for k, v in best_observed.items():
            counts[k] = max(counts.get(k, 0), int(v or 0))
    for r in rows:
        for k, v in (r.get("by_class") or {}).items():
            counts[k] = max(counts.get(k, 0), int(v or 0))

    # Dates when milestones or classes were first observed
    first_seen_date: dict[str, str] = {}
    for r in sorted(rows, key=lambda x: (x.get("date") or "", x.get("metadata", {}).get("date_taken") or "")):
        d_str = r.get("date") or r.get("metadata", {}).get("date_taken") or ""
        for k, v in (r.get("by_class") or {}).items():
            if int(v or 0) > 0 and k not in first_seen_date:
                first_seen_date[k] = d_str

    # Map each macro milestone to its constituent classes
    macro_classes_map: dict[str, list[str]] = {}
    for m in macro_defs:
        m_id = m.get("id", "")
        m_classes = []
        for s in stages_def:
            if s.get("id") == m_id or str(s.get("stage")) == str(m.get("order")):
                m_classes.extend(s.get("classes", []))
        if not m_classes:
            for t in taxonomy:
                if t.get("group") == m_id or t.get("name") == m_id:
                    m_classes.append(t.get("name"))
        if not m_classes:
            m_classes = [m_id]
        macro_classes_map[m_id] = list(set(m_classes))

    sorted_macros = sorted(macro_defs, key=lambda x: x.get("order", 0))
    n_macros = len(sorted_macros)

    macro_counts = []
    for m in sorted_macros:
        cls_list = macro_classes_map.get(m["id"], [m["id"]])
        c_val = sum(counts.get(c, 0) for c in cls_list)
        macro_counts.append(c_val)

    macro_result = []
    overall_pct = 0.0

    for i, m in enumerate(sorted_macros):
        m_id = m["id"]
        m_name = m["name"]
        m_order = m.get("order", i + 1)
        m_weight = float(m.get("weight", round(100.0 / n_macros, 1)))
        m_micros_def = m.get("micro_milestones", [])
        
        c_curr = macro_counts[i]
        c_subsequent = sum(macro_counts[j] for j in range(i + 1, n_macros))

        has_inception = (c_curr >= 1)
        has_progress = (c_curr >= 2)
        is_last = (i == n_macros - 1)
        if is_last:
            has_finish_gate = (c_curr >= 1)
        else:
            has_finish_gate = (c_subsequent >= 1)

        if has_finish_gate:
            m_status = "completed"
            m_pct = 100
        elif has_inception:
            m_status = "in-progress"
            m_pct = 75 if has_progress else 45
        else:
            m_status = "pending"
            m_pct = 0

        overall_pct += (m_weight * (m_pct / 100.0))

        resolved_micros = []
        for mi in m_micros_def:
            mi_id = mi["id"]
            mi_type = mi.get("type", "inception")
            if mi_type == "inception":
                achieved = has_inception or has_finish_gate
                status = "completed" if achieved else "pending"
                ev = f"{c_curr} {m_name} element(s) verified on site" if achieved else f"Pending {m_name} detection"
            elif mi_type == "progress":
                achieved = has_progress or has_finish_gate
                status = "completed" if achieved else ("in-progress" if has_inception else "pending")
                ev = f"{c_curr} {m_name} elements actively advancing" if achieved else f"Pending {m_name} progress"
            else:
                achieved = has_finish_gate
                status = "completed" if achieved else ("in-progress" if has_inception else "pending")
                ev = f"{m_name} completed; subsequent stage active" if achieved else (f"{m_name} active ({c_curr} detected)" if has_inception else f"Upcoming {m_name}")

            resolved_micros.append({
                "id": mi_id,
                "name": mi["name"],
                "type": mi_type,
                "status": status,
                "achieved": achieved,
                "date": first_seen_date.get(m_id, ""),
                "evidence": ev
            })

        macro_result.append({
            "order": m_order,
            "id": m_id,
            "name": m_name,
            "subtitle": m.get("subtitle", f"{m_name} Phase"),
            "closing_label": m.get("closing_label", f"{m_name} Finished"),
            "status": m_status,
            "complete": (m_status == "completed"),
            "pct": m_pct,
            "micro_milestones": resolved_micros
        })

    active_macro_id = sorted_macros[0]["id"]
    active_macro_name = sorted_macros[0]["name"]
    for mr in macro_result:
        if mr["status"] == "in-progress":
            active_macro_id = mr["id"]
            active_macro_name = mr["name"]
            break
    else:
        for mr in macro_result:
            if mr["status"] == "pending":
                active_macro_id = mr["id"]
                active_macro_name = mr["name"]
                break
        else:
            if macro_result:
                active_macro_id = macro_result[-1]["id"]
                active_macro_name = macro_result[-1]["name"]

    res = {
        "site_type": profile.get("id", "custom"),
        "site_type_name": profile.get("name", "Custom Site"),
        "active_macro_id": active_macro_id,
        "active_macro_name": active_macro_name,
        "overall_progress_pct": min(100, int(round(overall_pct))),
        "macro_milestones": macro_result,
        "observed_counts": dict(counts)
    }

    for r in rows:
        r["metro_milestones"] = res
        r["milestones"] = res

    return res


def evaluate_project_milestones(rows: list, profile: dict, best_observed: dict | None = None, unique_counts: dict | None = None) -> dict:
    """Unified dispatcher: evaluates domain-specific viaduct rules for metro with standard classes,
    or dynamic stage gates for any other domain (car, airport, rail, road, bridge, custom)."""
    p_id = str(profile.get("id") or "").lower()
    if p_id == "metro":
        check_counts = dict(unique_counts or {})
        if best_observed:
            check_counts.update(best_observed)
        for r in rows:
            for k, v in (r.get("by_class") or {}).items():
                if int(v or 0) > 0:
                    check_counts[k] = v
        if any(c in check_counts for c in ("pier", "pile_cap", "pier_cap", "girder", "deck_track")):
            return evaluate_metro_milestones(rows, profile, best_observed, unique_counts)
    return evaluate_stage_milestones(rows, profile, best_observed, unique_counts)


def _floor_supported(floor: dict) -> bool:
    """True when a band is a credible construction/work floor.

    A single high detection is not enough to create a new floor.  The camera
    often includes one distant column or a roof fragment above the active
    work.  Require either a real structural group or a slab supported by a
    column/wall; this keeps completed lower decks while rejecting isolated
    background bands.
    """
    cols = int(floor.get("columns", 0) or 0)
    walls = int(floor.get("walls", 0) or 0)
    slabs = int(floor.get("slabs", 0) or 0)
    return cols >= 2 or walls >= 2 or (slabs >= 1 and (cols >= 1 or walls >= 1))


def _supported_local_floor(floors: list) -> int | None:
    """Highest credible relative work band, or None when none is credible."""
    supported = [int(f.get("floor", 0)) for f in floors if _floor_supported(f)]
    return max(supported, default=None)


def _anchor_corroborated(floors: list, anchor: int) -> bool:
    """True only when geometry backs the floor number the anchor names.

    The anchor (VLM/manual storey reading) may only claim a floor number that
    is itself a credible band in this frame: the highest supported band must
    sit at exactly that floor.  Anything else (the model said "2" but only a
    ground-level band is credible, or no band is) is not corroborated and must
    not re-anchor or re-shift the stack.
    """
    geo_top = _supported_local_floor(floors)
    return isinstance(geo_top, int) and geo_top == int(anchor)


def assign_floor_sequence(rows: list) -> None:
    """Assign stable active floors over the chronological capture sequence.

    The detector's vertical bands are camera-relative, not absolute floors.
    Keep the previously selected work band while a camera moves.  Advance
    only when a higher band has credible structural evidence.  If a later
    frame contains only an isolated high detection, retain the prior active
    band instead of inventing a floor from that detection.

    A VLM/manual absolute reading (storey_info.index) is only authoritative
    when geometry corroborates it: the highest supported band must sit at the
    same floor.  An uncorroborated numeric read is recorded as vlm-advisory
    and the sticky geometry below decides the active band, so a stray "2nd
    floor" on every frame cannot re-anchor the whole stack.  A symbolic VLM
    reading (storey_info.symbol, e.g. "top") never numbers the stack: the
    sticky geometry rules below still pick the band, and the anchor source is
    recorded as vlm-&lt;symbol&gt; so the evidence stays traceable.

    An anchor LABELS the active floor; it never certifies slabs.  A floor is
    ``complete`` only when a deck on it was actually seen (the floor_breakdown
    evidence), never from ``floor < anchor`` arithmetic.  The anchor branch
    applies the same eligibility gate as the geometry branch, so an isolated
    background band cannot enter the floor roster.
    """
    previous_local = None
    active_floor = None
    for r in rows:
        floors = list(r.get("floors") or [])
        if not floors:
            r.update(active_floor=active_floor, floor_transition=False,
                     floor_anchor_source="none")
            continue

        # A manual/VLM absolute anchor (storey_info.index) is only trusted
        # when geometry corroborates it: the highest *supported* band must sit
        # at the same floor the model/entry named.  Without corroboration a
        # stray numeric read re-anchored the whole stack on every frame (the
        # audit's stuck-active-floor symptom).  An uncorroborated index is
        # recorded as vlm-advisory and the sticky geometry below decides.
        info = r.get("storey_info") or {}
        anchor = info.get("index") if isinstance(info, dict) else None
        sym = info.get("symbol") if isinstance(info, dict) else None
        if isinstance(anchor, int) and not _anchor_corroborated(floors, anchor):
            r["floor_anchor_source"] = "vlm-advisory"
            anchor = None
        if isinstance(anchor, int):
            active_floor = int(anchor)
            r["floor_anchor_source"] = info.get("source") or "anchor"
            kept = []
            for f in floors:
                shift = int(f.get("index_shift", 0) or 0)
                f["local_floor"] = int(f.get("floor", 0)) - shift
                # The anchor only labels the floor being worked; it never
                # marks a floor complete by number.  complete stays exactly as
                # floor_breakdown measured it (a deck was seen), and an
                # unsupported band is not a floor at all.
                f["complete"] = bool(f.get("complete"))
                if not _floor_supported(f) and int(f.get("slabs", 0) or 0) == 0:
                    continue
                if int(f["floor"]) >= 0:  # a band below ground is not a floor
                    kept.append(f)
            r.update(floors=kept, active_floor=active_floor,
                     floor_transition=False)
            previous_local = max(
                (int(f.get("local_floor", 0)) for f in kept),
                default=previous_local,
            )
            continue

        local_active = _supported_local_floor(floors)
        if local_active is None:
            # No credible band in this frame: this is usually a crop or an
            # isolated background detection.  Keep the last known work band
            # and discard only unsupported bands above it.
            if previous_local is None:
                r.update(active_floor=None, floor_transition=False,
                         floor_anchor_source=r.get("floor_anchor_source")
                         or (f"vlm-{sym}" if sym else "geometry"))
                continue
            local_active = previous_local
            transition = False
        else:
            transition = previous_local is not None and local_active > previous_local
        if sym:
            # A symbolic VLM reading ("top floor") is real but is not a floor
            # number, so it must never move the sequence.  Only an absolute
            # anchor (or a manual storey) advances the active floor; the
            # sticky geometry below still picks which band is the work band.
            transition = False

        if active_floor is None:
            active_floor = local_active
        elif transition:
            active_floor += local_active - previous_local

        shift = active_floor - local_active
        kept = []
        for f in floors:
            local = int(f.get("floor", 0))
            # Do not let an isolated higher band become a new floor.  Keep
            # lower bands only when they are credible or contain a deck.
            if local > local_active:
                continue
            if not _floor_supported(f) and int(f.get("slabs", 0) or 0) == 0:
                continue
            f["local_floor"] = local
            f["floor"] = local + shift
            f["index_shift"] = shift
            # Same rule as the anchor branch: only deck evidence completes a
            # floor; the sequence position alone never does.
            f["complete"] = bool(f.get("complete"))
            if f["floor"] >= 0:  # a band below ground is not a floor
                kept.append(f)

        r.update(floors=kept, active_floor=active_floor,
                 floor_transition=bool(transition),
                 floor_anchor_source=r.get("floor_anchor_source")
                 or (f"vlm-{sym}" if sym else "geometry"))
        previous_local = local_active



def cumulative_floors(rows: list) -> list:
    """Stable per-floor ledger with positive same-floor additions."""
    ledger: dict = {}
    out: list = []
    keys = ("columns", "walls", "slabs", "n")
    for r in rows:
        visible = {int(f["floor"]): f for f in (r.get("floors") or [])}
        date = r.get("date") or ""
        changes = []
        for floor_no, snap in sorted(visible.items()):
            current = {"floor": floor_no,
                       "columns": int(snap.get("columns", 0) or 0),
                       "walls": int(snap.get("walls", 0) or 0),
                       "slabs": int(snap.get("slabs", 0) or 0),
                       "n": int(snap.get("n", 0) or 0),
                       "has_deck": bool(snap.get("has_deck")),
                       "complete": bool(snap.get("complete")),
                       "visible_now": True, "first_seen": date,
                       "last_seen": date}
            previous = ledger.get(floor_no)
            delta = {k: max(0, current[k] - int((previous or {}).get(k, 0) or 0))
                     for k in keys}
            if previous is None:
                kept = dict(current)
            else:
                kept = dict(previous)
                for k in keys:
                    kept[k] = max(int(previous.get(k, 0) or 0), current[k])
                kept["has_deck"] = bool(previous.get("has_deck")) or current["has_deck"]
                kept["complete"] = bool(previous.get("complete")) or current["complete"]
                kept["last_seen"] = date or kept.get("last_seen", "")
            kept["visible_now"] = True
            kept.update(delta_columns=delta["columns"], delta_walls=delta["walls"],
                        delta_slabs=delta["slabs"], delta_n=delta["n"])
            ledger[floor_no] = kept
            changes.append(dict(kept))
        for floor_no, previous in ledger.items():
            if floor_no not in visible:
                previous["visible_now"] = False
                previous.update(delta_columns=0, delta_walls=0,
                                delta_slabs=0, delta_n=0)

        active = r.get("active_floor")
        if not isinstance(active, int):
            active = max(ledger) if ledger else 0
        active_row = visible.get(active) or ledger.get(active) or {}
        active_ledger = ledger.get(active) or {}
        active_delta = {k: int(active_ledger.get("delta_" + k, 0) or 0)
                        for k in keys}
        cols = sum(int(v.get("columns", 0) or 0) for v in ledger.values())
        walls = sum(int(v.get("walls", 0) or 0) for v in ledger.values())
        slabs = sum(int(v.get("slabs", 0) or 0) for v in ledger.values())
        snapshots = [dict(v) for v in sorted(ledger.values(), key=lambda v: v["floor"])]
        cumulative = {
            "cumulative_columns": cols, "cumulative_walls": walls,
            "cumulative_slabs": slabs, "cumulative_total": cols + walls + slabs,
            "floors_completed": sum(1 for v in ledger.values() if v.get("complete")),
            # Floors the sequence has actual observations for.  The old
            # "highest floor number + 1" counted floors nobody saw (plus a
            # phantom ground floor) whenever an anchor numbered the stack.
            "floors_seen": len(ledger),
            "rising_floor": int(active), "active_floor": int(active),
            "rising_complete": bool(active_row.get("complete")),
            "active_floor_delta": active_delta,
            "active_floor_new": sum(active_delta[k] for k in ("columns", "walls", "slabs")),
            "rising": {k: int(active_ledger.get(k, 0) or 0)
                       for k in ("columns", "walls", "slabs", "n")},
            "floors": snapshots, "floor_changes": changes,
        }
        r["floor_progress"] = snapshots
        r["rising_floor"] = {"floor": int(active), **cumulative["rising"]}
        r["cumulative"] = cumulative
        out.append(cumulative)
    previous = None
    for cumulative in out:
        cumulative["delta_cumulative"] = (None if previous is None else
                                         cumulative["cumulative_total"] -
                                         previous["cumulative_total"])
        previous = cumulative
    return out



def coverage(area_px: float, width: float, height: float) -> float:
    area_img = max(1.0, float(width) * float(height))
    return min(1.0, max(0.0, float(area_px) / area_img))


def map_group(cls_name: str, labels: dict) -> str:
    hit = (labels.get("mapping") or {}).get(str(cls_name).lower())
    if hit:
        return hit
    if str(cls_name).lower() in (labels.get("groups") or {}):
        return str(cls_name).lower()
    return str(cls_name)


def relative_pct(count: float, best: float) -> float:
    return round(100.0 * min(1.0, count / best), 1) if best > 0 else 0.0


def plan_pct(count: float, expected: float):
    if not expected or expected <= 0:
        return None
    return round(100.0 * min(1.0, count / expected), 1)


# --------------------------------------------------------------------------- #
# Storey: which floor a photo frames
#
# storey_identify.py writes outputs/<stem>.storey.json - the VLM decides the
# floor, geometry (slab decks + bands) sanity-checks it.  Nothing here calls a
# model: this module stays stdlib-only and just reads the cached record, so
# the counter keeps working with Ollama and torch switched off.
# --------------------------------------------------------------------------- #

ORDINALS = ("Ground", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th",
            "9th", "10th", "11th", "12th")

STOREY_WORDS = (
    ("ground floor", 0), ("ground", 0), ("gf", 0),
    ("first", 1), ("1st", 1), ("second", 2), ("2nd", 2), ("third", 3),
    ("3rd", 3), ("fourth", 4), ("4th", 4), ("fifth", 5), ("5th", 5),
    ("sixth", 6), ("6th", 6), ("seventh", 7), ("7th", 7), ("eighth", 8),
    ("8th", 8), ("ninth", 9), ("9th", 9), ("tenth", 10), ("10th", 10),
)


def ordinal_label(index: int) -> str:
    """0 -> "Ground", 1 -> "1st", 13 -> "13th" (display only)."""
    if 0 <= index < len(ORDINALS):
        return ORDINALS[index]
    return f"{index}th"


def parse_storey_index(value):
    """Manual captures.json "storey" -> 0-based floor index (ground = 0).

    Site speech counts the way people do: "3rd floor"/"level 3"/"F3" = two
    levels above ground = index 2, "ground"/"G"/"GF" = 0.  An explicit
    "index:2" is taken as the raw 0-based number.
    """
    s = str(value or "").strip().lower()
    if not s:
        return None
    if s.startswith("index:"):
        try:
            return int(s.split(":", 1)[1].strip())
        except ValueError:
            return None
    for word, idx in STOREY_WORDS:
        if word in s:
            return idx
    digits = "".join(ch for ch in s if ch.isdigit())
    if digits:
        return max(0, int(digits) - 1)
    return None


def load_storey(out_dir: Path, stem: str):
    """Cached site state / milestone record for one capture, or None when never computed."""
    rec = load_json(out_dir / f"{stem}.site_state.json", None)
    if isinstance(rec, dict):
        return rec
    rec = load_json(out_dir / f"{stem}.storey.json", None)
    return rec if isinstance(rec, dict) else None


def storey_anchor(rec: dict | None, manual):
    """Anchor for floor_breakdown: {"index", "symbol", "source", "label",
    "confidence"}.

    A manual captures.json "storey" always wins over the cached auto record.
    ``index`` is the floor the highest visible band sits on.  A VLM answer
    that is real but not absolute ("top floor" -> ``storey_symbol``) carries
    no index: the caller keeps the geometric floor numbers and the sticky
    sequence, and only records the evidence.
    """
    idx = parse_storey_index(manual)
    if idx is not None:
        return {"index": idx, "symbol": None, "source": "manual",
                "label": str(manual).strip(), "confidence": "high"}
    if not isinstance(rec, dict):
        return None
    idx = rec.get("storey_index")
    sym = rec.get("storey_symbol")
    if not isinstance(idx, int) and not sym:
        return None
    return {"index": idx if isinstance(idx, int) else None,
            "symbol": sym or None,
            "source": rec.get("source") or rec.get("provider") or "auto",
            "model": rec.get("model") or rec.get("provider") or "",
            "answer": rec.get("answer") or "",
            "label": (rec.get("storey_label")
                      or (ordinal_label(idx) if isinstance(idx, int) else "")),
            "confidence": rec.get("confidence") or "low"}


def aggregate_capture(rep: dict, labels: dict) -> dict:
    dets = normalize_detections(rep.get("detections", []) or [])
    w = float(rep.get("width") or 0)
    h = float(rep.get("height") or 0)
    by_class, by_group, areas_class = {}, {}, {}
    unconf_class, unconf_group = {}, {}
    centroids = []
    for d in dets:
        cls = det_class(d)
        grp = map_group(cls, labels)
        # Headline numbers count CONFIRMED detections only; weak/ambiguous
        # finds (tier "unconfirmed") are surfaced separately as review work.
        if det_tier(d) == "confirmed":
            by_class[cls] = by_class.get(cls, 0) + 1
            by_group[grp] = by_group.get(grp, 0) + 1
            a = float(det_view(d).get("area_px") or 0)
            areas_class[cls] = areas_class.get(cls, 0.0) + a
            c = det_centroid(d)
            if c is not None:
                centroids.append(c)
        else:
            unconf_class[cls] = unconf_class.get(cls, 0) + 1
            unconf_group[grp] = unconf_group.get(grp, 0) + 1
    decks = slab_deck_bands(dets, w, h, labels)
    n_levels, band_sizes, _band_of = levels_from_centroids(centroids, h, decks)
    area_by_group = {}
    for cls, a in areas_class.items():
        g = map_group(cls, labels)
        area_by_group[g] = area_by_group.get(g, 0.0) + a
    total_area = sum(areas_class.values())
    mean_score = round(statistics.fmean([det_score(d) for d in dets]), 4) if dets else 0.0
    n_unconf = sum(unconf_class.values())
    return {
        "n_detections": len(dets),
        "n_confirmed": len(dets) - n_unconf,
        "n_unconfirmed": n_unconf,
        "by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "by_group": dict(sorted(by_group.items(), key=lambda kv: -kv[1])),
        "by_group_unconfirmed": dict(sorted(unconf_group.items(), key=lambda kv: -kv[1])),
        "coverage_total": round(coverage(total_area, w, h), 4),
        "coverage_by_group": {k: round(coverage(v, w, h), 4) for k, v in area_by_group.items()},
        "levels": n_levels,
        "band_sizes": band_sizes,
        "slab_decks": decks,
        "mean_score": mean_score,
    }

def _orig_suffix(image_field: str) -> str:
    low = str(image_field).lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        if low.endswith(ext):
            return ext
    return ".jpg"


def orig_path(stem: str, suffix: str) -> str:
    """Original photo location for the LEGACY (root) layout only."""
    for d in ("uploads", "sample_images"):
        if (ROOT / d / f"{stem}{suffix}").exists():
            return f"../{d}/{stem}{suffix}"
    return f"../sample_images/{stem}{suffix}"


def main(project: Path | None = None) -> int:
    """Build the dashboard payload. No project arg = legacy root layout."""
    labels = load_json(ROOT / "config" / "class_labels.json", {})
    if project is not None:
        out_dir = project / "outputs"
        captures_meta = load_json(project / "captures.json", {})
        plan = load_json(project / "plan.json", {})
        meta = load_json(project / "project.json", {}) or {}
        proj_name = meta.get("name") or project.name
        data_path = project / "data.json"
        csv_path = project / "progress_counts.csv"
        uploads_dir = project / "uploads"
        url_base = f"/projects/{project.name}"
    else:
        out_dir = OUT_DIR
        captures_meta = load_json(ROOT / "config" / "captures.json", {})
        plan = load_json(ROOT / "config" / "plan.json", {})
        meta = {}
        proj_name = "construction-monitoring"
        data_path = UI_DIR / "data.json"
        csv_path = OUT_DIR / "progress_counts.csv"
        uploads_dir = ROOT / "uploads"
        url_base = ".."
    storey_dir = out_dir  # <stem>.storey.json sits beside the instances files
    plan = {k: v for k, v in plan.items() if not str(k).startswith("_")}

    files = sorted(out_dir.glob("*_instances.json"))
    if not files:
        # An empty project is a valid state, not an error: the UI renders its
        # waiting-for-data layout from a zero-capture payload (Tidwell's Empty
        # State - the screen must render from data, not from a special case).
        g_list = list((labels.get("groups") or {}).keys())
        gmeta = {}
        for i, g in enumerate(g_list):
            info = (labels.get("groups") or {}).get(g)
            gmeta[g] = {
                "label": info.get("label", g) if isinstance(info, dict) else g,
                "color": (info.get("color") if isinstance(info, dict) and info.get("color")
                          else PALETTE[i % len(PALETTE)]),
            }
        proj_site_type = str(meta.get("site_type") or "building").strip().lower()
        empty = {
            "project": proj_name,
            "project_id": project.name if project is not None else "",
            "site_type": proj_site_type,
            "tracking_mode": "stage" if proj_site_type == "metro" else "floor",
            "stages": [],
            "metro_milestones": None,
            "sectors": [],
            "mode": "relative",
            "n_captures": 0,
            "groups": g_list,
            "group_meta": gmeta,
            "classes": [],
            "best_observed": {},
            "plan_expected": {},
            "captures": [],
            "final_summary": None,
        }
        data_path.parent.mkdir(parents=True, exist_ok=True)
        with open(data_path, "w", encoding="utf-8") as f:
            json.dump(empty, f, indent=1, ensure_ascii=False)
        print(f"no captures yet -> wrote empty payload to {data_path.name}")
        return 0

    meta_dirty = False
    rows = []
    for path in files:
        stem = path.name[: -len("_instances.json")]
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        agg = aggregate_capture(rep, labels)
        m = (captures_meta or {}).get(stem) or {}
        date = str(m.get("date") or "").strip()
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        sort_date = date if date else "9999-99-99"
        suf = _orig_suffix(rep.get("image", ""))
        if project is not None:
            original = f"{url_base}/uploads/{stem}{suf}"
            if not (uploads_dir / f"{stem}{suf}").exists():
                original = orig_path(stem, suf)
        else:
            original = orig_path(stem, suf)
        # Extract technical & EXIF metadata from source image
        gps = m.get("gps")
        img_meta = {"has_exif": False, "format": "", "dimensions": f"{rep.get('width', 0)}x{rep.get('height', 0)}"}
        try:
            import geo_clustering as GC
            img_file = None
            for cand in [
                uploads_dir / f"{stem}{suf}",
                ROOT / "uploads" / f"{stem}{suf}",
                ROOT / "sample_images" / f"{stem}{suf}",
                ROOT / "sample_images" / f"{stem}.jpg",
                ROOT / "sample_images" / f"{stem}.png",
            ]:
                if cand.is_file():
                    img_file = cand
                    break
            if img_file:
                img_meta = GC.extract_full_image_metadata(img_file)
                print(f"  [metadata] {GC.format_metadata_summary(stem, img_meta)}")
                if img_meta.get("gps"):
                    gps = img_meta["gps"]
                    m["gps"] = gps
                    if captures_meta is not None and not captures_meta.get(stem, {}).get("gps"):
                        captures_meta.setdefault(stem, {})["gps"] = gps
                        meta_dirty = True
        except Exception:
            pass

        storey_rec = load_storey(storey_dir, stem)
        anchor = storey_anchor(storey_rec, m.get("storey"))
        w = float(rep.get("width") or 0)
        h = float(rep.get("height") or 0)
        dets = rep.get("detections", []) or []

        # Site profile & tracking mode (floor for building, stage for metro/infrastructure)
        cap_site_type = str(m.get("site_type") or rep.get("site_type") or meta.get("site_type") or "building").strip().lower()
        cap_prof = SP.get_profile(cap_site_type, project_meta=meta) if SP is not None else {"id": "building", "tracking_mode": "floor"}
        cap_track_mode = cap_prof.get("tracking_mode", "floor")

        stg_breakdown = {}
        if cap_track_mode == "stage" and cap_prof.get("stages"):
            stg_breakdown = stage_breakdown(dets, cap_prof)

        try:
            floors = floor_breakdown(dets, w, h, labels, anchor)
            rising = top_band_elements(dets, w, h, labels, anchor)
        except Exception:
            floors = []
            rising = {"floor": None, "columns": 0, "walls": 0, "slabs": 0,
                      "n": 0, "complete": False}
        rows.append({
            "stem": stem,
            "image": str(rep.get("image", "")),
            "width": rep.get("width"), "height": rep.get("height"),
            "label": str(m.get("label") or stem),
            "date": date or datetime.fromtimestamp(mtime).strftime("%Y-%m-%d"),
            "zone": str(m.get("zone") or ""),
            "storey": str(m.get("storey") or ""),
            "site_type": cap_site_type,
            "tracking_mode": cap_track_mode,
            "gps": gps,
            "geo_bucket": str(m.get("geo_bucket") or ""),
            "metadata": img_meta,
            "storey_info": anchor,
            "files": {
                "original": original,
                "annotated": f"{url_base}/outputs/{stem}_annotated.png",
                "boxes": f"{url_base}/outputs/{stem}_boxes.png",
                "masks": f"{url_base}/outputs/{stem}_masks.png",
            },
            "taxonomy": rep.get("taxonomy", {}),
            "floors": floors,
            "rising_floor": rising,
            "stage_breakdown": stg_breakdown,
            "active_stage": stg_breakdown.get("active_stage"),
            "active_stage_name": stg_breakdown.get("active_stage_name"),
            "stages": stg_breakdown.get("stages", []),
            **agg,
            "_sort": (sort_date, mtime),
        })
    rows.sort(key=lambda r: (r["_sort"][0], r["_sort"][1]))
    for r in rows:
        del r["_sort"]

    # Geo-cluster dynamically from analyzed captures with GPS (100m radius sectors)
    # Only analyzed captures form sectors so that corridor progress grows organically as new sectors are surveyed
    sectors = []
    sec_buckets = []
    proj_site_type = str(meta.get("site_type") or (rows[0].get("site_type") if rows else "building")).strip().lower()
    gc_cfg = meta.get("geo_clustering") or {"enabled": True, "radius_meters": 100, "naming_prefix": "Sector"}
    if any(r.get("gps") for r in rows):
        try:
            import geo_clustering as GC
            sec_prefix = "Sector" if proj_site_type == "metro" else (gc_cfg.get("naming_prefix") or "Sector")
            gcm = GC.GeoClusterManager(radius_meters=float(gc_cfg.get("radius_meters", 100)), prefix=sec_prefix, enabled=True)
            # Cluster ONLY analyzed rows so unanalyzed files in captures_meta never generate preloaded ghost sectors
            analyzed_stems = set(r["stem"] for r in rows)
            active_meta = {k: v for k, v in captures_meta.items() if k in analyzed_stems}
            updated_active, sec_buckets = gcm.cluster_captures(active_meta)
            for k, v in updated_active.items():
                if k in captures_meta:
                    captures_meta[k]["geo_bucket"] = v.get("geo_bucket")
                    captures_meta[k]["sector_id"] = v.get("sector_id")
                    captures_meta[k]["sector_name"] = v.get("sector_name")
                    captures_meta[k]["locality"] = v.get("locality")
            for r in rows:
                if r["stem"] in captures_meta:
                    cm = captures_meta[r["stem"]]
                    if "geo_bucket" in cm:
                        r["geo_bucket"] = cm["geo_bucket"]
                    if "sector_id" in cm:
                        r["sector_id"] = cm["sector_id"]
            meta_dirty = True
        except Exception as e:
            print(f"[geo_cluster] dynamic clustering note: {e}")

    if meta_dirty:
        try:
            target_meta = (project / "captures.json") if project is not None else (ROOT / "config" / "captures.json")
            with open(target_meta, "w", encoding="utf-8") as f:
                json.dump(captures_meta, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    cfg_groups = list((labels.get("groups") or {}).keys())
    groups = list(cfg_groups)
    for r in rows:
        for g in r["by_group"]:
            if g not in groups:
                groups.append(g)
    classes = sorted({c for r in rows for c in r["by_class"]})

    # Tracking mode check (floor for buildings, stage for metro/linear infrastructure)
    proj_site_type = str(meta.get("site_type") or (rows[0].get("site_type") if rows else "building")).strip().lower()
    proj_prof = SP.get_profile(proj_site_type, project_meta=meta) if SP is not None else {"id": "building", "tracking_mode": "floor"}
    tracking_mode = proj_prof.get("tracking_mode", "floor")
    has_stage_tracking = (tracking_mode == "stage") or bool(proj_prof.get("macro_milestones")) or bool(proj_prof.get("stages"))

    if tracking_mode == "stage" and proj_prof.get("stages"):
        cumulative_stages(rows, proj_prof)
    else:
        # Assign stable floor identities first, then build the monotonic floor ledger.
        # The old per-photo bottom-up numbering is retained only as geometry inside
        # floor_breakdown; it is not allowed to define the site's timeline.
        assign_floor_sequence(rows)
        cumulative_floors(rows)

    # Ledger groups: the three structural groups the per-floor logic covers
    # (group name -> cumulative key).  Other groups stay per-photo.
    CUM_KEY = {"columns": "cumulative_columns", "walls": "cumulative_walls",
               "floors": "cumulative_slabs"}

    def group_value(row, g: str) -> int:
        """Progress value for a group: cumulative when the ledger covers it."""
        key = CUM_KEY.get(g)
        if key and tracking_mode == "floor":
            return int((row.get("cumulative") or {}).get(key, 0))
        return int((row.get("by_group") or {}).get(g, 0))

    best = {g: max((group_value(r, g) for r in rows), default=0) for g in groups}

    def group_label(g: str) -> str:
        info = (labels.get("groups") or {}).get(g)
        return info.get("label", g) if isinstance(info, dict) else g

    def group_color(g: str, i: int) -> str:
        info = (labels.get("groups") or {}).get(g)
        if isinstance(info, dict) and info.get("color"):
            return info["color"]
        return PALETTE[i % len(PALETTE)]

    group_meta = {g: {"label": group_label(g), "color": group_color(g, i)}
                  for i, g in enumerate(groups)}

    prev = None
    for r in rows:
        deltas, pct_rel, pct_plan, pct_cum, cum_deltas = {}, {}, {}, {}, {}
        exp_total = done_total = 0.0
        for g in groups:
            n = r["by_group"].get(g, 0)
            cum_n = group_value(r, g)
            exp = plan.get(group_meta[g]["label"]) or plan.get(g)
            # pct_relative is measured on the cumulative value for the groups
            # the ledger covers, so it can only rise as floors are completed.
            pct_rel[g] = relative_pct(cum_n if (g in CUM_KEY and tracking_mode == "floor") else n, best.get(g, 0))
            pct_plan[g] = plan_pct(cum_n, float(exp)) if exp else None
            pct_cum[g] = plan_pct(cum_n, float(exp)) if exp else None
            deltas[g] = (n - prev["by_group"].get(g, 0)) if prev else None
            cum_deltas[g] = (cum_n - group_value(prev, g)) if prev else None
            if exp:
                exp_total += float(exp)
                done_total += min(cum_n, float(exp))
        r["delta"] = deltas
        r["cumulative_delta"] = cum_deltas
        r["pct_relative"] = pct_rel
        r["pct_plan"] = pct_plan
        r["pct_cumulative"] = pct_cum
        r["pct_cumulative_total"] = (round(100.0 * done_total / exp_total, 1)
                                     if exp_total > 0 else None)
        r["delta_total"] = (r["n_detections"] - prev["n_detections"]) if prev else None
        r["delta_levels"] = (r["levels"] - prev["levels"]) if prev else None
        if photo_progress_summary is not None:
            r["summary"] = photo_progress_summary.summarize_capture(r, prev)
            r["progress_vs_previous"] = r["summary"]["progress_vs_previous"]
            # The per-photo cache is useful for audit/export, but the payload
            # always regenerates it from current counts so a re-analysis cannot
            # leave a stale comparison in the dashboard.
            try:
                with open(out_dir / f"{r['stem']}.summary.json", "w", encoding="utf-8") as sf:
                    json.dump(r["summary"], sf, indent=2, ensure_ascii=False)
            except OSError:
                pass
        else:
            r["summary"] = None
            r["progress_vs_previous"] = None
        prev = r

    final_summary = (photo_progress_summary.summarize_sequence(rows)
                     if photo_progress_summary is not None else None)
    has_plan = any(v is not None for r in rows for v in r["pct_plan"].values())

    metro_milestones = None
    if has_stage_tracking:
        metro_milestones = evaluate_project_milestones(rows, proj_prof, best)

    # Project-wide and sector-wide camera metadata spatial deduplication
    import geo_clustering as GC

    site_dedup = None
    if hasattr(GC, "CameraSpatialDeduplicator"):
        try:
            enriched_all_rows = []
            for r in rows:
                r_copy = dict(r)
                inst_file = out_dir / f"{r['stem']}_instances.json"
                if inst_file.is_file():
                    try:
                        inst_data = load_json(inst_file, {})
                        r_copy["detections"] = inst_data.get("detections", [])
                    except Exception:
                        pass
                enriched_all_rows.append(r_copy)
            site_dedup = GC.CameraSpatialDeduplicator.deduplicate_captures(enriched_all_rows, distance_threshold_m=15.0)
        except Exception as e:
            print(f"[dedup] Site dedup notice: {e}")

    site_uniq_counts = site_dedup.get("unique_by_class", {}) if site_dedup else {}
    if has_stage_tracking:
        metro_milestones = evaluate_project_milestones(rows, proj_prof, best, unique_counts=site_uniq_counts)

    sector_display_idx = 1
    for b in sec_buckets:
        b_stems = set(b.get("stems", []))
        b_rows = [r for r in rows if r["stem"] in b_stems]
        if not b_rows:
            continue
        b_best = {g: max((group_value(r, g) for r in b_rows), default=0) for g in groups}

        # Multi-camera spatial deduplication using camera metadata (GPS, heading, altitude, pitch, timestamp)
        # Prevents double-counting of physical elements across multiple camera shots
        sec_dedup = None
        if hasattr(GC, "CameraSpatialDeduplicator"):
            try:
                enriched_b_rows = []
                for br in b_rows:
                    br_copy = dict(br)
                    inst_file = out_dir / f"{br['stem']}_instances.json"
                    if inst_file.is_file():
                        try:
                            inst_data = load_json(inst_file, {})
                            br_copy["detections"] = inst_data.get("detections", [])
                        except Exception:
                            pass
                    enriched_b_rows.append(br_copy)
                sec_dedup = GC.CameraSpatialDeduplicator.deduplicate_captures(enriched_b_rows, distance_threshold_m=15.0)
            except Exception as e:
                print(f"[dedup] Sector {b.get('id')} dedup notice: {e}")

        uniq_counts = sec_dedup.get("unique_by_class", {}) if sec_dedup else {}
        if uniq_counts:
            dedup_best = {}
            for cls_k, cnt_k in uniq_counts.items():
                grp_k = map_group(cls_k, labels)
                dedup_best[grp_k] = dedup_best.get(grp_k, 0) + cnt_k
            b_best = dedup_best

        b_metro = None
        if has_stage_tracking:
            b_metro = evaluate_project_milestones(b_rows, proj_prof, b_best, unique_counts=uniq_counts)
            # Only include sectors that have actual analyzed progress
            has_progress = bool(
                b_metro and (
                    (b_metro.get("overall_progress_pct", 0) > 0) or
                    any(m.get("status") in ("completed", "in-progress") for m in b_metro.get("macro_milestones", [])) or
                    any(cnt > 0 for cls_name, cnt in uniq_counts.items())
                )
            )
            if not has_progress and len(sec_buckets) > 1:
                continue

        sec_caps = []
        for br in sorted(b_rows, key=lambda x: (x.get("date") or "", x.get("metadata", {}).get("date_taken") or "")):
            sec_caps.append({
                "stem": br["stem"],
                "label": br.get("label", br["stem"]),
                "date": br.get("date") or br.get("metadata", {}).get("date_taken", ""),
                "n_detections": br.get("n_detections", 0),
                "by_class": br.get("by_class", {}),
                "image": br.get("image") or (br.get("images") or {}).get("annotated") or (br.get("images") or {}).get("original") or "",
                "original": (br.get("images") or {}).get("original") or br.get("image") or ""
            })

        sec_disp_id = f"sector_{sector_display_idx}"
        sectors.append({
            "id": sec_disp_id,
            "index": sector_display_idx,
            "name": b.get("label", f"Sector {b.get('index', 1)}"),
            "label": b.get("label", f"Sector {b.get('index', 1)}"),
            "locality": b.get("locality", ""),
            "locality_index": b.get("locality_index", 1),
            "chainage": b.get("chainage", ""),
            "centroid": [round(b["centroid_lat"], 6), round(b["centroid_lon"], 6)],
            "radius_meters": 100,
            "n_captures": len(b_rows),
            "stems": list(b_stems),
            "captures": sec_caps,
            "overall_progress_pct": b_metro.get("overall_progress_pct", 0) if b_metro else 0,
            "metro_milestones": b_metro,
            "milestones": b_metro,
            "unique_physical_counts": uniq_counts,
            "n_unique_elements": sec_dedup.get("total_unique", 0) if sec_dedup else sum(c["n_detections"] for c in sec_caps),
            "duplicates_prevented": sec_dedup.get("duplicates_prevented", 0) if sec_dedup else 0
        })
        sector_display_idx += 1

    # Re-normalize sector indices and labels for active analyzed sectors
    loc_counts = {}
    for s in sectors:
        loc = s.get("locality") or "Site"
        loc_counts[loc] = loc_counts.get(loc, 0) + 1

    loc_seen = {}
    for idx, s in enumerate(sectors, 1):
        s["id"] = f"sector_{idx}"
        s["index"] = idx
        loc = s.get("locality") or "Site"
        loc_seen[loc] = loc_seen.get(loc, 0) + 1
        if loc_counts[loc] > 1:
            clean_name = f"{loc} Sector - {loc_seen[loc]}"
        else:
            clean_name = f"{loc} Sector"
        s["name"] = clean_name
        s["label"] = clean_name

    if not sectors and rows:
        b_metro = evaluate_project_milestones(rows, proj_prof, best, unique_counts=site_uniq_counts) if has_stage_tracking else None
        sectors.append({
            "id": "sector_1",
            "index": 1,
            "name": "Sector 1 (Site Overview)",
            "label": "Sector 1",
            "chainage": "",
            "centroid": None,
            "radius_meters": 100,
            "n_captures": len(rows),
            "stems": [r["stem"] for r in rows],
            "captures": [{"stem": r["stem"], "label": r.get("label", r["stem"]), "date": r.get("date", ""), "n_detections": r.get("n_detections", 0), "by_class": r.get("by_class", {}), "image": r.get("image") or ""} for r in rows],
            "overall_progress_pct": b_metro.get("overall_progress_pct", 0) if b_metro else 0,
            "metro_milestones": b_metro,
            "milestones": b_metro,
            "unique_physical_counts": site_uniq_counts,
            "n_unique_elements": site_dedup.get("total_unique", 0) if site_dedup else sum(r.get("n_detections", 0) for r in rows),
            "duplicates_prevented": site_dedup.get("duplicates_prevented", 0) if site_dedup else 0
        })

    payload = {
        "project": proj_name,
        "project_id": project.name if project is not None else "",
        "site_type": proj_site_type,
        "site_type_name": proj_prof.get("name") or proj_site_type.title(),
        "tracking_mode": tracking_mode,
        "stages": proj_prof.get("stages", []),
        "macro_milestones": (metro_milestones or {}).get("macro_milestones", proj_prof.get("macro_milestones", [])),
        "metro_milestones": metro_milestones,
        "milestones": metro_milestones,
        "sectors": sectors,
        "geo_sectors": sectors,
        "geo_buckets": sectors,
        "mode": "plan" if has_plan else "relative",
        "n_captures": len(rows),
        "groups": groups,
        "group_meta": group_meta,
        "classes": classes,
        "best_observed": best,
        "plan_expected": plan,
        "captures": rows,
        "final_summary": final_summary,
        "site_unique_counts": site_uniq_counts,
        "site_unique_elements": site_dedup.get("total_unique", 0) if site_dedup else sum(r.get("n_detections", 0) for r in rows),
        "site_duplicates_prevented": site_dedup.get("duplicates_prevented", 0) if site_dedup else 0,
    }
    data_path.parent.mkdir(parents=True, exist_ok=True)
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, ensure_ascii=False)

    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        wri = csv.writer(f)
        wri.writerow(["capture", "date", "label", "storey", "storey_source",
                      "floors_visible", "floors_completed", "rising_floor",
                      "active_floor", "active_floor_new", "active_columns_new",
                      "active_walls_new", "active_slabs_new", "floor_transition",
                      "group", "count", "cumulative", "delta_vs_prev",
                      "delta_cumulative", "unconfirmed", "pct_relative",
                      "pct_plan", "pct_cumulative", "coverage", "levels",
                      "delta_levels", "n_detections", "n_confirmed",
                      "n_unconfirmed", "mean_score"])
        for r in rows:
            cum = r.get("cumulative") or {}
            info = r.get("storey_info") or {}
            active_delta = cum.get("active_floor_delta") or {}
            for g in groups:
                wri.writerow([
                    r["stem"], r["date"], r["label"],
                    info.get("label") or "", info.get("source") or "",
                    len(r.get("floors") or []), cum.get("floors_completed", ""),
                    cum.get("rising_floor", ""), cum.get("active_floor", ""),
                    cum.get("active_floor_new", ""), active_delta.get("columns", ""),
                    active_delta.get("walls", ""), active_delta.get("slabs", ""),
                    bool(r.get("floor_transition")),
                    group_meta[g]["label"],
                    r["by_group"].get(g, 0),
                    group_value(r, g),
                    "" if r["delta"][g] is None else r["delta"][g],
                    ("" if (r.get("cumulative_delta") or {}).get(g) is None
                     else r["cumulative_delta"][g]),
                    (r.get("by_group_unconfirmed") or {}).get(g, 0),
                    r["pct_relative"][g],
                    "" if r["pct_plan"][g] is None else r["pct_plan"][g],
                    ("" if (r.get("pct_cumulative") or {}).get(g) is None
                     else r["pct_cumulative"][g]),
                    r["coverage_by_group"].get(g, 0.0),
                    r["levels"],
                    "" if r["delta_levels"] is None else r["delta_levels"],
                    r["n_detections"], r["n_confirmed"], r["n_unconfirmed"],
                    r["mean_score"],
                ])

    for r in rows:
        cum = r.get("cumulative") or {}
        info = r.get("storey_info") or {}
        head = ", ".join(
            f"{group_meta[g]['label']} {r['by_group'].get(g, 0)}"
            + ("" if r["delta"][g] is None else f" ({r['delta'][g]:+d})")
            for g in groups[:3])
        storey_txt = (f"  storey={info.get('label')} ({info.get('source')})"
                      if info.get("label") else "")
        print(f"  {r['date']}  {r['label']:<12} levels={r['levels']}"
              f"  cum={cum.get('cumulative_total', 0)}"
              f" floors_done={cum.get('floors_completed', 0)}"
              f" rising=F{cum.get('rising_floor', 0)}"
              f"{storey_txt}  {head}")
    dp_rel = data_path.resolve().relative_to(ROOT) if data_path.resolve().is_relative_to(ROOT) else data_path
    cp_rel = csv_path.resolve().relative_to(ROOT) if csv_path.resolve().is_relative_to(ROOT) else csv_path
    print(f"\nwrote {dp_rel} ({len(rows)} captures) "
          f"+ {cp_rel} [mode={payload['mode']}]")
    return 0


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Build dashboard payload from detections")
    parser.add_argument("project_pos", nargs="?", default=None, help="Project directory path")
    parser.add_argument("--project", "-p", dest="project_opt", default=None, help="Project directory path")
    parsed = parser.parse_args()
    target = parsed.project_opt or parsed.project_pos
    _p = Path(target).resolve() if target else None
    raise SystemExit(main(_p))
