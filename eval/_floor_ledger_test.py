"""Synthetic floor-ledger checks for the progress counts (no models, stdlib).

Regression guard for the floor-tracking audit:

  * a floor may only be marked complete when a deck on it was actually seen
    (floor_breakdown evidence), never from ``floor < anchor`` arithmetic
    (progress_counts.assign_floor_sequence);
  * a storey anchor labels the active floor but does not certify slabs;
  * an unsupported band cannot enter the floor roster just because an anchor
    numbered the stack;
  * ``floors_seen`` counts floors with credible observations, not
    ``highest floor number + 1``;
  * a completed floor never regresses in the cumulative ledger.

Run:  python eval/_floor_ledger_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from progress_counts import assign_floor_sequence, cumulative_floors  # noqa: E402


def band(floor, cols=0, walls=0, slabs=0, deck=False):
    """One floor_breakdown row.  ``deck`` is the slab-on-this-floor evidence."""
    return {"floor": floor, "bands": [floor], "columns": cols, "walls": walls,
            "slabs": slabs, "n": cols + walls + slabs, "has_deck": deck,
            "complete": deck, "index_geometry": max(0, floor), "index_shift": 0}


def row(floors, storey_info=None, date="2026-01-01", stem="c"):
    return {"stem": stem, "date": date, "label": stem, "floors": floors,
            "storey_info": storey_info or {}}


def run(row_list):
    assign_floor_sequence(row_list)
    return row_list, cumulative_floors(row_list)


# 1. Anchor alone must not complete floors (the old code completed every
#    floor below the anchor number; before the fix this gave 1 completed).
rows, cums = run([row(
    [band(1, cols=3, walls=2, slabs=2), band(2, cols=3, slabs=1)],
    {"index": 2, "symbol": None, "source": "ollama", "label": "2nd"})])
cum = cums[-1]
assert rows[0]["active_floor"] == 2, "numeric anchor must still label the active floor"
assert all(not f["complete"] for f in rows[0]["floors"]), \
    "no deck evidence -> no floor may be marked complete"
assert cum["floors_completed"] == 0, f"expected 0 completed, got {cum['floors_completed']}"
assert cum["floors_seen"] == 2, f"expected 2 floors seen (F1, F2), got {cum['floors_seen']}"
assert cum["rising_floor"] == 2
print("1. anchor without deck evidence completes nothing (0 of 2, not 1 of 3)  OK")

# 2. Deck evidence on a floor below the anchor does complete it.
rows, cums = run([row(
    [band(1, cols=3, walls=2, slabs=3, deck=True), band(2, cols=3)],
    {"index": 2, "symbol": None, "source": "ollama", "label": "2nd"})])
cum = cums[-1]
by_floor = {f["floor"]: f for f in rows[0]["floors"]}
assert by_floor[1]["complete"] is True, "F1 had a deck -> complete"
assert by_floor[2]["complete"] is False, "F2 had no deck -> rising"
assert cum["floors_completed"] == 1 and cum["floors_seen"] == 2
assert cum["rising_complete"] is False
print("2. deck evidence completes F1 (1 of 2), anchor does not complete F2  OK")

# 3. An unsupported band (one lone column) is no floor, even under an anchor.
#    The numeric anchor that geometry does NOT corroborate is advisory only:
#    it must not label an active floor the image never showed a band for.
rows, cums = run([row(
    [band(1, cols=3, walls=2, slabs=3, deck=True), band(2, cols=1)],
    {"index": 2, "symbol": None, "source": "ollama", "label": "2nd"})])
cum = cums[-1]
assert [f["floor"] for f in rows[0]["floors"]] == [1], \
    "isolated F2 band must not enter the roster"
assert rows[0]["floor_anchor_source"] == "vlm-advisory", \
    "uncorroborated numeric anchor must be marked advisory"
assert rows[0]["active_floor"] == 1, \
    f"geometry decides the active band when the anchor is uncorroborated, got {rows[0]['active_floor']}"
assert cum["floors_seen"] == 1, f"only F1 is observed, got {cum['floors_seen']}"
print("3. isolated band dropped under an uncorroborated (advisory) anchor  OK")

# 4. A symbolic reading cannot move the sequence (geometry stays in charge).
rows, cums = run([row(
    [band(0, cols=2), band(1, cols=2)],
    {"index": None, "symbol": "top", "source": "ollama", "label": "Top"})])
cum = cums[-1]
assert rows[0]["floor_anchor_source"] == "vlm-top"
assert rows[0]["active_floor"] == 1 and cum["floors_seen"] == 2
assert cum["floors_completed"] == 0
print("4. symbolic reading recorded but never advances/completes  OK")

# 5. A deck once seen keeps the floor complete in later captures.
rows, cums = run([
    row([band(1, cols=3, walls=2, slabs=3, deck=True)],
        {"index": 1, "symbol": None, "source": "ollama"}, stem="a"),
    row([band(1, cols=3, walls=2, slabs=3)],
        {"index": 1, "symbol": None, "source": "ollama"}, stem="b"),
])
assert cums[-1]["floors_completed"] == 1 and cums[-1]["floors_seen"] == 1, \
    "a finished floor must not regress when the deck is out of frame"
print("5. completed floor never regresses across captures  OK")

# 6. A corroborated (geometry-matching) numeric anchor is still authoritative
#    and labels the active floor / stack shift, but never completes a floor.
rows, cums = run([row(
    [band(1, cols=3, walls=2), band(2, cols=3, slabs=1)],
    {"index": 2, "symbol": None, "source": "ollama", "label": "2nd"})])
cum = cums[-1]
assert rows[0]["floor_anchor_source"] == "ollama", "corroborated anchor keeps its source"
assert rows[0]["active_floor"] == 2, "corroborated numeric anchor labels the active floor"
assert cum["floors_completed"] == 0, "anchor never completes a floor without a deck"
print("6. corroborated numeric anchor labels the stack, still completes nothing  OK")

print("\nALL FLOOR LEDGER ASSERTIONS PASS")
