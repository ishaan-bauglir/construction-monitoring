"""Quick synthetic check of the tiered gate logic in collect_detections (no models)."""
import json
import sys
from pathlib import Path

ROOT = Path(r"C:\Users\ASUS\Desktop\construction monitoring")
sys.path.insert(0, str(ROOT / "scripts"))
from pipeline import collect_detections, build_prompt_map  # noqa: E402

classes = json.loads((ROOT / "config" / "classes.json").read_text(encoding="utf-8"))["classes"]
pm = build_prompt_map(classes)

raw = [
    # strong column
    ([10, 10, 60, 220], 0.42, "a reinforced concrete column"),
    # weak-but-real column (below class threshold 0.12, above scan floor 0.06)
    ([70, 10, 110, 200], 0.09, "a concrete column"),
    # duplicate of first (IoU ~1) -> dropped in both modes
    ([11, 11, 61, 221], 0.40, "a reinforced concrete column"),
    # geometry-fail column (true 1:1 square, ratio 1.0 < min_ratio 1.10)
    ([200, 200, 260, 260], 0.30, "a concrete column"),
    # slab box overlapping the square column box (IoU > 0.60) with LOWER score
    # -> cross-class arbitration demotes it
    ([195, 195, 265, 265], 0.25, "a concrete ceiling"),
    # unmatched label with token overlap ("pillar" ~ column prompts)
    ([300, 100, 340, 300], 0.33, "a tall concrete pillar"),
    # unmatched label, no overlap, low-ish -> skipped
    ([400, 100, 440, 300], 0.29, "a yellow bird"),
    # below scan floor -> skipped
    ([500, 100, 540, 300], 0.04, "a concrete column"),
]
orig = (1000, 1000)

det_cfg = {"_tiering": True, "_deep_scan": False, "max_per_class": 50,
           "iou_dedupe": 0.55, "containment_dedupe": 0.85, "cross_class_iou": 0.60}
kept = collect_detections(raw, classes, 1.0, orig, det_cfg, pm)
print("TIERING ON:")
for d in kept:
    print(f"  {d['class']:<7} score={d['score']:.2f} tier={d.get('tier', '(unstamped)'):<12}"
          f" flags={d.get('flags')} conflicts={d.get('conflicts_with')}")

det_cfg_off = dict(det_cfg, _tiering=False)
kept2 = collect_detections(raw, classes, 1.0, orig, det_cfg_off, pm)
print("TIERING OFF (legacy):")
for d in kept2:
    print(f"  {d['class']:<7} score={d['score']:.2f} flags={d.get('flags')}")

# assertions
assert len(kept) == 5, f"expected 5 kept, got {len(kept)}"
conf = [d for d in kept if not d.get("flags")]
assert any(d["score"] == 0.42 for d in conf), "strong column must be confirmed"
weak = [d for d in kept if d["score"] == 0.09]
assert weak and weak[0]["flags"] == ["low_score"], "weak column must be tiered low_score"
geo = [d for d in kept if d["score"] == 0.30]
assert geo and "geometry" in geo[0]["flags"], "square column must be tiered geometry"
arb = [d for d in kept if d["score"] == 0.25]
assert arb and "class_conflict" in arb[0]["flags"] and arb[0]["conflicts_with"] == "column", \
    "slab overlapping column must lose arbitration"
lab = [d for d in kept if d["score"] == 0.33]
assert lab and lab[0]["class"] == "column", "pillar paraphrase must map to column"
assert not any(d["score"] == 0.29 for d in kept), "no-overlap unmatched label must be skipped"
assert not any(d["score"] == 0.04 for d in kept), "below scan floor must be skipped"
assert len(kept2) == 2, f"legacy mode expected 2 kept (strong col + paraphrase col), got {len(kept2)}"
print("ALL GATE ASSERTIONS PASS")
