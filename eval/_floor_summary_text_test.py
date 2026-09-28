"""Synthetic narrative checks for the two summary modules (no models, stdlib).

Part of the floor-tracking audit fix: the summaries must not re-inflate floor
counts from the active floor number, must mark non-manual storey framing as an
unverified reading, and must not claim "no new elements on F<active>" when the
active floor was not detected as a credible band.

Run:  python eval/_floor_summary_text_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import photo_progress_summary as pps  # noqa: E402
import progress_summary as ps  # noqa: E402


def cum(active=2, done=1, seen=2, total=7, active_new=0):
    return {"active_floor": active, "rising_floor": active,
            "floors_completed": done, "floors_seen": seen,
            "cumulative_total": total, "active_floor_new": active_new,
            "active_floor_delta": {"columns": active_new, "walls": 0, "slabs": 0},
            "rising": {"columns": 0, "walls": 0, "slabs": 0, "n": 0}}


def cap(stem, floors, active=2, active_new=0):
    return {"stem": stem, "label": stem.upper(), "date": "2026-01-01",
            "by_group": {"columns": 4, "walls": 2, "floors": 1},
            "floors": floors, "cumulative": cum(active=active, active_new=active_new),
            "storey_info": {"label": "2nd", "source": "ollama", "index": active}}


# 1. Photo summary: non-manual storey framing must be tagged unverified.
text = pps.summarize_capture(cap("a", []), None)["text"]
assert "ollama reading, unverified" in text, text
print("1. framing tagged 'ollama reading, unverified'  OK")

# 2. Photo summary: active floor absent from the roster -> honest wording.
floor1 = {"floor": 1, "columns": 3, "walls": 2, "slabs": 2, "complete": True, "n": 7}
cap_a = cap("a", [dict(floor1)])
cap_b = cap("b", [dict(floor1)])
text = pps.summarize_capture(cap_b, cap_a)["text"]
assert "not detected as a credible band" in text, text
print("2. missing active floor reported as 'not detected', not 'no new elements'  OK")

# 3. Photo summary: active floor visible with no additions -> normal wording.
cap_c = cap("c", [{"floor": 2, "columns": 1, "walls": 0, "slabs": 0,
                   "complete": False, "n": 1}])
text = pps.summarize_capture(cap_c, cap_b)["text"]
assert "no new elements added to the active floor" in text, text
print("3. visible active floor keeps the 'no new elements' wording  OK")

# 4. Deterministic summary: 'N of M' counts ledger floors only.
text = ps.synthesize_deterministic_summary(cap("a", []), None)["text"]
assert "1 of 2 visible floors completed" in text, text
assert "1 of 3" not in text, text
print("4. deterministic summary counts observed floors (1 of 2, not 1 of 3)  OK")

# 5. Deterministic summary: transition wording makes no completion claim.
prev = cap("a", [])
prev["cumulative"] = cum(active=1, done=0, seen=1)
cur = cap("b", [])
cur["floor_transition"] = True
text = ps.synthesize_deterministic_summary(cur, prev)["text"]
assert "treated as complete" not in text, text
print("5. transition wording no longer claims the previous floor is complete  OK")

print("\nALL SUMMARY TEXT ASSERTIONS PASS")
