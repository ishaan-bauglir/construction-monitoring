"""Count-based detection evaluation against hand-counted ground truth.

Measures what the product actually reports — element counts — without
box-level labelling. You supply, per photo, the true count of each class
(and optionally how many drawn boxes were obviously wrong); this tool runs
the pipeline, reads the instance JSONs, and reports:

  per class : true / confirmed / unconfirmed / count_error / recall_proxy
  totals    : mean abs count error, wrong-box precision proxy, timings

Usage:
  python tools/eval_detect.py --gt eval/ground_truth.json --report-only
  python tools/eval_detect.py --gt eval/ground_truth.json --tag baseline --run
  python tools/eval_detect.py --gt eval/ground_truth.json --tag deep --run --mode deep-scan
  python tools/eval_detect.py --gt eval/ground_truth.json --tag abl-geom --run --no-geometry-filters

stdlib only (subprocess + json) — safe to run anywhere.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
sys.path.insert(0, str(ROOT / "scripts"))
import runtime_env as RT  # noqa: E402  (platform shim: device/threads)


def load(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_pipeline(photo: Path, out_dir: Path, mode: str, extra: list[str],
                 py: str, threads: int | None = None) -> tuple[float, bool]:
    """Time one pipeline run. ``threads=None`` uses the shim's budget.

    Benchmark numbers are only comparable within a device/thread combination,
    so the shim's values are recorded in the report rather than hardcoded here.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [py, "-u", str(ROOT / "scripts" / "pipeline.py"),
           "--images", str(photo), "--out", str(out_dir),
           "--device", RT.device(), "--threads",
           str(threads if threads is not None else (RT.threads() or 8))]
    if mode == "fast":
        cmd += ["--fast"]
    elif mode == "deep-scan":
        cmd += ["--verify", "--deep-scan"]
    else:  # thorough
        cmd += ["--verify"]
    cmd += extra
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").splitlines()[-8:])
        print(f"  [pipeline failed] {photo.name}\n{tail}")
        return elapsed, False
    return elapsed, True


def evaluate_instances(inst_path: Path, true_counts: dict) -> dict:
    inst = load(inst_path)
    confirmed = inst.get("counts_confirmed") or {}
    unconfirmed = inst.get("counts_unconfirmed") or {}
    if not confirmed and not unconfirmed:  # pre-tiering instance file
        per: dict = {}
        for d in inst.get("detections", []):
            per[d["class"]] = per.get(d["class"], 0) + 1
        confirmed = per
    per_class = {}
    for cls, true_n in (true_counts or {}).items():
        c = int(confirmed.get(cls, 0))
        u = int(unconfirmed.get(cls, 0))
        # true_counts entries left as null mean "not hand-counted yet" — report what
        # the detector found, but emit no accuracy numbers for that class.
        counted = true_n is not None
        per_class[cls] = {
            "true": int(true_n) if counted else None,
            "counted": counted,
            "confirmed": c,
            "unconfirmed": u,
            "count_error": (c - int(true_n)) if counted else None,
            "recall_proxy": (round(min(1.0, (c + u) / int(true_n)), 3)
                             if counted and int(true_n) > 0 else None),
        }
    n_counted = sum(1 for m in per_class.values() if m["counted"])
    return {
        "image": inst.get("image"),
        "timings_s": inst.get("timings_s"),
        "per_class": per_class,
        "classes_counted": n_counted,
        "ground_truth_ready": n_counted > 0,
        "n_review_total": int(sum(unconfirmed.values())),
        "detection_config": inst.get("detection_config"),
    }


def summarize(rows: list, tag: str, mode: str, extra: list[str]) -> dict:
    errs, recalls, reviews, times = [], [], [], []
    per_class_acc: dict[str, list] = {}
    for r in rows:
        if r.get("error"):
            continue
        times.append(r.get("elapsed_s") or 0)
        reviews.append(r.get("n_review_total") or 0)
        for cls, m in (r.get("per_class") or {}).items():
            if m["count_error"] is not None:
                errs.append(m["count_error"])
            if m["recall_proxy"] is not None:
                recalls.append(m["recall_proxy"])
            per_class_acc.setdefault(cls, {"true": [], "confirmed": [], "unconfirmed": []})
            per_class_acc[cls]["true"].append(m["true"])
            per_class_acc[cls]["confirmed"].append(m["confirmed"])
            per_class_acc[cls]["unconfirmed"].append(m["unconfirmed"])
    per_class_summary = {}
    for cls, v in per_class_acc.items():
        # nulls in true_counts mean "not hand-counted yet" — report detector output,
        # omit accuracy numbers for that class instead of crashing.
        counted = [t for t in v["true"] if t is not None]
        true_total = sum(counted) if counted else None
        conf_total = sum(v["confirmed"])
        unconf_total = sum(v["unconfirmed"])
        per_class_summary[cls] = {
            "true_total": true_total,
            "counted": true_total is not None,
            "confirmed_total": conf_total,
            "unconfirmed_total": unconf_total,
            "count_error": (conf_total - true_total) if true_total is not None else None,
            "recall_proxy": (round(min(1.0, (conf_total + unconf_total) / max(1, true_total)), 3)
                             if true_total else None),
        }
    return {
        "tag": tag,
        "mode": mode,
        "extra_flags": extra,
        "n_photos": len([r for r in rows if not r.get("error")]),
        "mean_abs_count_error": round(statistics.fmean([abs(e) for e in errs]), 2) if errs else None,
        "mean_recall_proxy": round(statistics.fmean(recalls), 3) if recalls else None,
        "mean_review_boxes_per_photo": round(statistics.fmean(reviews), 1) if reviews else None,
        "mean_model_time_s": round(statistics.fmean(times), 1) if times else None,
        "per_class": per_class_summary,
        "photos": rows,
    }


