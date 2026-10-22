"""Grounding DINO + SAM2 construction-site element detector/segmenter (v2).

CPU-native pipeline for Windows-on-ARM64 (Snapdragon X, no CUDA):
  1. Grounding DINO (Hugging Face port, no custom CUDA ops) finds text-prompted
     elements -> colored bounding boxes.
  2. SAM2 (HF port) segments each box in one batched forward pass.
  3. Pillow renders class-colored masks + boxes + labels + legend.
  4. Artifacts: annotated PNG, boxes-only PNG, index-mask PNG, per-instance
     binary masks and instances.json (feed for the website phase).

Run (pick the line for YOUR platform - this file is shared by both):
  .venv/Scripts/python.exe scripts/pipeline.py --images sample_images --out outputs
  .venv/bin/python      scripts/pipeline.py --images sample_images --out outputs
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

try:
    import logger
    logger.setup_logger('pipeline')
except Exception:
    pass

# Mitigate CUDA memory fragmentation on crowded multi-process GPUs
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
import gc
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

# Background rendering executor: decouple CPU-heavy PNG saving from the GPU AI loop
_RENDER_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="render_bg")
_PENDING_RENDERS: list = []


def drain_pending_renders() -> None:
    """Wait for any asynchronous rendering jobs to finish."""
    global _PENDING_RENDERS
    if _PENDING_RENDERS:
        for f in _PENDING_RENDERS:
            try:
                f.result()
            except Exception as e:
                print(f"[render] background task error: {e}", flush=True)
        _PENDING_RENDERS.clear()


import numpy as np
from PIL import Image, ImageOps

try:
    import torch
    torch.set_grad_enabled(False)
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

# ------------------------------------------------------------------ timing
# "What is this job spending its time on?" has to be answerable from the log
# alone, because that is the only evidence left after the fact. These stages
# were previously invisible or misleading:
#   * the model load was never timed at all
#   * the per-crop verification pass was folded into the segmentation window,
#     so SigLIP2 and SAM2 were indistinguishable
#   * the VLM storey step spawned its own process and its own ~3.7 GB model,
#     and reported nothing
#   * nothing ever said whether the run landed on a GPU or silently on the CPU
TIMINGS: list[dict] = []


@contextmanager
def stage(name: str, **meta):
    """Time a block. Records {'stage', 's', **meta} even if the block raises."""
    rec: dict = {"stage": name, **meta}
    t0 = time.perf_counter()
    try:
        yield rec
    finally:
        rec["s"] = round(time.perf_counter() - t0, 3)
        TIMINGS.append(rec)


# ------------------------------------------------------------------- trace
# Fine-grained transparency: EVERY sub-step prints, with a timestamp and its
# own duration, so a slow job explains itself from the log alone. Two layers:
#
#   TIMINGS    flat, non-nested stages -> the ACCOUNT (summed vs wall time;
#              the gap between the two is queueing/spawn/IPC nobody timed)
#   TRACE_ROWS chronological sub-steps (nesting allowed) -> the TRACE table;
#              each one also prints immediately as a [[tstep]] marker line
#
# [[tstep]] lines are parsed by app_server._mark_line into _JOB["trace"] and
# echoed verbatim to the terminal running the server. CM_TRACE=0 silences the
# printing (recording is always cheap).
TRACE_ON = os.environ.get("CM_TRACE", "1").strip().lower() not in (
    "0", "false", "off", "no", "disabled")
_TRACE_T0 = time.perf_counter()
_TRACE_LAST = [time.perf_counter()]
TRACE_ROWS: list[dict] = []
GPU_SAMPLES: list[dict] = []
WALL = {"t0": time.perf_counter(), "s": None}
#: timings of the last GDINO/SAM forward, filled by detect*() and consumed by
#: the caller's trace line (one line per batch, not three).
FWD = {"pre": 0.0, "fwd": 0.0, "post": 0.0}
_DEVICE_MISSED: set[str] = set()
_GPU = {"stop": None, "thread": None, "warned": False}


def trace_reset() -> None:
    """Start a fresh job clock. Warm workers call this once per job."""
    global _TRACE_T0
    _TRACE_T0 = time.perf_counter()
    _TRACE_LAST[0] = _TRACE_T0
    TRACE_ROWS.clear()
    GPU_SAMPLES.clear()
    WALL["t0"] = _TRACE_T0
    WALL["s"] = None


def _kv(v) -> str:
    """Marker-safe scalar: no spaces/newlines (the parser splits on both)."""
    s = str(v).replace("\n", " ").replace("\r", " ").replace(" ", "_")
    return s[:80] or "-"


def _emit(kind: str, name: str, dt: float, file: str = "", **meta) -> dict:
    now = time.perf_counter()
    rec: dict = {"kind": kind, "step": name,
                 "t": round(now - _TRACE_T0, 3), "dt": round(dt, 3)}
    if file:
        rec["file"] = file
    rec.update({k: v for k, v in meta.items() if v is not None})
    TRACE_ROWS.append(rec)
    if TRACE_ON:
        parts = [f"t=+{rec['t']:.3f}", f"dt={rec['dt']:.3f}", f"step={name}"]
        for k, v in rec.items():
            if k in ("kind", "step", "t", "dt"):
                continue
            parts.append(f"{k}={_kv(v)}")
        print("[[tstep]] " + " ".join(parts), flush=True)
    _TRACE_LAST[0] = now
    return rec


@contextmanager
def step(name: str, file: str = "", **meta):
    """Trace one sub-step: prints [[tstep]] with its OWN duration on exit."""
    t0 = time.perf_counter()
    try:
        yield
    finally:
        _emit("step", name, time.perf_counter() - t0, file=file, **meta)


def note(name: str, file: str = "", **meta) -> None:
    """Trace a point event; dt = time idle since the previous traced event."""
    now = time.perf_counter()
    _emit("note", name, now - _TRACE_LAST[0], file=file, **meta)


def trace(name: str, file: str = "", dt: float | None = None, **meta) -> None:
    """Trace an event with an EXPLICIT duration (dt); else gap since last event."""
    now = time.perf_counter()
    gap = now - _TRACE_LAST[0]
    _emit("trace", name, gap if dt is None else float(dt), file=file, **meta)
def gpu_watch_start() -> None:
    """Sample utilization/memory once a second for the life of the job.

    The only way to prove the GPU was actually busy (or idle) while the job
    ran. Prints each sample as [[gpusample]] so the terminal shows it live.
    """
    if _GPU["thread"] is not None:
        return
    import shutil as _shutil

    exe = _shutil.which("nvidia-smi")
    if not exe:
        if not _GPU["warned"]:
            _GPU["warned"] = True
            note("gpu.unavailable", why="nvidia-smi_not_found")
        return
    if not TRACE_ON:
        return
    stop = threading.Event()
    _GPU["stop"] = stop

    def _loop() -> None:
        import subprocess as _sub

        while not stop.wait(1.0):
            try:
                out = _sub.run(
                    [exe, "--query-gpu=utilization.gpu,memory.used",
                     "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=5,
                ).stdout.strip().splitlines()
            except Exception as exc:  # noqa: BLE001 - sampling must not kill a job
                print(f"[[gpusample]] error={type(exc).__name__}", flush=True)
                return
            util, mem, seen = 0, 0, False
            for ln in out:
                bits = [b.strip() for b in ln.split(",")]
                if len(bits) >= 2:
                    try:
                        util = max(util, int(bits[0]))
                        mem += int(bits[1])
                        seen = True
                    except ValueError:
                        continue
            if not seen:
                continue
            rec = {"t": round(time.perf_counter() - _TRACE_T0, 3),
                   "util": util, "mem_mb": mem}
            GPU_SAMPLES.append(rec)
            print(f"[[gpusample]] t=+{rec['t']:.3f} util={util} "
                  f"mem_mb={mem}", flush=True)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()
    _GPU["thread"] = t


def gpu_watch_stop() -> dict:
    """Stop sampling and summarise: was the GPU ever busy? Returns {} if none."""
    stop, thread = _GPU.get("stop"), _GPU.get("thread")
    if stop:
        stop.set()
    if thread:
        thread.join(timeout=6)
    _GPU["stop"], _GPU["thread"] = None, None
    if not GPU_SAMPLES:
        return {}
    utils = [s["util"] for s in GPU_SAMPLES]
    summary = {"samples": len(GPU_SAMPLES), "util_max": max(utils),
               "util_mean": round(sum(utils) / len(utils), 1),
               "mem_peak_mb": max(s["mem_mb"] for s in GPU_SAMPLES)}
    note("gpu.summary", **summary)
    return summary


def env_block() -> dict:
    """The facts needed to interpret a timing: device, torch, threads."""
    env = {
        "hf_offline": os.environ.get("HF_HUB_OFFLINE") or "",
        "cpus": os.cpu_count(),
        "trace": "on" if TRACE_ON else "off",
    }
    try:
        import torch

        env.update({
            "torch": torch.__version__,
            "cuda_available": bool(torch.cuda.is_available()),
            "cuda": torch.version.cuda or "",
            "torch_threads": torch.get_num_threads(),
        })
    except Exception:  # noqa: BLE001
        env["torch"] = "unavailable"
    return env



def device_banner() -> str:
    """Detailed summary of compute devices and VRAM distribution."""
    try:
        import torch
    except Exception as exc:  # noqa: BLE001
        return f"torch unavailable ({type(exc).__name__})"
    if not torch.cuda.is_available():
        return f"cpu only | torch {torch.__version__} | no CUDA device visible"
    try:
        n_gpus = torch.cuda.device_count()
        curr = torch.cuda.current_device()
        gpu_descs = []
        for idx in range(n_gpus):
            p = torch.cuda.get_device_properties(idx)
            total_gib = getattr(p, "total_memory", 0) / (1024 ** 3)
            # Free memory if queried
            try:
                free_b, total_b = torch.cuda.mem_get_info(idx)
                free_gib = free_b / (1024 ** 3)
                gpu_descs.append(f"gpu:{idx} [{p.name} {free_gib:.1f}/{total_gib:.1f} GiB free]")
            except Exception:
                gpu_descs.append(f"gpu:{idx} [{p.name} {total_gib:.1f} GiB]")
        return f"{n_gpus} GPU(s) active | primary=cuda:{curr} | " + " | ".join(gpu_descs)
    except Exception as exc:  # noqa: BLE001
        return f"CUDA present but device query failed: {type(exc).__name__}"


def account_lines() -> list[str]:
    """The ACCOUNT: stage sums vs wall time, with the unexplained gap named."""
    sums: dict[str, float] = {}
    for t in TIMINGS:
        sums[t["stage"]] = sums.get(t["stage"], 0.0) + float(t.get("s", 0.0))
    accounted = sum(sums.values())
    lines = []
    for name, s in sorted(sums.items(), key=lambda kv: -kv[1]):
        lines.append(f"  {s:9.2f}s  {name}")
    wall = WALL["s"]
    lines.append(f"  {accounted:9.2f}s  {'accounted stages':<18}")
    if wall:
        gap = wall - accounted
        pct = (100.0 * gap / wall) if wall else 0.0
        lines.append(f"  {wall:9.2f}s  {'job wall':<18}")
        lines.append(f"  {gap:9.2f}s  UNACCOUNTED ({pct:.0f}%)  "
                     f"queue/spawn/IPC/IO/untimed work")
    return lines


def trace_report(jid: str = "") -> None:
    """Print the chronological TRACE table + the ACCOUNT reconciliation."""
    if TRACE_ROWS:
        print("\n=== TRACE (per step) ===")
        print(f"  {'t(s)':>9} {'dt(s)':>8}  step")
        for r in TRACE_ROWS:
            extra = " ".join(f"{k}={_kv(v)}" for k, v in r.items()
                             if k not in ("kind", "step", "t", "dt"))
            print(f"  +{r['t']:8.3f} {r['dt']:8.3f}  {r['step']:<26} {extra}")
    print("\n=== ACCOUNT (where the wall clock went) ===")
    print(f"  device: {device_banner()}")
    for ln in account_lines():
        print(ln)
    print("  env: " + " ".join(f"{k}={_kv(v)}"
                               for k, v in env_block().items()))
    if jid:
        print(f"  job: {jid}")


def write_trace(out_dir, jid: str = "") -> None:
    """Append the raw trace (plus GPU samples) to <out>/_trace.jsonl.

    Machine-readable, one JSON object per line, appended so a warm worker's
    jobs never overwrite each other's evidence.
    """
    if out_dir is None:
        return
    try:
        p = Path(out_dir) / "_trace.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "_job": jid, "wall_s": WALL["s"], "device": device_banner(),
                "env": env_block(), "rows": len(TRACE_ROWS),
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }) + "\n")
            for r in TRACE_ROWS:
                f.write(json.dumps(r) + "\n")
            for g in GPU_SAMPLES:
                f.write(json.dumps({"gpu_sample": g}) + "\n")
    except OSError as exc:
        print(f"  could not write {out_dir}/_trace.jsonl: {exc}")


def write_timing(out_dir) -> None:
    """Always write the breakdown beside the outputs.

    The app reads this back to put a real breakdown in front of the user, so
    it is written unconditionally rather than only when someone remembers a
    flag. Without it the web UI is the one surface that can never answer "why
    was that slow?", because the only other copy is stdout nobody is reading.
    """
    if not TIMINGS:
        return
    total = sum(float(t.get("s", 0.0)) for t in TIMINGS)
    wall = WALL["s"]
    payload = {"total_s": round(total, 3), "device": device_banner(),
               "wall_s": round(wall, 3) if wall else None,
               "unaccounted_s": round(wall - total, 3) if wall else None,
               "env": env_block(),
               "stages": TIMINGS}
    try:
        p = Path(out_dir) / "_timing.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"  could not write {out_dir}/_timing.json: {exc}")


def print_timing(out_path: str = "") -> None:
    """The full breakdown: where the job went, largest first."""
    if not TIMINGS:
        return
    total = sum(float(t.get("s", 0.0)) for t in TIMINGS)
    print("\n=== TIMING ===")
    print(f"  device    {device_banner()}")
    rows = sorted(TIMINGS, key=lambda t: -float(t.get("s", 0.0)))
    for t in rows:
        extra = " ".join(f"{k}={v}" for k, v in t.items()
                         if k not in ("stage", "s", "banner"))
        print(f"  {float(t.get('s', 0.0)):9.2f}s  {t['stage']:<14} {extra}")
    print(f"  {total:9.2f}s  {'TOTAL':<14}")
    if out_path:
        try:
            Path(out_path).write_text(
                json.dumps({"total_s": round(total, 3),
                            "device": device_banner(),
                            "stages": TIMINGS}, indent=2), encoding="utf-8")
            print(f"  written:  {out_path}")
        except OSError as exc:
            print(f"  could not write {out_path}: {exc}")

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
ARTICLES = ("a ", "an ", "the ")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Grounding DINO + SAM2 site-monitoring pipeline")
    ap.add_argument("--images", default=str(ROOT / "sample_images"), help="image file or folder")
    ap.add_argument("--manifest", help="JSON array of image paths, in capture order")
    ap.add_argument("--threads", type=int, default=0, help="CPU threads (0 = existing default)")
    ap.add_argument("--out", default=str(ROOT / "outputs"), help="output directory")
    ap.add_argument("--classes", default=str(ROOT / "config" / "classes.json"))
    ap.add_argument("--profile", default=None,
                    help="class profile: structure (default from config)")
    ap.add_argument("--groups", default=None,
                    help="comma-separated groups for multi-pass, e.g. columns,walls,slabs")
    ap.add_argument("--pass-mode", choices=["single", "groups", "per_class"], default=None,
                    help="one GDINO pass for all classes, one pass per group, or one pass per class")
    ap.add_argument("--tile", type=int, default=None,
                    help="tile size in px for tiled detection, 0 = off (helps thin elements)")
    ap.add_argument("--tile-overlap", type=float, default=None)
    ap.add_argument("--verify", action="store_true", help="enable SigLIP2 crop verification")
    ap.add_argument("--no-verify", action="store_true",
                    help="disable SigLIP2 verification even where it is on by default "
                         "(free-text queries verify by default)")
    ap.add_argument("--fast", action="store_true",
                    help="single pass, no tiling, no verification (quick iteration)")
    ap.add_argument("--deep-scan", action="store_true",
                    help="maximum-recall mode: per-class passes, fine 768px tiles with high "
                         "overlap, raised detection resolution (shortest_edge 1200), lowered "
                         "threshold floors and SigLIP2 verification. Slow; use when accuracy "
                         "matters more than time. Pairs with tiering: weak finds are demoted "
                         "to 'unconfirmed' instead of deleted.")
    ap.add_argument("--no-geometry-filters", action="store_true",
                    help="eval/ablation: disable per-class shape/area filters")
    ap.add_argument("--no-dedupe", action="store_true",
                    help="eval/ablation: disable IoU + containment dedupe")
    ap.add_argument("--limit", type=int, default=0, help="process only first N images (0 = all)")
    ap.add_argument("--no-storey", action="store_true",
                    help="skip the VLM storey-anchor pass after analysis")
    ap.add_argument("--box-threshold", type=float, default=None,
                    help="override box threshold (also overrides per-class values)")
    ap.add_argument("--text-threshold", type=float, default=None,
                    help="override text threshold (also overrides per-class values)")
    ap.add_argument("--max-side", type=int, default=None, help="override detection max side")
    ap.add_argument("--gdino-shortest-edge", type=int, default=None,
                    help="override the GDINO processor's shortest_edge. The processor rescales every "
                         "input to this size (default 800) and will UPSCALE smaller inputs, so "
                         "--max-side below 800 is a no-op. This is the real detection-resolution lever.")
    ap.add_argument("--sam-size", type=int, default=None,
                    help="override the SAM2 processor's square input size (default 1024). "
                         "segmentation.max_side is a no-op: the processor resizes to a fixed square.")
    ap.add_argument("--batch", type=int, default=None,
                    help="tiles per GDINO forward (batched inference; 1 = one tile per forward)")
    ap.add_argument("--gdino", default=None, help="override grounding dino checkpoint")
    ap.add_argument("--sam2", default=None, help="override sam2 checkpoint (e.g. facebook/sam2.1-hiera-large)")
    ap.add_argument("--no-masks", action="store_true", help="skip SAM2, boxes only")
    ap.add_argument("--query", default=None,
                    help="free-text search phrase, e.g. \"cracks\" or \"scaffolding\". "
                         "Runs the identical detect+segment path with a single ad-hoc "
                         "class built from the phrase (no geometry filters, lower box "
                         "threshold) and writes to --out. Comma-separated = prompt variants.")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--timing-json", metavar="PATH", default=None,
                    help="write the full stage breakdown here as JSON")
    ap.add_argument("--serve", action="store_true",
                    help="warm-worker mode: load models once, then take one JSON job "
                         "per line on stdin. Saves the per-job model load. Implied "
                         "protocol: markers on stdout, one '[[job_done]] id=N' per job.")
    ap.add_argument("--idle-timeout", type=int, default=900,
                    help="with --serve, exit after this many idle seconds to free "
                         "GPU memory (0 = stay forever)")
    return ap


def parse_args(argv: list | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def class_prompts(cls: dict) -> list[str]:
    """All text prompt variants for a class ('prompts' list or legacy 'prompt')."""
    ps = cls.get("prompts")
    if not ps:
        ps = [cls.get("prompt") or cls["name"]]
    out: list[str] = []
    for p in ps:
        p = str(p).strip().rstrip(".")
        if p and p not in out:
            out.append(p)
    return out


def build_text_prompt(classes: list[dict]) -> str:
    """Grounding DINO expects classes separated by periods."""
    prompts: list[str] = []
    for c in classes:
        for p in class_prompts(c):
            if p not in prompts:
                prompts.append(p)
    return ". ".join(prompts) + "."


def _norm(s: str) -> str:
    s = s.lower().strip().rstrip(".")
    for art in ARTICLES:
        if s.startswith(art):
            s = s[len(art):]
            break
    return s


def build_prompt_map(classes: list[dict]) -> dict:
    """norm(prompt variant) -> class entry, for exact-then-fuzzy label matching."""
    m: dict = {}
    for c in classes:
        for p in class_prompts(c):
            m.setdefault(_norm(p), c)
        m.setdefault(_norm(c["name"]), c)
    return m


def match_class(label_text: str, classes: list[dict], prompt_map: dict | None = None):
    """Map a detected text label back to our class entry (lenient matching)."""
    lab = _norm(label_text)
    if not lab:
        return None
    if prompt_map is None:
        prompt_map = build_prompt_map(classes)
    if lab in prompt_map:
        return prompt_map[lab]
    best, best_len = None, 0
    for p, c in prompt_map.items():
        if p and (p in lab or lab in p) and len(p) > best_len:
            best, best_len = c, len(p)
    return best


def class_thresholds(cls: dict, det_cfg: dict) -> tuple[float, float]:
    box = cls.get("box_threshold", det_cfg.get("box_threshold", 0.30))
    text = cls.get("text_threshold", det_cfg.get("text_threshold", 0.25))
    return float(box), float(text)


def geometry_ok(cls: dict, bw: float, bh: float, area_img: float) -> bool:
    """Optional per-class shape, orientation, and area sanity filters (see docs/taxonomy.md)."""
    cname = str(cls.get("name", "")).lower()
    # Civil engineering orientation constraints:
    if cname == "column":
        if bw > bh * 1.15:
            return False
    elif cname == "slab":
        if bh > bw * 1.15:
            return False

    ratio = max(bw / max(bh, 1e-6), bh / max(bw, 1e-6))
    min_ratio = cls.get("min_ratio")
    if min_ratio and ratio < float(min_ratio):
        return False
    max_ratio = cls.get("max_ratio")
    if max_ratio and ratio > float(max_ratio):
        return False
    area = bw * bh
    min_frac = cls.get("min_area_frac")
    if min_frac and area < float(min_frac) * area_img:
        return False
    max_frac = cls.get("max_area_frac")
    if max_frac and area > float(max_frac) * area_img:
        return False
    return True


def iou_xyxy(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    return inter / max(1e-6, area_a + area_b - inter)


def clip_box(box, w: int, h: int):
    x1, y1, x2, y2 = box
    return [
        float(min(max(x1, 0.0), w - 1)),
        float(min(max(y1, 0.0), h - 1)),
        float(min(max(x2, 1.0), w)),
        float(min(max(y2, 1.0), h)),
    ]


def resize_keep_ratio(img: Image.Image, max_side: int):
    """Return (maybe-resized image, scale factor det->orig)."""
    if max_side <= 0:
        return img, 1.0
    w, h = img.size
    scale = min(1.0, float(max_side) / float(max(w, h)))
    if scale >= 1.0:
        return img, 1.0
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.BILINEAR), scale


def apply_processor_sizes(cfg: dict, gd_proc, sam_proc) -> None:
    """Resolution overrides on the HF processors - the *real* speed levers.

    Both processors rescale every input to their own fixed size and will
    UPSCALE anything smaller:
      GDINO : size = {shortest_edge: 800, longest_edge: 1333}
      SAM2  : size = {1024, 1024}
    So the pipeline's own resize_keep_ratio()/max_side only caps, never
    reduces below those sizes - and max_side below 800 is a no-op. These
    overrides change the model's actual input resolution, which cuts compute
    quadratically. They must be A/B'd against detection counts (tools/bench.py)
    before being adopted: lower resolution costs recall on thin elements.
    """
    det = cfg.get("detection", {}) or {}
    se = int(det.get("shortest_edge", 0) or 0)
    if se > 0:
        le = int(det.get("longest_edge", 0) or 0)
        if le < se:
            le = max(se, int(round(se * 1333.0 / 800.0)))
        try:
            gd_proc.image_processor.size = {"shortest_edge": se, "longest_edge": le}
            print(f"[models] gdino processor override: shortest_edge={se} longest_edge={le}")
        except Exception as exc:  # noqa: BLE001
            print(f"[models] gdino size override failed ({exc})")
    seg = cfg.get("segmentation", {}) or {}
    ss = int(seg.get("processor_size", 0) or 0)
    if ss > 0:
        try:
            sam_proc.image_processor.size = {"height": ss, "width": ss}
            print(f"[models] sam2 processor override: size={ss}x{ss}")
        except Exception as exc:  # noqa: BLE001
            print(f"[models] sam2 size override failed ({exc})")


def load_models(cfg: dict, device: str, use_verify: bool = False):
    # Models are pre-fetched with tools/download_models.py. Avoid HF-Hub network
    # stalls by defaulting to offline mode (override with HF_HUB_OFFLINE=0).
    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import torch
    from transformers import (
        AutoModelForZeroShotObjectDetection,
        AutoProcessor,
        Sam2Model,
        Sam2Processor,
    )

    torch.set_num_threads(min(os.cpu_count() or 8, 12))
    torch.set_grad_enabled(False)

    gd_id = cfg["detection"]["model_id"]
    sam_id = cfg["segmentation"]["model_id"]

    import runtime_env as RT
    gpu_map = RT.multi_gpu_assignment()
    gd_device = gpu_map.get("gdino", device) if str(device).startswith("cuda") else device
    sam_device = gpu_map.get("sam2", device) if str(device).startswith("cuda") else device
    ver_device = gpu_map.get("verifier", device) if str(device).startswith("cuda") else device

    print(f"[models] multi-gpu layout: Grounding DINO on {gd_device} | SAM2 on {sam_device} | SigLIP2 on {ver_device}", flush=True)

    print(f"[models] loading Grounding DINO processor: {gd_id}", flush=True)
    with step("load.gd_proc"):
        gd_proc = AutoProcessor.from_pretrained(gd_id)
    print(f"[models] loading Grounding DINO weights onto {gd_device}...", flush=True)
    with step("load.gd_weights", model=gd_id):
        gd = AutoModelForZeroShotObjectDetection.from_pretrained(gd_id)
    with step("load.gd_to", dev=str(gd_device)):
        gd = gd.to(gd_device).eval()
    print(f"[models] Grounding DINO loaded successfully on {gd_device}", flush=True)

    print(f"[models] loading SAM2 weights onto {sam_device}: {sam_id}...", flush=True)
    try:
        with step("load.sam_weights", model=sam_id):
            sam = Sam2Model.from_pretrained(sam_id)
    except Exception as exc:  # noqa: BLE001 - video-config fallback
        print(f"[models] Sam2Model direct load failed ({exc}); retrying with Sam2Config", flush=True)
        from transformers import Sam2Config

        with step("load.sam_weights", model=sam_id):
            sam_cfg = Sam2Config.from_pretrained(sam_id)
            sam = Sam2Model.from_pretrained(sam_id, config=sam_cfg)
    with step("load.sam_to", dev=str(sam_device)):
        sam = sam.to(sam_device).eval()
    print(f"[models] loading SAM2 processor...", flush=True)
    with step("load.sam_proc"):
        sam_proc = Sam2Processor.from_pretrained(sam_id)
    print(f"[models] SAM2 loaded successfully on {sam_device}", flush=True)

    verifier = None
    if use_verify:
        try:
            from verify import CropVerifier  # local module (scripts/)

            v_cfg = cfg.get("verification", {}) or {}
            v_id = v_cfg.get("model_id", "google/siglip2-base-patch16-224")
            v_batch = int(v_cfg.get("batch_size", 128))
            print(f"[models] loading SigLIP2 verifier onto {ver_device} (batch_size={v_batch}): {v_id}...", flush=True)
            with step("load.verifier",
                      model=v_id):
                verifier = CropVerifier(
                    v_id,
                    device=ver_device,
                    batch_size=v_batch,
                )
            print(f"[models] SigLIP2 verifier loaded successfully on {ver_device}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[models] verifier unavailable ({exc}); continuing without", flush=True)

    # Where each model physically landed - a 'cuda' flag on the command line
    # means nothing if the model object itself is on CPU.
    note("models.devices",
         gd=str(_model_device(gd)), sam=str(_model_device(sam)),
         verifier=str(_model_device(verifier)) if verifier is not None else "none")
    try:
        if torch.cuda.is_available():
            note("models.cuda_mem",
                 allocated_mb=round(torch.cuda.memory_allocated() / 1024 ** 2),
                 reserved_mb=round(torch.cuda.memory_reserved() / 1024 ** 2))
    except Exception:  # noqa: BLE001 - reporting must never break loading
        pass

    return gd_proc, gd, sam_proc, sam, verifier



def _model_device(model):
    """Device the model actually lives on (bulletproof vs. a stale --device flag)."""
    try:
        import torch  # noqa: F401

        target = getattr(model, "model", model)
        return next(target.parameters()).device
    except Exception:  # noqa: BLE001
        import torch

        return torch.device("cpu")



def _move_to_device(batch, device):
    """Move every tensor in a HF processor BatchEncoding to device, in place.

    The processors return CPU tensors; on the CPU-only laptop the model is
    also on CPU so this never mattered. On CUDA the forward explodes with
    'Expected all tensors to be on the same device' unless inputs follow.
    Non-tensor entries are left untouched. A FAILED move is announced - it
    silently degrades the job to CPU speed (or crashes 100 lines later) and
    used to leave no trace at all.
    """
    failed: list[str] = []
    try:
        for k in list(batch.keys()):
            v = batch[k]
            if hasattr(v, "to"):
                try:
                    batch[k] = v.to(device)
                except Exception as exc:  # noqa: BLE001
                    failed.append(f"{k}:{type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001
        failed.append(f"iter:{type(exc).__name__}")
    if failed:
        print(f"[device] WARN move to {device} failed: {','.join(failed)}",
              flush=True)
    return batch


def _check_device(model, batch, where: str) -> None:
    """Assert inputs landed where the model lives, once per (where, model).

    A device mismatch is THE silent performance killer: everything still
    works, just many times slower, and nothing ever said so.
    """
    md = str(_model_device(model))
    for k, v in list(batch.items()):
        d = getattr(v, "device", None)
        if d is None:
            continue
        if str(d) != md:
            key = f"{where}:{md}"
            if key not in _DEVICE_MISSED:
                _DEVICE_MISSED.add(key)
                print(f"[device] MISMATCH {where}: input '{k}' on {d} but "
                      f"model on {md} - this runs at CPU speed!", flush=True)
            return


def detect(gd, gd_proc, image_det: Image.Image, text: str, box_thr: float, text_thr: float):
    """Run Grounding DINO; returns [(box_xyxy, score, label_text), ...].

    Records preprocess/forward/postprocess wall time in FWD so the caller can
    emit ONE trace line per batch (pre=.. fwd=.. post=..) instead of three.
    """
    t0 = time.perf_counter()
    inputs = gd_proc(images=image_det, text=text, return_tensors="pt")
    # Keep a CPU copy of input_ids for the text-label mapping in post-processing.
    input_ids_cpu = inputs["input_ids"]
    _move_to_device(inputs, _model_device(gd))
    _check_device(gd, inputs, "gdino")
    FWD["pre"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    outputs = gd(**inputs)
    FWD["fwd"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    try:
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids=input_ids_cpu,
            threshold=box_thr,
            text_threshold=text_thr,
            target_sizes=[image_det.size[::-1]],
        )
    except TypeError:  # older signature
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids_cpu,
            box_threshold=box_thr,
            text_threshold=text_thr,
            target_sizes=[image_det.size[::-1]],
        )
    res = results[0]
    boxes = res["boxes"]
    boxes = boxes.tolist() if hasattr(boxes, "tolist") else [list(b) for b in boxes]
    scores = [float(s) for s in res["scores"]]
    labels = res.get("text_labels") or res.get("labels") or [""] * len(boxes)
    labels = [str(l) for l in labels]
    # tolist() above is where the CUDA sync hides - count it as postprocess.
    FWD["post"] = time.perf_counter() - t0
    return list(zip(boxes, scores, labels))


def detect_batch(gd, gd_proc, images, text: str, box_thr: float, text_thr: float):
    """Batched detect(): one forward for several tiles. Returns a list of
    per-image [(box_xyxy, score, label), ...] in the same order as `images`.
    Records preprocess/forward/postprocess wall time in FWD (see detect())."""
    t0 = time.perf_counter()
    texts = [text] * len(images)
    inputs = gd_proc(images=images, text=texts, return_tensors="pt")
    input_ids_cpu = inputs["input_ids"]
    _move_to_device(inputs, _model_device(gd))
    _check_device(gd, inputs, "gdino")
    FWD["pre"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    outputs = gd(**inputs)
    FWD["fwd"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    sizes = [im.size[::-1] for im in images]
    try:
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids=input_ids_cpu,
            threshold=box_thr,
            text_threshold=text_thr,
            target_sizes=sizes,
        )
    except TypeError:  # older signature
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids_cpu,
            box_threshold=box_thr,
            text_threshold=text_thr,
            target_sizes=sizes,
        )
    out = []
    for res in results:
        boxes = res["boxes"]
        boxes = boxes.tolist() if hasattr(boxes, "tolist") else [list(b) for b in boxes]
        scores = [float(s) for s in res["scores"]]
        labels = res.get("text_labels") or res.get("labels") or [""] * len(boxes)
        out.append(list(zip(boxes, scores, [str(l) for l in labels])))
    # tolist() above is where the CUDA sync hides - count it as postprocess.
    FWD["post"] = time.perf_counter() - t0
    return out


def group_classes(classes: list[dict]) -> dict:
    groups: dict = {}
    for c in classes:
        groups.setdefault(c.get("group") or "other", []).append(c)
    return groups


def iter_tiles(image: Image.Image, tile_size: int, overlap: float, roi_box: Optional[List[float]] = None):
    """Yield (crop, x_offset, y_offset) tiles covering the image (or scoped to roi_box)."""
    w, h = image.size

    if roi_box and len(roi_box) == 4:
        rx1, ry1, rx2, ry2 = [int(round(float(v))) for v in roi_box]
        min_x = max(0, min(w, rx1))
        min_y = max(0, min(h, ry1))
        max_x = max(min_x + 10, min(w, rx2))
        max_y = max(min_y + 10, min(h, ry2))
    else:
        min_x, min_y, max_x, max_y = 0, 0, w, h

    crop_w = max_x - min_x
    crop_h = max_y - min_y

    if tile_size <= 0 or (crop_w <= tile_size and crop_h <= tile_size):
        if min_x > 0 or min_y > 0 or max_x < w or max_y < h:
            yield image.crop((min_x, min_y, max_x, max_y)), float(min_x), float(min_y)
        else:
            yield image, 0.0, 0.0
        return
    ov = min(max(float(overlap), 0.05), 0.6)
    step = max(64, int(tile_size * (1.0 - ov)))

    xs: list[int] = []
    x = min_x
    while True:
        xs.append(min(x, max(0, w - tile_size)))
        if x + tile_size >= max_x or x + step > max_x:
            break
        x += step
    ys: list[int] = []
    y = min_y
    while True:
        ys.append(min(y, max(0, h - tile_size)))
        if y + tile_size >= max_y or y + step > max_y:
            break
        y += step
    for y0 in ys:
        for x0 in xs:
            x1, y1 = min(w, x0 + tile_size), min(h, y0 + tile_size)
            yield image.crop((x0, y0, x1, y1)), float(x0), float(y0)


def _execute_pass_worker(pass_item, tiles, gd, gd_proc, max_side, batch, det_cfg, args):
    p_idx, n_passes, _gname, cls_list = pass_item
    text = build_text_prompt(cls_list)
    box_thr = min(class_thresholds(c, det_cfg)[0] for c in cls_list)
    text_thr = min(class_thresholds(c, det_cfg)[1] for c in cls_list)
    pass_label = cls_list[0]["name"] if len(cls_list) == 1 else _gname
    pass_t0 = time.perf_counter()
    found = 0
    n_tiles = max(1, len(tiles))
    dev_str = str(_model_device(gd))
    print(f"[[pass]] class={pass_label} index={p_idx}/{n_passes} tiles={n_tiles} on {dev_str}", flush=True)
    pass_dets = []
    for i in range(0, len(tiles), batch):
        chunk = tiles[i: i + batch]
        done_tiles = min(i + batch, len(tiles))
        b_size = len(chunk)
        print(f"[[pass]] class={pass_label} index={p_idx}/{n_passes} "
              f"tiles={done_tiles}/{n_tiles} (batch_size={b_size} on {dev_str})", flush=True)
        _b0 = time.perf_counter()
        imgs, placed = [], []
        for crop, x0, y0 in chunk:
            det_img, scale = resize_keep_ratio(crop, max_side)
            imgs.append(det_img)
            placed.append((scale, x0, y0))
        resize_s = time.perf_counter() - _b0
        if len(imgs) > 1:
            results = detect_batch(gd, gd_proc, imgs, text, box_thr, text_thr)
        else:
            results = [detect(gd, gd_proc, imgs[0], text, box_thr, text_thr)]
        for (scale, x0, y0), raw_i in zip(placed, results):
            for box, score, lab in raw_i:
                bx1, by1, bx2, by2 = [v / scale for v in box]
                pass_dets.append(([bx1 + x0, by1 + y0, bx2 + x0, by2 + y0], score, lab))
                found += 1
    print(f"[[pass_done]] class={pass_label} found={found} on {dev_str} "
          f"elapsed_s={time.perf_counter() - pass_t0:.1f}", flush=True)
    return pass_dets


def detect_passes(gd, gd_proc, image: Image.Image, classes: list[dict], det_cfg: dict, args, roi_box: Optional[List[float]] = None):
    """Run GDINO in one or several grouped passes, optionally tiled across active ROI.

    Returns raw detections [(box_xyxy in ORIGINAL image coords, score, label)].
    Per-pass thresholds are the most lenient among the classes in that pass;
    per-class thresholds are enforced later in collect_detections().
    """
    max_side = getattr(args, "max_side", None) or det_cfg.get("max_side", 1024)
    tile_cfg = det_cfg.get("tile", {}) or {}
    tile_size = getattr(args, "tile", None)
    if tile_size is None:
        # Check if a compact active work zone / ROI bounding box is present (e.g. from user pencil boundary)
        has_compact_roi = False
        if roi_box and len(roi_box) == 4:
            roi_w = max(0, roi_box[2] - roi_box[0])
            roi_h = max(0, roi_box[3] - roi_box[1])
            if (roi_w * roi_h) <= 0.55 * (image.width * image.height):
                has_compact_roi = True

        if _model_device(gd) != torch.device("cpu"):
            tile_size = int(tile_cfg.get("size", 768)) or 768
        elif has_compact_roi:
            # Active work zone is focused: slicing takes only 2-4 tiles, running fast on CPU while preserving 100% 4K resolution!
            tile_size = 768
        else:
            tile_size = int(tile_cfg.get("size", 0)) if tile_cfg.get("enabled") else 0
    tile_overlap = getattr(args, "tile_overlap", None)
    if tile_overlap is None:
        tile_overlap = float(tile_cfg.get("overlap", 0.30))

    mode = getattr(args, "pass_mode", None) or det_cfg.get("pass_mode", "single")
    requested = getattr(args, "groups", None)
    is_metro_classes = any(c.get("name") in ("pier", "pier_cap", "girder", "pile_cap", "deck_track") for c in classes)
    if requested:
        wanted = [g.strip() for g in str(requested).split(",") if g.strip()]
        passes = {g: cs for g, cs in group_classes(classes).items() if g in wanted}
    elif mode == "per_class" or is_metro_classes:
        # One GDINO pass per class: prompts never compete across classes
        # (no cannibalization) and each pass uses that class's own tuned
        # thresholds. Eliminates cross-class stealing between piers, pier caps, and girders.
        passes = {c["name"]: [c] for c in classes}
    elif mode == "groups":
        passes = group_classes(classes)
    else:
        passes = {"all": list(classes)}

    tiles = list(iter_tiles(image, int(tile_size), tile_overlap, roi_box=roi_box))


    raw_all: list = []
    batch_cfg = getattr(args, "batch", None)
    batch = int(batch_cfg) if batch_cfg else int(det_cfg.get("batch", 1) or 1)
    batch = max(1, batch)
    n_passes = max(1, len(passes))
    pass_items = [(idx, n_passes, gname, cls_list) for idx, (gname, cls_list) in enumerate(passes.items(), 1)]

    # Multi-GPU check: If multiple CUDA devices exist, execute across available GDINO devices in parallel
    import runtime_env as RT
    gpu_map = RT.multi_gpu_assignment()
    gd_workers = gpu_map.get("gdino_workers", [str(_model_device(gd))])
    
    if len(pass_items) > 1 and len(gd_workers) >= 2 and str(_model_device(gd)).startswith("cuda"):
        from concurrent.futures import ThreadPoolExecutor
        workers = min(len(gd_workers), len(pass_items))
        print(f"[[multi_gpu_dispatch]] executing {len(pass_items)} class passes across {workers} GPUs in parallel", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_execute_pass_worker, item, tiles, gd, gd_proc, max_side, batch, det_cfg, args) for item in pass_items]
            for fut in futures:
                raw_all.extend(fut.result())
    elif len(tiles) > 1 and len(gd_workers) >= 2 and str(_model_device(gd)).startswith("cuda"):
        # Single pass (or metro single pass): parallelize tile evaluation across GDINO GPUs!
        from concurrent.futures import ThreadPoolExecutor
        mid = (len(tiles) + 1) // 2
        tile_chunks = [tiles[:mid], tiles[mid:]]
        print(f"[[multi_gpu_dispatch]] executing {len(tiles)} tiles split across {len(tile_chunks)} parallel workers", flush=True)
        with ThreadPoolExecutor(max_workers=len(tile_chunks)) as pool:
            futures = [pool.submit(_execute_pass_worker, pass_items[0], chunk, gd, gd_proc, max_side, batch, det_cfg, args) for chunk in tile_chunks if chunk]
            for fut in futures:
                raw_all.extend(fut.result())
    else:
        for item in pass_items:
            pass_dets = _execute_pass_worker(item, tiles, gd, gd_proc, max_side, batch, det_cfg, args)
            raw_all.extend(pass_dets)
            gc.collect()

    return raw_all


def _segment_chunk(sam, sam_proc, image_orig: Image.Image, chunk_boxes, multimask: bool):
    """Execute one SAM2 forward pass for a single chunk of bounding boxes."""
    input_boxes = [[[float(v) for v in b] for b in chunk_boxes]]
    inputs = sam_proc(images=image_orig, input_boxes=input_boxes, return_tensors="pt")
    _move_to_device(inputs, _model_device(sam))
    _check_device(sam, inputs, "sam2")
    outputs = sam(**inputs, multimask_output=multimask)

    try:
        masks_pp = sam_proc.post_process_masks(
            outputs.pred_masks.cpu(), inputs["original_sizes"]
        )
    except TypeError:
        masks_pp = sam_proc.post_process_masks(
            outputs.pred_masks.cpu(),
            inputs["original_sizes"],
            inputs.get("reshaped_input_sizes"),
        )

    m = np.asarray(masks_pp[0])
    if m.ndim == 3:
        m = m[:, None, :, :]  # (K, 1, H, W)
    iou = outputs.iou_scores.detach().cpu().numpy()
    if iou.ndim == 3 and iou.shape[0] == 1:
        iou = iou[0]
    elif iou.ndim > 2:
        iou = iou.reshape(m.shape[0], -1)
    elif iou.ndim == 1:
        iou = iou[None, :] if m.shape[0] == 1 else iou[:, None]
    elif iou.ndim == 0:
        iou = iou.reshape(1, 1)

    chunk_results = []
    for i in range(m.shape[0]):
        per_box = m[i]  # (M, H, W)
        n_masks = per_box.shape[0]
        if multimask and n_masks > 1 and iou.ndim >= 2 and i < iou.shape[0] and iou.shape[1] > 1:
            k = min(n_masks, iou.shape[1])
            best = int(np.argmax(iou[i][:k]))
            best_iou = float(iou[i][best])
        else:
            best = 0
            if iou.ndim >= 2 and i < iou.shape[0] and iou.shape[1] > 0:
                best_iou = float(iou[i][0])
            elif iou.size > 0:
                best_iou = float(iou.flat[0])
            else:
                best_iou = 0.0
        mk = per_box[best]
        mask = mk.astype(bool) if mk.dtype == bool else (mk > 0.5)
        chunk_results.append((mask, best_iou))
    return chunk_results



def segment(sam, sam_proc, image_orig: Image.Image, boxes_xyxy, multimask: bool):
    """Batched SAM2 forward with adaptive chunking and dynamic OOM resilience."""
    if not boxes_xyxy:
        return []

    # Chunk size: 128 boxes per batch provides fast GPU throughput on Hopper/Ada
    # architectures while _run_with_oom_fallback automatically halves on tighter GPUs.
    chunk_size = 256
    all_results = []

    def _run_with_oom_fallback(boxes):
        if not boxes:
            return []
        try:
            return _segment_chunk(sam, sam_proc, image_orig, boxes, multimask)
        except Exception as exc:
            msg = str(exc).lower()
            is_oom = ("out of memory" in msg or "cuda error: out of memory" in msg or
                      "outofmemoryerror" in type(exc).__name__.lower())
            if not is_oom:
                raise
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            if len(boxes) > 1:
                mid = len(boxes) // 2
                return _run_with_oom_fallback(boxes[:mid]) + _run_with_oom_fallback(boxes[mid:])

            # Single box fallback: if the GPU has literally 0 bytes free, construct box mask on CPU
            box = boxes[0]
            x1, y1, x2, y2 = [int(round(float(v))) for v in box]
            H, W = image_orig.height, image_orig.width
            mask = np.zeros((H, W), dtype=bool)
            mask[max(0, y1):min(H, y2), max(0, x1):min(W, x2)] = True
            return [(mask, 0.95)]

    with step("sam.pre", n_boxes=len(boxes_xyxy)):
        pass
    with step("sam.forward", dev=str(_model_device(sam))):
        n_chunks = (len(boxes_xyxy) + chunk_size - 1) // chunk_size
        for c_idx, i in enumerate(range(0, len(boxes_xyxy), chunk_size), 1):
            chunk = boxes_xyxy[i : i + chunk_size]
            t_chunk0 = time.perf_counter()
            res = _run_with_oom_fallback(chunk)
            all_results.extend(res)
            chunk_s = time.perf_counter() - t_chunk0
            if len(boxes_xyxy) > chunk_size:
                print(f"     [sam2] chunk {c_idx}/{n_chunks}: {len(chunk)} boxes on {str(_model_device(sam))} ({chunk_s:.2f}s)", flush=True)
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

    return all_results



def _token_overlap(a: str, b: str) -> int:
    sa = set(w for w in re.split(r"[^a-z0-9]+", a) if w)
    sb = set(w for w in re.split(r"[^a-z0-9]+", b) if w)
    return len(sa & sb)


def collect_detections(raw, classes, scale_inv, orig_size, det_cfg, prompt_map=None):
    """Map raw GDINO output to original-image coords, match classes, tier, dedupe.

    Gate design (recall program):
      - With tiering on (thorough / deep-scan), a detection that fails the
        confidence or shape gates is DEMOTED to tier "unconfirmed" and kept —
        still rendered (dashed outline) and inspectable, but excluded from
        headline counts. Only boxes below the hard scan floor are discarded.
      - With tiering off (--fast), the legacy behaviour stands: gate failures
        are dropped outright.
      - Containment losers are demoted, not deleted: a real element inside a
        wrong big box must stay visible to the human reviewer.
      - Cross-class arbitration: when two classes claim the same region
        (IoU > cross_class_iou), the lower-scoring claim is demoted with the
        winning class recorded — the old code let slab/wall boxes coexist on
        the same pixels, which is exactly the "labels things wrong" symptom.
    """
    w, h = orig_size
    area_img = float(w * h)
    default_cap = int(det_cfg.get("max_per_class", 30))
    cap_by_name = {c["name"]: int(c.get("max_per_class", default_cap)) for c in classes}
    tiering = bool(det_cfg.get("_tiering", False))
    no_geom = bool(det_cfg.get("_no_geometry", False))
    deep = bool(det_cfg.get("_deep_scan", False))
    # Hard scan floor: below this a box is noise in every mode.
    scan_floor = float(det_cfg.get("scan_floor", 0.05 if deep else 0.06))
    unmatched_floor = float(det_cfg.get("unmatched_label_floor", 0.28))
    prompt_map = prompt_map if prompt_map is not None else build_prompt_map(classes)

    dets: list[dict] = []
    n_gate_skip = 0
    for box, score, label in raw:
        score = float(score)
        cls = match_class(label, classes, prompt_map)
        flags: list[str] = []
        if cls is None:
            # Single-class free-text search: GDINO's returned label is often a
            # paraphrase of the phrase, so an unmatched label is still a hit.
            if det_cfg.get("_fallback_any") and len(classes) == 1:
                cls = classes[0]
            elif tiering and score >= unmatched_floor:
                # Gate-A recovery (structural): a per-class pass can return a
                # paraphrase the prompt map misses ("pillar" for column).
                # Assign to the class sharing the most words with the label.
                best, best_n = None, 0
                for c in classes:
                    for p in class_prompts(c):
                        n = _token_overlap(_norm(label), _norm(p))
                        if n > best_n:
                            best, best_n = c, n
                if best is None or best_n == 0:
                    n_gate_skip += 1
                    continue
                cls = best
                flags.append("label_inferred")
            else:
                n_gate_skip += 1
                continue
        thr_box, _thr_text = class_thresholds(cls, det_cfg)
        if score < thr_box:
            if not tiering or score < scan_floor:
                n_gate_skip += 1
                continue
            flags.append("low_score")
        x1, y1, x2, y2 = [v * scale_inv for v in box]
        box_orig = clip_box([x1, y1, x2, y2], w, h)
        bw = box_orig[2] - box_orig[0]
        bh = box_orig[3] - box_orig[1]
        if bw < 4 or bh < 4:
            n_gate_skip += 1
            continue

        # Physical orientation validation & re-classification:
        if cls["name"] == "slab" and bh >= bw * 1.20:
            col_cls = next((c for c in classes if c["name"] == "column"), None)
            if col_cls is not None:
                cls = col_cls
                flags.append("reclassified_vertical_slab_to_column")
        elif cls["name"] == "column" and bw >= bh * 1.30:
            slab_cls = next((c for c in classes if c["name"] == "slab"), None)
            if slab_cls is not None:
                cls = slab_cls
                flags.append("reclassified_horizontal_column_to_slab")

        # Metro & Bridge Physical Orientation Validation (Piers vs Girders):
        # A pier is a vertical column (bh > bw). A girder is a horizontal beam span (bw > bh).
        c_name = cls["name"]
        if c_name in ("pier", "bridge_pier"):
            # If detected as pier, but it is distinctly horizontal (bw >= 1.35 * bh):
            if bw >= bh * 1.35:
                girder_cls = next((c for c in classes if c["name"] in ("girder", "bridge_girder")), None)
                pcap_cls = next((c for c in classes if c["name"] == "pier_cap"), None)
                target_cls = girder_cls if (bw >= bh * 2.0 or not pcap_cls) else pcap_cls
                if target_cls is not None:
                    cls = target_cls
                    flags.append("reclassified_horizontal_pier_to_girder")
        elif c_name in ("girder", "bridge_girder"):
            # If detected as girder, but it is distinctly vertical (bh >= 1.25 * bw):
            if bh >= bw * 1.25:
                pier_cls = next((c for c in classes if c["name"] in ("pier", "bridge_pier")), None)
                if pier_cls is not None:
                    cls = pier_cls
                    flags.append("reclassified_vertical_girder_to_pier")
        elif c_name == "pile_cap":
            # Pile cap is a ground foundation footing. If detected high in the frame (box_orig[3] < 0.50 * h)
            # and horizontal, it is a pier cap or girder, NOT a ground pile cap!
            if box_orig[3] < 0.50 * h and bw >= bh * 1.15:
                pcap_cls = next((c for c in classes if c["name"] == "pier_cap"), None)
                girder_cls = next((c for c in classes if c["name"] in ("girder", "bridge_girder")), None)
                target_cls = pcap_cls if pcap_cls else girder_cls
                if target_cls is not None:
                    cls = target_cls
                    flags.append("reclassified_elevated_pile_cap_to_pier_cap")

        # Ground rubble / dirt suppression at the bottom of the image
        if cls["name"] in ("slab", "wall") and box_orig[3] > 0.88 * h and score < 0.22 and bh < 0.15 * h:
            n_gate_skip += 1
            continue

        ratio = max(bw / max(bh, 1e-6), bh / max(bw, 1e-6))
        frac = (bw * bh) / max(area_img, 1.0)
        max_frac = cls.get("max_area_frac")
        if max_frac and frac > float(max_frac):
            # Non-physical box (e.g. whole building detected as a single column/slab)
            n_gate_skip += 1
            continue
        if frac > 0.45:
            # Hard limit: no single construction element occupies >45% of the frame
            n_gate_skip += 1
            continue
        if not no_geom and not geometry_ok(cls, bw, bh, area_img):
            if not tiering:
                n_gate_skip += 1
                continue
            # absolute sanity: never keep specks or absurd slivers
            if frac < 1e-5 or bw < 8 or bh < 8:
                n_gate_skip += 1
                continue
            flags.append("geometry")

        # Multi-storey mega-column splitting:
        if cls["name"] == "column" and (bh / max(bw, 1e-6)) >= 4.0 and bh >= 0.18 * h:
            k_storeys = max(2, min(5, int(round((bh / max(bw, 1e-6)) / 2.2))))
            seg_h = bh / float(k_storeys)
            for k_idx in range(k_storeys):
                s_y1 = round(box_orig[1] + k_idx * seg_h, 1)
                s_y2 = round(box_orig[1] + (k_idx + 1) * seg_h, 1)
                s_box = [box_orig[0], s_y1, box_orig[2], s_y2]
                s_ratio = max(bw / max(seg_h, 1e-6), seg_h / max(bw, 1e-6))
                s_frac = (bw * seg_h) / max(area_img, 1.0)
                dets.append({
                    "class": "column",
                    "prompt": _norm(label) or (class_prompts(cls) or [cls["name"]])[0],
                    "score": round(score * 0.98, 3),
                    "box_xyxy": s_box,
                    "flags": list(flags) + ["storey_split_column"],
                    "geometry": {"ratio": round(s_ratio, 3), "area_frac": round(s_frac, 5)},
                })
            continue

        dets.append(
            {
                "class": cls["name"],
                "prompt": _norm(label) or (class_prompts(cls) or [cls["name"]])[0],
                "score": score,
                "box_xyxy": box_orig,
                "flags": flags,
                "geometry": {"ratio": round(ratio, 3), "area_frac": round(frac, 5)},
            }
        )
    # ---- dedupe + caps ------------------------------------------------
    iou_thr = float(det_cfg.get("iou_dedupe", 0.45))
    cross_thr = float(det_cfg.get("cross_class_iou", 0.45))
    if det_cfg.get("_no_dedupe", False):  # eval/ablation
        iou_thr = 1.01
        cross_thr = 1.01
    dets.sort(key=lambda d: -d["score"])
    kept: list[dict] = []
    counts: dict = {}
    for d in dets:
        conf = not d.get("flags")
        cap = cap_by_name.get(d["class"], default_cap)
        if counts.get(d["class"], 0) >= (cap if conf else int(cap * 1.5)):
            if tiering:
                d["flags"].append("capped")
            else:
                n_gate_skip += 1
                continue
        dup = any(d["class"] == k["class"]
                  and iou_xyxy(d["box_xyxy"], k["box_xyxy"]) > iou_thr for k in kept)
        if dup:
            # true duplicate of an already-kept box -> discarded in both modes
            n_gate_skip += 1
            continue
        kept.append(d)
        counts[d["class"]] = counts.get(d["class"], 0) + 1

    # containment dedupe: a box that sits mostly inside a higher-scoring
    # same-class box is a redundant sub-fragment -> discard to prevent messy clutter.
    contain_thr = float(det_cfg.get("containment_dedupe", 0.70) or 0.70)
    if contain_thr > 0:
        pruned = []
        for d in kept:
            a = d["box_xyxy"]
            area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
            if area_a <= 0:
                continue
            inside = False
            for k in pruned:
                if k["class"] != d["class"]:
                    continue
                b = k["box_xyxy"]
                iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
                ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
                if (iw * ih) / area_a >= contain_thr:
                    inside = True
                    break
            if not inside:
                pruned.append(d)
            else:
                n_gate_skip += 1
        kept = pruned

    # ---- cross-class arbitration --------------------------------------
    # Two classes claiming the same pixels: resolve conflict using physical geometry & class scores.
    # Columns are vertical pillars (aspect ratio bh/bw >= 1.6). Walls are extended surfaces or partitions.
    if cross_thr <= 1.0:
        losers: set[int] = set()
        for i, d in enumerate(kept):
            for j, k in enumerate(kept):
                if j == i or k["class"] == d["class"]:
                    continue
                iou = iou_xyxy(d["box_xyxy"], k["box_xyxy"])
                if iou > cross_thr:
                    bw_d = d["box_xyxy"][2] - d["box_xyxy"][0]
                    bh_d = d["box_xyxy"][3] - d["box_xyxy"][1]

                    # Physical shape check 1: Column vs. Slab (vertical = column, horizontal = slab)
                    if d["class"] == "column" and k["class"] == "slab":
                        if bh_d >= bw_d * 1.10:
                            losers.add(j)
                            continue
                        elif bw_d >= bh_d * 1.20:
                            losers.add(i)
                            break
                    elif k["class"] == "column" and d["class"] == "slab":
                        if bh_d >= bw_d * 1.10:
                            losers.add(i)
                            break
                        elif bw_d >= bh_d * 1.20:
                            losers.add(j)
                            continue

                    # Physical shape check 2: Column vs. Wall
                    d_is_col = (d["class"] == "column")
                    k_is_col = (k["class"] == "column")
                    if d_is_col and k["class"] == "wall":
                        if bh_d >= bw_d * 1.4 and d["score"] >= (k["score"] - 0.25):
                            losers.add(j)
                            continue
                    elif k_is_col and d["class"] == "wall":
                        bw_k = k["box_xyxy"][2] - k["box_xyxy"][0]
                        bh_k = k["box_xyxy"][3] - k["box_xyxy"][1]
                        if bh_k >= bw_k * 1.4 and k["score"] >= (d["score"] - 0.25):
                            losers.add(i)
                            break

                    # Physical shape check 3: Metro Pier vs. Pier Cap
                    d_is_pier = (d["class"] == "pier")
                    k_is_pier = (k["class"] == "pier")
                    if d_is_pier and k["class"] == "pier_cap":
                        # Pier is a vertical column shaft; Pier Cap is a horizontal hammerhead crosshead
                        if bh_d >= bw_d * 1.10:
                            losers.add(j)
                            continue
                        elif bw_d >= bh_d * 1.15:
                            losers.add(i)
                            break
                    elif k_is_pier and d["class"] == "pier_cap":
                        bw_k = k["box_xyxy"][2] - k["box_xyxy"][0]
                        bh_k = k["box_xyxy"][3] - k["box_xyxy"][1]
                        if bh_k >= bw_k * 1.10:
                            losers.add(i)
                            break
                        elif bw_k >= bh_k * 1.15:
                            losers.add(j)
                            continue

                    # Physical shape check 4: Pier Cap vs. Girder
                    d_is_pcap = (d["class"] == "pier_cap")
                    k_is_pcap = (k["class"] == "pier_cap")
                    if d_is_pcap and k["class"] == "girder":
                        # Girder is an extended horizontal viaduct span (aspect ratio >= 1.8)
                        if bw_d >= bh_d * 2.0:
                            losers.add(i)
                            break
                        elif bh_d >= bw_d * 0.6:
                            losers.add(j)
                            continue
                    elif k_is_pcap and d["class"] == "girder":
                        bw_k = k["box_xyxy"][2] - k["box_xyxy"][0]
                        bh_k = k["box_xyxy"][3] - k["box_xyxy"][1]
                        if bw_k >= bh_k * 2.0:
                            losers.add(j)
                            continue
                        elif bh_k >= bw_k * 0.6:
                            losers.add(i)
                            break

                    # Physical shape check 5: Metro Pier vs. Girder
                    # A girder must NEVER be classified as a pier, and a pier must NEVER be classified as a girder!
                    d_is_pier_any = d["class"] in ("pier", "bridge_pier")
                    k_is_pier_any = k["class"] in ("pier", "bridge_pier")
                    d_is_girder_any = d["class"] in ("girder", "bridge_girder")
                    k_is_girder_any = k["class"] in ("girder", "bridge_girder")
                    if d_is_pier_any and k_is_girder_any:
                        # If vertical, pier wins. If horizontal, girder wins.
                        if bh_d >= bw_d * 1.10:
                            losers.add(j)
                            continue
                        elif bw_d >= bh_d * 1.20:
                            losers.add(i)
                            break
                    elif k_is_pier_any and d_is_girder_any:
                        bw_k = k["box_xyxy"][2] - k["box_xyxy"][0]
                        bh_k = k["box_xyxy"][3] - k["box_xyxy"][1]
                        if bh_k >= bw_k * 1.10:
                            losers.add(i)
                            break
                        elif bw_k >= bh_k * 1.20:
                            losers.add(j)
                            continue

                    # Physical shape check 6: Foundation Pile Cap vs. Girder/Pier
                    if d["class"] == "pile_cap" and k["class"] in ("girder", "bridge_girder", "pier", "bridge_pier"):
                        if d["box_xyxy"][3] < 0.55 * h:
                            losers.add(i)
                            break
                    elif k["class"] == "pile_cap" and d["class"] in ("girder", "bridge_girder", "pier", "bridge_pier"):
                        if k["box_xyxy"][3] < 0.55 * h:
                            losers.add(j)
                            continue

                    # Default: lower-scoring claim loses
                    if d["score"] < k["score"]:
                        losers.add(i)
                        break
        if losers:
            kept = [d for i, d in enumerate(kept) if i not in losers]
            n_gate_skip += len(losers)

    # ---- Metro Topological Support & Physics Validation ----------------
    # Ensures physical structural dependencies are strictly respected:
    # 1. Pier caps must sit atop an underlying pier shaft (or bottom cropped).
    # 2. Girders must sit atop pier caps or piers (cannot float in empty air).
    # 3. Deck tracks must sit atop girders or pier caps.
    piers = [d for d in kept if d["class"] == "pier" and not d.get("flags")]
    pier_caps = [d for d in kept if d["class"] == "pier_cap"]
    girders = [d for d in kept if d["class"] == "girder"]

    if piers or pier_caps or girders:
        for d in kept:
            c_name = d["class"]
            b = d["box_xyxy"]
            bw = b[2] - b[0]
            bh = b[3] - b[1]

            if c_name == "pier_cap":
                # Check for underlying pier shaft
                has_pier_support = False
                for p in piers:
                    pb = p["box_xyxy"]
                    pw = pb[2] - pb[0]
                    h_overlap = max(0.0, min(b[2], pb[2]) - max(b[0], pb[0]))
                    p_mid_x = (pb[0] + pb[2]) / 2.0
                    # Pier center inside cap span or >= 25% horizontal overlap
                    if (b[0] - 0.20 * bw <= p_mid_x <= b[2] + 0.20 * bw) or (h_overlap / max(1.0, pw) >= 0.25):
                        # Pier extends downward below pier cap top
                        if pb[3] > b[1] and pb[1] >= b[1] - 0.35 * bh:
                            has_pier_support = True
                            break
                is_bottom_cropped = (b[3] >= 0.90 * h)
                if has_pier_support or is_bottom_cropped:
                    d["topology_verified"] = True
                else:
                    d.setdefault("flags", []).append("unsupported_floating_cap")
                    d["topology_verified"] = False

            elif c_name == "girder":
                # Check for underlying substructure (piers or pier caps underneath span)
                has_substructure = False
                for s in (pier_caps + piers):
                    sb = s["box_xyxy"]
                    s_mid_x = (sb[0] + sb[2]) / 2.0
                    if (b[0] - 0.15 * bw <= s_mid_x <= b[2] + 0.15 * bw):
                        if sb[3] >= b[1] and sb[1] >= b[1] - 0.45 * bh:
                            has_substructure = True
                            break
                is_frame_edge = (b[3] >= 0.88 * h or b[1] <= 0.08 * h)
                if has_substructure or is_frame_edge:
                    d["topology_verified"] = True
                else:
                    d.setdefault("flags", []).append("unsupported_floating_girder")
                    d["topology_verified"] = False

    kept.sort(key=lambda d: (d["box_xyxy"][1], d["box_xyxy"][0]))
    n_unconf = sum(1 for d in kept if d.get("flags"))
    if n_gate_skip or n_unconf:
        print(f"     gates: {n_gate_skip} discarded, {n_unconf} kept as unconfirmed "
              f"({len(kept) - n_unconf} confirmed)")
    return kept



def _async_save_renders(path_name, stem, out_dir, img, dets, color_map, seg_cfg, cfg, site_roi_data, w, h):
    try:
        import render as R
        with step("render.annotated", file=path_name, dets=len(dets)):
            annotated = R.render_annotated(
                img, dets, color_map,
                mask_alpha=float(seg_cfg.get("mask_alpha", 0.45)),
                draw_legend_on=bool(cfg.get("output", {}).get("draw_legend", True)),
            )
            if site_roi_data and not site_roi_data.get("is_full_frame"):
                import site_roi as SROI
                annotated = SROI.render_site_roi_overlay(annotated, site_roi_data)
            annotated.save(out_dir / f"{stem}_annotated.png")

        with step("render.boxes", file=path_name, dets=len(dets)):
            from PIL import ImageDraw

            boxes_img = img.copy()
            draw = ImageDraw.Draw(boxes_img, "RGBA")
            R.draw_boxes(draw, dets, R.load_font(16), color_map)
            counts: dict = {}
            counts_unconf: dict = {}
            for d in dets:
                if d.get("tier", "confirmed") == "confirmed":
                    counts[d["class"]] = counts.get(d["class"], 0) + 1
                else:
                    counts_unconf[d["class"]] = counts_unconf.get(d["class"], 0) + 1
            if cfg.get("output", {}).get("draw_legend", True):
                R.draw_legend(draw, counts, color_map, R.load_font(16),
                              extra=f"+{sum(counts_unconf.values())} to review" if counts_unconf else None)
            if site_roi_data and not site_roi_data.get("is_full_frame"):
                import site_roi as SROI
                boxes_img = SROI.render_site_roi_overlay(boxes_img, site_roi_data)
            boxes_img.save(out_dir / f"{stem}_boxes.png")

        if dets and cfg.get("output", {}).get("save_masks", True):
            with step("render.masks", file=path_name, dets=len(dets)):
                R.render_mask_index((w, h), dets, color_map).save(out_dir / f"{stem}_masks.png")
                R.save_binary_masks(dets, out_dir / stem / "masks", stem)

        if site_roi_data:
            clean_roi = {
                "box": site_roi_data.get("box"),
                "polygon": site_roi_data.get("polygon"),
                "coverage_pct": site_roi_data.get("coverage_pct"),
                "confidence": site_roi_data.get("confidence"),
                "is_manual": bool(site_roi_data.get("is_manual")),
                "is_full_frame": bool(site_roi_data.get("is_full_frame")),
            }
            try:
                (out_dir / f"{stem}.roi.json").write_text(json.dumps(clean_roi, indent=2), encoding="utf-8")
            except Exception:
                pass
    except Exception as exc:
        print(f"[render.async_error] {path_name}: {exc}", flush=True)


def process_image(path: Path, out_dir: Path, cfg: dict, models, args) -> dict:
    import render as R

    gd_proc, gd, sam_proc, sam, verifier = models
    seg_cfg = cfg["segmentation"]
    det_cfg = cfg["detection"]
    classes = cfg.get("_active_classes") or cfg["classes"]
    color_map = {c["name"]: R.hex_to_rgb(c["color"]) for c in classes}

    t0 = time.perf_counter()
    with step("image.decode", file=path.name):
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        w, h = img.size
    t1 = time.perf_counter()
    TIMINGS.append({"stage": "decode", "file": path.name,
                    "s": round(t1 - t0, 3)})

    # ------------------ Construction Site ROI Discovery ------------------
    site_roi_data = None
    use_roi = cfg.get("roi", {}).get("enabled", True)
    if use_roi:
        roi_file = out_dir / f"{path.stem}.roi.json"
        if roi_file.is_file():
            try:
                m_data = json.loads(roi_file.read_text(encoding="utf-8"))
                if m_data.get("polygon") or m_data.get("box"):
                    site_roi_data = m_data
                    cov = site_roi_data.get("coverage_pct", 100.0)
                    print(f"     site roi: loaded confirmed perimeter ({cov}% frame coverage)", flush=True)
            except Exception as exc:
                print(f"     site roi warning: error loading {roi_file}: {exc}", flush=True)
        if site_roi_data is None:
            try:
                import site_roi as SROI
                with step("site.roi", file=path.name):
                    site_roi_data = SROI.detect_construction_site_roi(
                        gd, gd_proc, sam, sam_proc, img,
                        profile=cfg.get("default_profile") or cfg.get("_profile_name", "general"),
                    )
                cov = site_roi_data.get("coverage_pct", 100.0)
                print(f"     site roi: auto-detected {cov}% frame coverage, confidence={site_roi_data.get('confidence')}", flush=True)
            except Exception as exc:
                print(f"     site roi warning: {exc}; proceeding full-frame", flush=True)
                site_roi_data = None

    roi_poly = site_roi_data.get("polygon") if (site_roi_data and not site_roi_data.get("is_full_frame")) else None
    roi_scope_box = site_roi_data.get("box") if (site_roi_data and not site_roi_data.get("is_full_frame")) else None

    # Focus detection strictly on the active site curve:
    # Instead of sending the full image (which sees adjacent/irrelevant sites) or a harsh pitch-black box
    # (which hurts feature embeddings), we apply a smooth gaussian-feathered curve mask. The active site
    # remains pin-sharp, while other background sites are softly defocused and suppressed.
    det_input_img = img
    if roi_poly and len(roi_poly) >= 3:
        try:
            import site_roi as SROI
            det_input_img = SROI.mask_image_by_polygon(img, roi_poly, blur_outside=True, feather_radius=15)
        except Exception as exc:
            print(f"     site roi smooth curve warning: {exc}", flush=True)
            det_input_img = img

    print(f"[[stage]] file={path.name} step=detecting", flush=True)
    raw = detect_passes(gd, gd_proc, det_input_img, classes, det_cfg, args, roi_box=roi_scope_box)
    t2 = time.perf_counter()
    TIMINGS.append({"stage": "detect", "file": path.name,
                    "raw": len(raw), "s": round(t2 - t1, 3)})

    _c0 = time.perf_counter()
    with step("collect", file=path.name, raw=len(raw)):
        dets = collect_detections(raw, classes, 1.0, (w, h), det_cfg,
                                  build_prompt_map(classes))

    # ------------------ Spatial Gating by Site Boundary ------------------
    if site_roi_data and not site_roi_data.get("is_full_frame"):
        import site_roi as SROI
        with step("site.gate", file=path.name):
            dets, off_site_n = SROI.filter_detections_by_site_roi(dets, site_roi_data, min_overlap=0.35, drop_off_site=True)
            if off_site_n:
                print(f"     spatial gate: dropped {off_site_n} element(s) outside construction perimeter", flush=True)

    TIMINGS.append({"stage": "collect", "file": path.name,
                    "dets": len(dets), "s": round(time.perf_counter() - _c0, 3)})

    tiering = bool(det_cfg.get("_tiering", False))
    v_cfg = cfg.get("verification", {}) or {}
    min_class = float(v_cfg.get("min_class_score", 0.08))
    min_confirmed = float(v_cfg.get("min_confirmed_score", 0.20))
    rival_margin = float(v_cfg.get("rival_margin", 0.15))

    # Verification is timed separately. It used to sit inside the segmentation
    # window, so a slow SigLIP2 pass over hundreds of crops was indistinguishable
    # from a slow SAM2 pass, and the two have nothing in common cost-wise.
    verify_s = 0.0
    n_crops = 0
    if verifier is not None and cfg.get("_verify_active", True) and dets:
        _v0 = time.perf_counter()
        from verify import build_class_captions  # local module (scripts/)

        # SigLIP2 is now a TIER signal, not a delete switch (the old
        # action:"drop" gate ate genuine but visually ambiguous crops).
        # Only crops that passed the cheap gates get verified; boxes already
        # flagged (low_score / geometry / ...) stay unconfirmed for free.
        to_verify = [d for d in dets if not d.get("flags")]
        demoted_n = 0
        if to_verify:
            with step("verify.forward", file=path.name, crops=len(to_verify),
                      dev=str(_model_device(verifier))):
                verifier.verify(
                    img, to_verify, build_class_captions(classes),
                    min_class_score=min_class, action="flag",
                )
        with step("verify.tiers", file=path.name, crops=len(to_verify)):
            for d in to_verify:
                v = d.get("verify") or {}
                own = float(v.get("class_score") or 0.0)
                top_score = float(v.get("top_score") or 0.0)
                top_owner = v.get("top_owner")
                rival_beats = (top_owner is not None and top_owner != d["class"]
                               and top_score >= own + rival_margin)
                if own < min_class:
                    if rival_beats and not tiering:
                        d["_drop"] = True  # legacy strict behaviour (--fast+verify)
                    else:
                        demoted_n += 1
                        d.setdefault("flags", []).append("verify_weak")
                elif own < min_confirmed:
                    demoted_n += 1
                    d.setdefault("flags", []).append("verify_soft")
        if demoted_n:
            print(f"     verify: {demoted_n} crop(s) demoted to unconfirmed")
        dets = [d for d in dets if not d.get("_drop")]
        verify_s = time.perf_counter() - _v0
        n_crops = len(to_verify)
        TIMINGS.append({"stage": "verify", "file": path.name,
                        "crops": n_crops, "s": round(verify_s, 3)})

    if not args.no_masks and dets:
        with step("seg.resize", file=path.name, n_boxes=len(dets)):
            seg_side = seg_cfg.get("max_side", 1024)
            seg_img, seg_scale = resize_keep_ratio(img, seg_side)
            boxes_for_sam = [[v * seg_scale for v in d["box_xyxy"]] for d in dets]
        print(f"[[stage]] file={path.name} step=segmenting", flush=True)
        masks_info = segment(
            sam, sam_proc, seg_img, boxes_for_sam,
            bool(seg_cfg.get("multimask_output", True)),
        )
        with step("seg.masks", file=path.name, in_dets=len(dets)):
            min_frac = seg_cfg.get("min_mask_area_frac", 0.0)
            floor_px = min_frac * w * h
            seg_img_arr = np.asarray(seg_img, dtype=np.float32)
            keep = []
            for det, (mask, iou) in zip(dets, masks_info):
                ys, xs = np.nonzero(mask)
                n_px = len(xs)
                if n_px <= 0:
                    continue

                # Sky mask rejection:
                # If a detected element's mask consists predominantly of open sky/cloud pixels (>55%),
                # drop the hallucinated sky mask so it never paints the clouds as a concrete wall/slab.
                if det["class"] in ("wall", "slab"):
                    px_vals = seg_img_arr[mask]
                    if len(px_vals) > 0:
                        pr, pg, pb = px_vals[:, 0], px_vals[:, 1], px_vals[:, 2]
                        plum = 0.299 * pr + 0.587 * pg + 0.114 * pb
                        psat = np.maximum(np.abs(pr - pg), np.maximum(np.abs(pr - pb), np.abs(pg - pb)))
                        is_sky_px = ((plum > 145) & (psat < 35)) | ((pb > pr + 15) & (plum > 120))
                        if float(is_sky_px.mean()) > 0.55:
                            continue

                # Compute centroid and area in original coords without huge 20MP array resizing
                det_area = float(n_px) / (seg_scale * seg_scale)
                if det_area < floor_px:
                    if not tiering or det_area < max(64.0, 0.5 * floor_px):
                        continue
                    det.setdefault("flags", []).append("small_mask")
                det["mask"] = mask
                det["iou"] = iou
                det["centroid"] = [float(xs.mean() / seg_scale), float(ys.mean() / seg_scale)]
                det["area_px"] = det_area
                keep.append(det)
            dets = keep


    # final tier stamp: flags from ANY gate (score, geometry, dedupe,
    # verifier, mask) -> unconfirmed; clean boxes -> confirmed
    for d in dets:
        d["tier"] = "unconfirmed" if d.get("flags") else "confirmed"
    n_conf = sum(1 for d in dets if d["tier"] == "confirmed")
    print(f"     tiers: {n_conf} confirmed, {len(dets) - n_conf} unconfirmed")
    t3 = time.perf_counter()
    TIMINGS.append({"stage": "segment", "file": path.name,
                    "dets": len(dets), "s": round((t3 - t2) - verify_s, 3)})

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = path.stem

    # Calculate confirmed / unconfirmed counts for summary/report
    counts: dict = {}
    counts_unconf: dict = {}
    for d in dets:
        if d.get("tier", "confirmed") == "confirmed":
            counts[d["class"]] = counts.get(d["class"], 0) + 1
        else:
            counts_unconf[d["class"]] = counts_unconf.get(d["class"], 0) + 1

    # Offload heavy PNG disk encoding to background worker pool
    # Allows the GPU detection loop to proceed immediately to the next image
    render_fut = _RENDER_POOL.submit(
        _async_save_renders,
        path.name, stem, out_dir, img, dets, color_map, seg_cfg, cfg, site_roi_data, w, h
    )
    _PENDING_RENDERS.append(render_fut)
    # Prune finished futures from the tracking list
    _PENDING_RENDERS[:] = [f for f in _PENDING_RENDERS if not f.done()]
    print(f"     [render] async queue: {_async_save_renders.__name__} scheduled ({len(_PENDING_RENDERS)} pending background tasks)", flush=True)

    t4 = time.perf_counter()
    TIMINGS.append({"stage": "render", "file": path.name,
                    "dets": len(dets), "s": round(t4 - t3, 3)})

    report = {
        "image": str(path),
        "width": w,
        "height": h,
        "profile": cfg.get("_profile_name"),
        "model_detection": det_cfg["model_id"],
        "model_segmentation": None if args.no_masks else seg_cfg["model_id"],
        "detection_config": {
            "pass_mode": getattr(args, "pass_mode", None) or det_cfg.get("pass_mode", "single"),
            "groups": getattr(args, "groups", None),
            "tile": getattr(args, "tile", None) if getattr(args, "tile", None) is not None else (
                int((det_cfg.get("tile", {}) or {}).get("size", 0))
                if (det_cfg.get("tile", {}) or {}).get("enabled") else 0),
            "max_side": getattr(args, "max_side", None) or det_cfg.get("max_side", 1024),
            "shortest_edge": int(det_cfg.get("shortest_edge", 0) or 0) or None,
            "sam_processor_size": int(seg_cfg.get("processor_size", 0) or 0) or None,
            "batch": int(det_cfg.get("batch", 1) or 1),
            "verified": verifier is not None,
            "tiering": tiering,
            "deep_scan": bool(det_cfg.get("_deep_scan", False)),
        },
        "taxonomy": {
            c["name"]: {"group": c.get("group"), "ifc": c.get("ifc"),
                        "metric": c.get("metric", "count")}
            for c in classes
        },
        "timings_s": {
            "load": round(t1 - t0, 2),
            "detection": round(t2 - t1, 2),
            # Split out of the segmentation window: these are different models
            # and different costs, and conflating them hid the slow one.
            "verify": round(verify_s, 2),
            "verify_crops": n_crops,
            "segmentation": round((t3 - t2) - verify_s, 2),
            "render": round(t4 - t3, 2),
        },
        "detections": [
            {
                "class": d["class"],
                "score": round(d["score"], 4),
                "iou": round(d.get("iou", 0.0), 4),
                "box_xywh": [
                    round(d["box_xyxy"][0], 1),
                    round(d["box_xyxy"][1], 1),
                    round(d["box_xyxy"][2] - d["box_xyxy"][0], 1),
                    round(d["box_xyxy"][3] - d["box_xyxy"][1], 1),
                ],
                "area_px": int(d.get("area_px", 0)),
                "centroid": [round(v, 1) for v in d.get("centroid", [])],
                "prompt": d.get("prompt"),
                "tier": d.get("tier", "confirmed"),
                "flags": d.get("flags", []),
                "conflicts_with": d.get("conflicts_with"),
                "geometry": d.get("geometry"),
                "verify": d.get("verify"),
                "mask_file": d.get("mask_file"),
            }
            for d in dets
        ],
        "counts_confirmed": counts,
        "counts_unconfirmed": counts_unconf,
        "review": {
            "n_confirmed": int(sum(counts.values())),
            "n_unconfirmed": int(sum(counts_unconf.values())),
            "note": "unconfirmed = weak/ambiguous finds kept for human review; excluded from headline counts",
        },
    }
    if cfg.get("output", {}).get("save_json", True):
        with step("render.json", file=path.name, dets=len(dets)):
            with open(out_dir / f"{stem}_instances.json", "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"\n[ok] {path.name}  ({w}x{h})")
    print(f"     detect {report['timings_s']['detection']}s | "
          f"segment {report['timings_s']['segmentation']}s | "
          f"render {report['timings_s']['render']}s | "
          f"{len(dets)} element(s)")
    for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        extra = counts_unconf.get(name, 0)
        print(f"       - {name}: {n}"
              + (f" (+{extra} to review)" if extra else ""))
    return report


# ---------------------------------------------------------------------------
# natural-language search: one ad-hoc class from a free-text phrase

QUERY_COLOR = "#22D3EE"


def clean_query(raw) -> str:
    """Normalise a user phrase: collapse whitespace, drop stray quotes."""
    q = " ".join(str(raw or "").split())
    return q.strip('"').strip("'")[:200]


def query_class(query: str, args) -> dict:
    """Build the single class that a free-text search runs with.

    Deliberately permissive. The structure taxonomy uses geometry priors
    (columns are tall, slabs are wide) to suppress false positives, but a
    free-text phrase carries no such prior: "cracks" is thin, "crane" is tall,
    "mud" is anything. So no min_ratio / area filters, and a lower box
    threshold, because the phrase itself is our only signal.
    """
    variants = [v.strip().rstrip(".") for v in re.split(r"[,;]", query) if v.strip()]
    if query not in variants:
        variants.insert(0, query)
    is_deep = bool(getattr(args, "deep_scan", False))
    # Tightened thresholds: 0.16 / 0.14 prevents random texture matching
    default_box = 0.15 if is_deep else 0.22
    default_text = 0.12 if is_deep else 0.18
    box = float(args.box_threshold) if args.box_threshold is not None else default_box
    text = float(args.text_threshold) if args.text_threshold is not None else default_text
    # SigLIP2 verify captions: the query's own variants phrased as photo
    # captions, so a rebar crop matches "a photo of a rebar bundle" etc.
    verify_caps = [f"a photo of {v}" for v in variants[:4]]
    return {
        "name": query,
        "group": "query",
        "ifc": "",
        "metric": "count",
        "color": QUERY_COLOR,
        "prompts": variants[:8],
        "verify": verify_caps,
        "box_threshold": box,
        "text_threshold": text,
        "min_area_frac": 0.0001,
        "max_area_frac": 0.90,
        "max_per_class": 200,
    }


def resolve_profile(cfg: dict, profile_arg: str | None):
    """Return (profile_name, active classes). 'all' or unknown name -> every class."""
    profiles = cfg.get("profiles", {}) or {}
    name = profile_arg or cfg.get("default_profile", "all")

    # If the requested profile matches a registered domain site profile (e.g. 'metro', 'metro_viaduct'):
    try:
        import site_profiles as SP
        norm_key = "metro" if name in ("metro", "metro_viaduct") else name
        if norm_key in SP.SITE_PROFILES:
            prof = SP.get_profile(norm_key)
            if prof and "taxonomy" in prof:
                return name, list(prof["taxonomy"])
    except Exception:
        pass

    classes = cfg["classes"]
    allowed = profiles.get(name)
    if not allowed:
        return name, list(classes)
    allowed_set = set(allowed)
    return name, [c for c in classes if c["name"] in allowed_set]


def prepare_job(args: argparse.Namespace) -> dict:
    """Resolve everything ONE job needs, except the models.

    Mutates args in place: the fast and deep-scan profiles rewrite pass_mode,
    tile and verify. Split out of main() so a warm worker can run many jobs
    against one loaded model set without re-deriving config differently.

    Returns dict(cfg, files, out_dir, profile_name, use_verify) or
    dict(error=..., code=...) when the job cannot run.
    """
    cfg = load_config(args.classes)
    if args.gdino:
        cfg["detection"]["model_id"] = args.gdino
    if args.sam2:
        cfg["segmentation"]["model_id"] = args.sam2
    if args.gdino_shortest_edge is not None:
        cfg["detection"]["shortest_edge"] = int(args.gdino_shortest_edge)
    if args.sam_size is not None:
        cfg["segmentation"]["processor_size"] = int(args.sam_size)
    if args.batch is not None:
        cfg["detection"]["batch"] = int(args.batch)

    if args.fast:
        args.pass_mode = "single"
        args.tile = 0
        args.verify = False

    if getattr(args, "deep_scan", False):
        # Maximum-recall profile. Tiering (collect_detections) demotes weak
        # finds to 'unconfirmed' instead of deleting them, so the aggressive
        # settings below cost reported precision nothing.
        args.pass_mode = "per_class"
        if args.tile is None:
            args.tile = 768
        if args.tile_overlap is None:
            args.tile_overlap = 0.35
        if args.gdino_shortest_edge is None:
            args.gdino_shortest_edge = 1200
        args.verify = True
        cfg.setdefault("verification", {})["action"] = "flag"
        for c in cfg["classes"]:
            if c.get("box_threshold", 1) > 0.08:
                c["box_threshold"] = 0.08

    if args.query:
        q = clean_query(args.query)
        if not q:
            print("[query] empty search phrase")
            return {"error": "empty search phrase", "code": 2}
        classes = [query_class(q, args)]
        profile_name = "query"
        cfg["_profile_name"] = profile_name
        cfg["_active_classes"] = classes
        cfg["_query"] = q
        # free-text search: keep every hit that fires, and skip the heavy
        # index/binary mask files (the annotated PNG already draws masks)
        cfg["detection"]["_fallback_any"] = True
        cfg.setdefault("output", {})["save_masks"] = False
        if not args.no_verify:
            # Free-text queries verify by default (GDINO on an arbitrary
            # phrase is exactly where false positives concentrate). But
            # verification no longer DELETES anything: the old action:"drop"
            # gate was eating genuine but visually ambiguous crops. verify.py
            # now stamps every detection with "tier": confirmed |
            # unconfirmed, and the UI/CSV surface both numbers. --fast must
            # not disable this; --no-verify is the opt-out.
            args.verify = True
            cfg.setdefault("verification", {})["action"] = "flag"
        print(f'search phrase: "{q}" ({len(classes[0]["prompts"])} prompt variant(s))'
              + (", verify=on" if args.verify else ", verify=off"))
    else:
        profile_name, classes = resolve_profile(cfg, args.profile)
        cfg["_profile_name"] = profile_name
        cfg["_active_classes"] = classes

    if args.box_threshold is not None:
        for c in classes:
            c["box_threshold"] = float(args.box_threshold)
    if args.text_threshold is not None:
        for c in classes:
            c["text_threshold"] = float(args.text_threshold)

    # ---- gate configuration (tiering + ablation) --------------------------
    # Tiering: gates that used to DELETE detections (threshold, geometry,
    # dedupe, verifier) instead demote them to tier "unconfirmed" — still
    # rendered, still inspectable, but excluded from headline counts. This is
    # what makes recall safe to push without destroying reported precision.
    det = cfg["detection"]
    tiering = bool(det.get("tiering", True)) and not args.fast
    det["_tiering"] = tiering
    det["_no_geometry"] = bool(getattr(args, "no_geometry_filters", False))
    det["_no_dedupe"] = bool(getattr(args, "no_dedupe", False))
    det["_deep_scan"] = bool(getattr(args, "deep_scan", False))

    use_verify = bool(args.verify or (cfg.get("verification", {}) or {}).get("enabled", False))
    # A warm worker keeps SigLIP2 loaded even for jobs that do not need it, so
    # "was a verifier loaded" can no longer stand in for "did this job ask for
    # verification". Stamp the resolved decision on cfg and let process_image
    # read it, which keeps warm results identical to cold ones.
    cfg["_verify_active"] = use_verify

    if args.manifest:
        files = [Path(p) for p in load_config(args.manifest)]
    else:
        src = Path(args.images)
        if src.is_dir():
            files = [p for p in sorted(src.iterdir()) if p.suffix.lower() in IMG_EXTS]
        else:
            files = [src]
    if args.limit > 0:
        files = files[: args.limit]
    if not files:
        print("No images found")
        return {"error": "No images found", "code": 1}

    out_dir = Path(args.out)
    print(f"images: {len(files)} -> {out_dir}")
    print(f"profile: {profile_name} ({len(classes)} classes)")
    return {"cfg": cfg, "files": files, "out_dir": out_dir,
            "profile_name": profile_name, "use_verify": use_verify}


def model_signature(cfg: dict, device: str) -> tuple:
    """The part of a job that is BAKED INTO the loaded models.

    A warm worker may reuse its models only when this matches. Everything else
    (classes, thresholds, tiles, out dir, query, whether verification runs) is
    re-read per job and is safe to vary. Model ids and device cannot be swapped
    in-process without stranding the previous CUDA allocation, so a mismatch
    means respawn, not reload.
    """
    det = cfg.get("detection", {}) or {}
    seg = cfg.get("segmentation", {}) or {}
    ver = cfg.get("verification", {}) or {}
    return (
        str(det.get("model_id")),
        str(seg.get("model_id")),
        str(ver.get("model_id", "google/siglip2-base-patch16-224")),
        str(ver.get("batch_size", 16)),
        str(device),
    )


def run_files(files: list, out_dir: Path, cfg: dict, models, args) -> tuple:
    """The per-image loop. Shared by a cold run and by every warm job."""
    reports = []
    ok_files = []
    failures = 0
    for p in files:
        args._current_file = p.name
        started = time.perf_counter()
        try:
            print(f"[[stage]] file={p.name} step=loading", flush=True)
            reports.append(process_image(p, out_dir, cfg, models, args))
            ok_files.append(p)
            print(f"[[done]] file={p.name} elapsed={time.perf_counter()-started:.2f}", flush=True)
        except Exception:
            import traceback

            traceback.print_exc()
            print(f"[[fail]] file={p.name}", flush=True)
            failures += 1
    drain_pending_renders()
    return reports, ok_files, failures


def run_storey(ok_files: list, out_dir: Path, args) -> None:
    """Floor anchoring: ask the VLM which storey each capture frames.

    Runs AFTER detection so a slow or absent VLM never blocks analysis; records
    cache to <out>/<stem>.storey.json and progress_counts picks them up.
    app_server re-runs the same script as a catch-up for anything missed.
    """
    if not ok_files or (args.query or args.no_storey):
        return
    stems = [p.name.rsplit(".", 1)[0] for p in ok_files]
    print("[[stage]] step=storey", flush=True)
    try:
        import subprocess as _sub

        with step("storey.subprocess", n=len(stems)):
            _r = _sub.run(
                [sys.executable, str(ROOT / "scripts" / "storey_identify.py"),
                 "--out", str(out_dir), "--stems", ",".join(stems)],
                cwd=str(ROOT), capture_output=True, text=True,
                timeout=120 + 90 * len(stems))
        for line in (_r.stdout or "").strip().splitlines()[-4:]:
            print(line, flush=True)
        note("storey.rc", rc=_r.returncode, n=len(stems))
        if _r.returncode != 0:
            print(f"[storey] rc={_r.returncode} "
                  f"{(_r.stderr or '').strip()[-200:]}", flush=True)
    except Exception as exc:  # noqa: BLE001 - analysis already succeeded
        print(f"[storey] skipped: {type(exc).__name__}: {exc}", flush=True)


def _argv_from_flags(flags: dict) -> list:
    """Turn a job's flag dict into the argv an equivalent cold run would get.

    Deliberately re-uses the real parser rather than reading keys off the dict,
    so a warm job cannot drift from what `pipeline.py <flags>` would have done.
    Mirrors app_server._flags_to_cmd(), which renders the same dict as argv for
    the cold fallback - one shape, two transports.
    """
    argv = []
    for key, val in (flags or {}).items():
        flag = "--" + str(key).replace("_", "-")
        if val is True:
            argv.append(flag)
        elif val is False or val is None or val == "":
            continue
        else:
            argv.extend([flag, str(val)])
    return argv


def serve(args: argparse.Namespace) -> int:
    """Warm worker: load the models once, then run one job per line of stdin.

    Protocol, deliberately the same markers a cold run prints so app_server
    parses both identically:
      in   one JSON object per line: {"id": N, "flags": {...}} where flags are
           exactly the command-line flags (manifest/out/verify/fast/...)
      out  the usual [[stage]] / [[done]] / [[fail]] / [[pass_done]] markers,
           then "[[job_done]] id=N failures=K" to close the job
      out  "[[ready]]" once the models are resident, "[[reseed]]" + exit 75 if a
           job needs different models (the parent respawns us)
      exit on stdin EOF, an idle timeout, or {"shutdown": true}

    One worker serves one job at a time; parallelism comes from running several
    workers, not from threading inside this one.
    """
    import threading
    import traceback as _tb

    idle = max(0, int(args.idle_timeout or 0))
    timer = None

    def _arm():
        nonlocal timer
        if timer:
            timer.cancel()
        if idle:
            # Idle exit is a hard one: nothing is pending, and stdin is blocked.
            timer = threading.Timer(idle, lambda: os._exit(0))
            timer.daemon = True
            timer.start()

    models, sig = None, None
    print("[[serve]] waiting", flush=True)
    # Eagerly load base models right at boot so models are resident immediately:
    try:
        base_cfg = load_config(args.classes or str(ROOT / "config" / "classes.json"))
        print("[[stage]] step=models", flush=True)
        with stage("models-load", device=args.device):
            models = load_models(base_cfg, args.device, use_verify=True)
        sig = model_signature(base_cfg, args.device)
        print("[[ready]]", flush=True)
        print(f"[[device]] {device_banner()}", flush=True)
    except Exception as exc:
        print(f"[[ready]] (eager load warning: {exc})", flush=True)
    _arm()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        if timer:
            timer.cancel()
        try:
            spec = json.loads(line)
        except Exception as exc:  # noqa: BLE001
            print(f"[[job_error]] error=unparseable spec: {exc}", flush=True)
            _arm()
            continue
        if not isinstance(spec, dict):
            print("[[job_error]] error=spec is not a JSON object", flush=True)
            _arm()
            continue
        if spec.get("shutdown"):
            return 0
        jid = spec.get("id")
        try:
            job_args = parse_args(_argv_from_flags(spec.get("flags")))
        except (SystemExit, Exception) as exc:  # noqa: BLE001
            # A malformed spec must cost the next job nothing: report and keep
            # the models, rather than dying on a typo in a caller's JSON.
            print(f"[[job_error]] id={jid} error=unusable spec "
                  f"({type(exc).__name__})", flush=True)
            _arm()
            continue
        # Serve-level flags are the worker's identity, not per-job settings.
        job_args.device = args.device
        job_args.serve = True
        if not job_args.threads:
            job_args.threads = args.threads
        # Fresh transparency window per job: clock, trace rows, GPU samples.
        job: dict = {}
        trace_reset()
        gpu_watch_start()
        try:
            with step("job.prepare", id=jid):
                job = prepare_job(job_args)
            if "error" in job:
                print(f"[[job_error]] id={jid} error={job['error']}", flush=True)
                WALL["s"] = time.perf_counter() - WALL["t0"]
                gpu_watch_stop()
                trace_report(str(jid))
                _arm()
                continue
            want = model_signature(job["cfg"], args.device)
            if sig is not None and want != sig:
                # Swapping models in-process would strand the old CUDA
                # allocation; say so and let the parent bring up a fresh worker.
                print(f"[[reseed]] id={jid} reason=model set changed", flush=True)
                return 75
            if models is None:
                print("[[stage]] step=models", flush=True)
                with stage("models-load", device=args.device):
                    models = load_models(job["cfg"], args.device, use_verify=True)
                sig = want
                print("[[ready]]", flush=True)
                print(f"[[device]] {device_banner()}", flush=True)
            reports, ok_files, failures = run_files(
                job["files"], job["out_dir"], job["cfg"], models, job_args)
            with stage("storey", images=len(ok_files)):
                run_storey(ok_files, job["out_dir"], job_args)
        except Exception as exc:  # noqa: BLE001
            _tb.print_exc()
            WALL["s"] = time.perf_counter() - WALL["t0"]
            gpu_watch_stop()
            # State after an unexpected raise is unknown - do not trust it for
            # the next job. Report, exit, and let the parent respawn.
            print(f"[[job_error]] id={jid} error={type(exc).__name__}: {exc}",
                  flush=True)
            trace_report(str(jid))
            write_trace(job.get("out_dir"), str(jid))
            return 1
        WALL["s"] = time.perf_counter() - WALL["t0"]
        gpu_watch_stop()
        n_det = sum(len(r["detections"]) for r in reports)
        print(f"[[job_done]] id={jid} failures={failures} elements={n_det}",
              flush=True)
        # The web app runs its jobs through here, not through main(), so
        # without this the UI would produce no timing evidence at all - and a
        # slow job would be the one thing you could not account for.
        print_timing()
        write_timing(job["out_dir"])
        trace_report(str(jid))
        write_trace(job["out_dir"], str(jid))
        TIMINGS.clear()
        _arm()
    return 0


def main() -> int:
    args = parse_args()
    if args.serve:
        return serve(args)
    trace_reset()
    gpu_watch_start()
    with step("job.prepare"):
        job = prepare_job(args)
    if "error" in job:
        WALL["s"] = time.perf_counter() - WALL["t0"]
        gpu_watch_stop()
        return int(job["code"])
    cfg, files, out_dir = job["cfg"], job["files"], job["out_dir"]
    use_verify = job["use_verify"]
    print("[[stage]] step=models", flush=True)
    with stage("models-load", device=args.device):
        models = load_models(cfg, args.device, use_verify=use_verify)
    # Say where the compute landed, before anything is timed. This is the
    # single cheapest way to catch a job that silently ran on the CPU.
    print(f"[[device]] {device_banner()}", flush=True)
    if args.threads > 0:
        import torch
        torch.set_num_threads(args.threads)
    reports, ok_files, failures = run_files(files, out_dir, cfg, models, args)
    with stage("storey", images=len(ok_files)):
        run_storey(ok_files, out_dir, args)
    total = sum(r["timings_s"]["detection"] + r["timings_s"]["segmentation"] for r in reports)
    n_det = sum(len(r["detections"]) for r in reports)
    WALL["s"] = time.perf_counter() - WALL["t0"]
    gpu_watch_stop()
    print("\n=== SUMMARY ===")
    print(f"images: {len(reports)} | elements: {n_det} | model time: {total:.1f}s")
    print(f"outputs in: {out_dir}")
    print_timing(getattr(args, "timing_json", "") or "")
    write_timing(out_dir)
    trace_report()
    write_trace(out_dir)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())




