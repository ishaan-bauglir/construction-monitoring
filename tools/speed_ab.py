"""Compare speed A/B runs side by side (per-image stage timings + class counts).

Usage:
  .venv\\Scripts\\python.exe tools\\speed_ab.py outputs\\_speedbase outputs\\_speedA

Reads each dir's *_instances.json and prints, per image: detection /
segmentation / render seconds, total elements, and per-class counts, so a
speed lever can be judged on BOTH seconds and accuracy drift. Any config
where counts move more than the tolerance should be rejected - that is the
rule the repo follows (docs/taxonomy.md).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_dir(d: Path) -> dict:
    out = {}
    for p in sorted(Path(d).glob("*_instances.json")):
        with open(p, "r", encoding="utf-8") as f:
            rep = json.load(f)
        counts: dict = {}
        for det in rep.get("detections", []):
            counts[det["class"]] = counts.get(det["class"], 0) + 1
        out[p.name] = {
            "timings": rep.get("timings_s", {}),
            "counts": counts,
            "n": len(rep.get("detections", [])),
            "cfg": rep.get("detection_config", {}),
        }
    return out


def main() -> int:
    dirs = [Path(a) for a in sys.argv[1:]]
    if not dirs:
        print(__doc__)
        return 1
    data = {str(d): load_dir(d) for d in dirs}
    stems = sorted({k for v in data.values() for k in v})
    if not stems:
        print("no *_instances.json found in the given dirs")
        return 1
    classes = sorted({c for v in data.values() for r in v.values() for c in r["counts"]})

    for stem in stems:
        print(f"\n=== {stem} ===")
        hdr = f"{'run':34s} {'load':>6} {'detect':>7} {'seg':>6} {'render':>7} {'total':>7} {'n':>4}  " + "  ".join(f"{c[:9]:>9}" for c in classes)
        print(hdr)
        for d, runs in data.items():
            r = runs.get(stem)
            if not r:
                print(f"{Path(d).name:34s} {'-':>6}")
                continue
            t = r["timings"]
            tot = round(sum(t.get(k, 0.0) for k in ("load", "detection", "segmentation", "render")), 1)
            tag = d if len(d) < 33 else "..." + d[-29:]
            counts = "  ".join(f"{r['counts'].get(c, 0):>9}" for c in classes)
            print(f"{tag:34s} {t.get('load', 0):>6} {t.get('detection', 0):>7} "
                  f"{t.get('segmentation', 0):>6} {t.get('render', 0):>7} {tot:>7} {r['n']:>4}  {counts}")
        cfgs = {d: v[stem]["cfg"] for d, v in data.items() if stem in v}
        if len(cfgs) > 1:
            keys = sorted({k for c in cfgs.values() for k in c})
            for k in keys:
                vals = {Path(d).name: c.get(k) for d, c in cfgs.items()}
                if len(set(map(str, vals.values()))) > 1:
                    print(f"  config {k}: " + " | ".join(f"{n}={v}" for n, v in vals.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