def print_summary(s: dict) -> None:
    print(f"\n=== {s['tag']} ({s['mode']}) ===")
    head = f"photos: {s['n_photos']}"
    if s["mean_abs_count_error"] is not None:
        head += f" | mean|count error|: {s['mean_abs_count_error']}"
    if s["mean_recall_proxy"] is not None:
        head += f" | mean recall proxy: {s['mean_recall_proxy']}"
    if s["mean_review_boxes_per_photo"] is not None:
        head += f" | review boxes/photo: {s['mean_review_boxes_per_photo']}"
    if s["mean_model_time_s"] is not None:
        head += f" | model time: {s['mean_model_time_s']}s"
    print(head)
    for cls, m in s["per_class"].items():
        true_s = "n/a" if m["true_total"] is None else m["true_total"]
        line = (f"  {cls:<10} true={true_s:<4} confirmed={m['confirmed_total']:<4}"
                f" unconfirmed={m['unconfirmed_total']:<4}")
        if m["count_error"] is not None:
            line += f" err={m['count_error']:+d}"
        if m["recall_proxy"] is not None:
            line += f" recall~{m['recall_proxy']}"
        print(line)
    if not any(m["counted"] for m in s["per_class"].values()):
        print("  [note] ground truth not hand-counted yet — counts reported, "
              "accuracy numbers pending (fill eval/ground_truth.json)")


def run_tag(gt: dict, tag: str, mode: str, extra: list[str], py: str,
            limit: int, out_root: Path) -> dict:
    photos = gt.get("photos", [])
    if limit:
        photos = photos[:limit]
    tag_dir = out_root / tag
    rows = []
    for ph in photos:
        stem = ph["stem"]
        src = ROOT / ph["file"]
        if not src.exists():
            print(f"  [skip] missing source: {src}")
            continue
        print(f"  running {stem} ({mode}) ...")
        elapsed, ok = run_pipeline(src, tag_dir, mode, extra, py)
        inst = tag_dir / f"{stem}_instances.json"
        if not ok or not inst.exists():
            rows.append({"stem": stem, "error": True, "elapsed_s": round(elapsed, 1)})
            continue
        rep = evaluate_instances(inst, ph.get("true_counts", {}))
        rep["stem"] = stem
        rep["elapsed_s"] = round(elapsed, 1)
        wb = (ph.get("wrong_boxes") or {}).get(tag)
        if wb is not None:
            total = sum(v["confirmed"] + v["unconfirmed"]
                        for v in rep["per_class"].values())
            rep["precision_proxy"] = round(max(0.0, 1.0 - wb / max(1, total)), 3)
        rows.append(rep)
    return summarize(rows, tag, mode, extra)


def report_only(gt: dict, tag: str, out_root: Path) -> dict:
    rows = []
    for ph in gt.get("photos", []):
        stem = ph["stem"]
        inst = out_root / tag / f"{stem}_instances.json"
        if not inst.exists():
            print(f"  [skip] no instances for {stem} under {out_root / tag}")
            continue
        rep = evaluate_instances(inst, ph.get("true_counts", {}))
        rep["stem"] = stem
        rows.append(rep)
    return summarize(rows, tag, "existing", [])


def main() -> int:
    ap = argparse.ArgumentParser(description="count-based detection evaluation")
    ap.add_argument("--gt", default=str(ROOT / "eval" / "ground_truth.json"))
    ap.add_argument("--tag", default="baseline")
    ap.add_argument("--run", action="store_true",
                    help="run the pipeline (default: report existing outputs)")
    ap.add_argument("--mode", default="thorough", choices=["thorough", "fast", "deep-scan"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-geometry-filters", action="store_true")
    ap.add_argument("--no-dedupe", action="store_true")
    ap.add_argument("--gdino", default=None)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--out-root", default=str(ROOT / "eval" / "runs"))
    ap.add_argument("--from-dir", default=None,
                    help="report-only against an arbitrary outputs dir")
    args = ap.parse_args()

    gt = load(Path(args.gt))
    extra: list[str] = []
    if args.no_geometry_filters:
        extra += ["--no-geometry-filters"]
    if args.no_dedupe:
        extra += ["--no-dedupe"]
    if args.gdino:
        extra += ["--gdino", args.gdino]

    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.from_dir:
        rows = []
        for ph in gt.get("photos", []):
            inst = Path(args.from_dir) / f"{ph['stem']}_instances.json"
            if not inst.exists():
                print(f"  [skip] no instances for {ph['stem']} under {args.from_dir}")
                continue
            rep = evaluate_instances(inst, ph.get("true_counts", {}))
            rep["stem"] = ph["stem"]
            rows.append(rep)
        summary = summarize(rows, args.tag, "existing-dir", [])
    elif args.run:
        summary = run_tag(gt, args.tag, args.mode, extra, args.python, args.limit,
                          Path(args.out_root))
    else:
        summary = report_only(gt, args.tag, Path(args.out_root))
    print_summary(summary)
    res_path = RESULTS / f"{args.tag}.json"
    res_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {res_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())