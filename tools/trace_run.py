"""Run ONE image through the real pipeline with full per-step tracing.

WHAT IT IS
  A development harness, not a shortcut: it launches scripts/pipeline.py with
  the SAME flags the site uses (verify on, runtime_env device/threads), with
  CM_TRACE=1 so every sub-step prints a [[tstep]] line carrying its own
  duration. Nothing is hidden and nothing is summarized away - the whole
  transcript is streamed live to this terminal AND appended to
  <out>/_trace_report.txt, ending with the TRACE table and the ACCOUNT
  (stage sums vs job wall, with the unexplained gap named).

USAGE
  .venv/Scripts/python.exe tools/trace_run.py                  # first sample image
  .venv/Scripts/python.exe tools/trace_run.py --image site-image1.jpg
  .venv/Scripts/python.exe tools/trace_run.py --runs 2         # repeat for stability
  .venv/Scripts/python.exe tools/trace_run.py --cpu --runs 2   # CPU baseline (GPU box)

WHAT TO LOOK AT
  - "=== ACCOUNT ===": model-load vs inference vs unaccounted wall
  - [[tstep]] lines: gdino pre/fwd/post per batch, sam forward, verify, render
  - [[gpusample]] lines: 1 Hz utilization/memory while the job ran
  - models.devices note: proves where each model physically landed
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import runtime_env as RT  # noqa: E402  (project module, needs scripts/ on path)

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def first_image() -> Path | None:
    d = ROOT / "sample_images"
    if not d.is_dir():
        return None
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in IMG_EXTS:
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Run the real pipeline on one image with full per-step tracing.")
    ap.add_argument("--image", default="",
                    help="image file (default: first file in sample_images/)")
    ap.add_argument("--out", default=str(ROOT / "outputs" / "_trace"),
                    help="output/report directory")
    ap.add_argument("--runs", type=int, default=1,
                    help="repeat the run this many times (1 = just once)")
    ap.add_argument("--fast", action="store_true",
                    help="fast profile: single pass, no tiles, no verify")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip SigLIP2 crop verification (site default: on)")
    ap.add_argument("--no-storey", action="store_true",
                    help="skip the VLM storey step (pure detect/segment timing)")
    ap.add_argument("--device", default="",
                    help="override device (default: runtime_env.device())")
    ap.add_argument("--cpu", action="store_true",
                    help="shorthand for --device cpu (for CPU-vs-GPU comparison)")
    args = ap.parse_args()

    img = Path(args.image) if args.image else first_image()
    if img is None or not img.is_file():
        print("no image found; pass --image PATH or add files to sample_images/")
        return 2

    device = "cpu" if args.cpu else (args.device or RT.device())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = out / "_trace_report.txt"

    base = [sys.executable, "-u", str(ROOT / "scripts" / "pipeline.py"),
            "--images", str(img), "--out", str(out), "--device", device]
    threads = RT.threads()
    if threads > 0:
        base += ["--threads", str(threads)]
    if not args.fast:
        base.append("--verify")     # site default: verification ON
    if args.no_storey:
        base.append("--no-storey")

    runs = max(1, int(args.runs))
    overall_t0 = time.perf_counter()
    rcs: list[int] = []
    with open(report, "a", encoding="utf-8") as tee:
        header = (f"\n{'=' * 78}\ntrace_run {time.strftime('%Y-%m-%d %H:%M:%S')} "
                  f"| image={img.name} | device={device} | runs={runs} "
                  f"| fast={args.fast} verify={not args.fast and not args.no_verify}\n"
                  f"{'=' * 78}\n")
        print(header, end="", flush=True)
        tee.write(header)
        for n in range(1, runs + 1):
            banner = f"--- RUN {n}/{runs}: {' '.join(base)}\n"
            print(banner, end="", flush=True)
            tee.write(banner)
            tee.flush()
            t0 = time.perf_counter()
            env = dict(os.environ, CM_TRACE="1")
            proc = subprocess.Popen(base, cwd=str(ROOT), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    bufsize=1, env=env)
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                print(line, flush=True)
                tee.write(line + "\n")
            rc = proc.wait()
            rcs.append(rc)
            footer = f"--- RUN {n} rc={rc} wall={time.perf_counter() - t0:.1f}s\n"
            print(footer, end="", flush=True)
            tee.write(footer)
            tee.flush()

        done = (f"\ntotal {time.perf_counter() - overall_t0:.1f}s "
                f"| rcs={rcs} | report: {report}\n")
        print(done, end="", flush=True)
        tee.write(done)

    # 0 when every run succeeded (warnings inside are fine, failures are not).
    return 0 if all(rc == 0 for rc in rcs) else 1


if __name__ == "__main__":
    sys.exit(main())
