"""Cold start vs warm worker, measured on the machine you are standing at.

The warm worker exists because loading Grounding DINO + SAM2 (+ SigLIP2) costs
tens of seconds while the inference they make possible is a fraction of a
second. That ratio is what makes the saving, and it differs hugely between the
laptop and an H200 box - so measure it here rather than trusting a number.

Each pass runs the same set of single-image jobs twice over:
  cold : one pipeline.py per job (the pre-worker behaviour, models reload)
  warm : one pipeline.py --serve, jobs fed to it over stdin

Run:  python tools/bench_warm.py [--images N] [--reps N] [--device cpu] [--verify]
      --keep-warm to leave the worker running afterwards
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import runtime_env as RT  # noqa: E402


def log(line: str) -> None:
    print(line, flush=True)


def images(count: int) -> list[str]:
    src = ROOT / "sample_images"
    pics = [p for p in sorted(src.iterdir())
            if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}]
    if not pics:
        raise SystemExit("no images in sample_images/ - nothing to benchmark")
    return [str(pics[i % len(pics)]) for i in range(count)]


def flags_for(tmp: Path, image: str, out: Path, fast: bool) -> dict:
    man = out / "_manifest.json"
    out.mkdir(parents=True, exist_ok=True)
    man.write_text(json.dumps([image]), encoding="utf-8")
    f = {"manifest": str(man), "out": str(out), "no_storey": True}
    if fast:
        f["fast"] = True
    return f


def render(flags: dict) -> list:
    out = []
    for k, v in flags.items():
        flag = "--" + k.replace("_", "-")
        if v is True:
            out.append(flag)
        elif v is False or v is None or v == "":
            continue
        else:
            out.extend([flag, str(v)])
    return out


def run_cold(dev: list, flags: dict, label: str) -> float:
    """One full cold job: spawn, run to EOF, return wall seconds."""
    cmd = ([RT.python_exe(), "-u", str(ROOT / "scripts" / "pipeline.py")]
           + dev + render(flags))
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1,
                            encoding="utf-8")
    for line in proc.stdout:
        if line.startswith("[[stage]] step=models"):
            log(f"    {label}: loading models...")
    proc.wait()
    dt = time.perf_counter() - t0
    if proc.returncode != 0:
        log(f"    {label} FAILED rc={proc.returncode}")
    return dt


def run_warm(dev: list, flags_list: list, keep: bool = False) -> tuple:
    """Feed every job to one resident worker; return (per-job seconds, last job)."""
    cmd = ([RT.python_exe(), "-u", str(ROOT / "scripts" / "pipeline.py"),
            "--serve", "--idle-timeout", "120"] + dev)
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, encoding="utf-8")
    times = []
    try:
        for i, flags in enumerate(flags_list, 1):
            t0 = time.perf_counter()
            proc.stdin.write(json.dumps({"id": i, "flags": flags}) + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                if line.startswith("[[ready]]"):
                    log(f"    warm job {i}: models now resident")
                elif line.startswith("[[job_done]]"):
                    break
                elif line.startswith("[[job_error]]") or line.startswith("[[reseed]]"):
                    log(f"    warm job {i}: {line.strip()}")
                    break
            times.append(time.perf_counter() - t0)
        if keep:
            log(f"    worker left running (pid {proc.pid}) - "
                f"press Ctrl-C or it self-exits after the idle timeout")
            return times, proc
        try:
            proc.stdin.write('{"shutdown": true}\n')
            proc.stdin.flush()
        except Exception:  # noqa: BLE001
            pass
    finally:
        if not keep:
            try:
                proc.wait(timeout=15)
            except Exception:  # noqa: BLE001
                proc.kill()
    return times, proc


def median(xs: list) -> float:
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 0.0
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--images", type=int, default=3,
                    help="jobs per pass (default 3)")
    ap.add_argument("--reps", type=int, default=1,
                    help="cold/warm passes; >1 also reports a median")
    ap.add_argument("--device", default="", help="cpu/cuda (default: auto)")
    ap.add_argument("--verify", action="store_true",
                    help="run thorough jobs (loads SigLIP2 too)")
    ap.add_argument("--keep-warm", action="store_true",
                    help="leave the worker alive after the last pass")
    a = ap.parse_args()

    dev = ["--device", a.device] if a.device else []
    pics = images(a.images)
    tmp = Path(tempfile.mkdtemp(prefix="bench_warm_"))
    log(f"device={a.device or RT.device()}  images={a.images}  reps={a.reps}")

    flags_list = [
        flags_for(tmp, img, tmp / f"out_warm_{i:02d}", fast=not a.verify)
        for i, img in enumerate(pics, 1)
    ]

    cold_all, warm_all, last_cold, last_warm = [], [], 0.0, 0.0
    for rep in range(1, a.reps + 1):
        log(f"\nrep {rep}/{a.reps}: COLD - one process per job")
        cold = []
        for i, img in enumerate(pics, 1):
            out = tmp / f"out_cold_{rep}_{i:02d}"
            t = run_cold(dev, flags_for(tmp, img, out, fast=not a.verify),
                         f"cold {i}/{len(pics)}")
            log(f"    cold job {i}: {t:6.1f}s")
            cold.append(t)
        last_cold = sum(cold)
        cold_all += cold

        log(f"\nrep {rep}/{a.reps}: WARM - one worker, {len(pics)} jobs")
        warm, _proc = run_warm(dev, flags_list, keep=a.keep_warm and rep == a.reps)
        for i, t in enumerate(warm, 1):
            log(f"    warm job {i}: {t:6.1f}s")
        last_warm = sum(warm)
        warm_all += warm
        if a.keep_warm and rep == a.reps:
            break

    log("\n" + "=" * 58)
    rows = []
    for name, tot, times in (("cold (per-process)", last_cold, cold_all),
                             ("warm (resident)", last_warm, warm_all)):
        avg = (sum(times) / len(times)) if times else 0.0
        rows.append((name, tot, avg, median(times)))
    log(f"{'':22}{'total':>10}{'per job':>12}{'median':>10}")
    for name, tot, avg, med in rows:
        log(f"{name:22}{tot:9.1f}s{avg:10.1f}s{med:9.1f}s")
    if last_cold > 0:
        log(f"{'saved':22}{last_cold - last_warm:9.1f}s"
            f"{'':12}{100.0 * (last_cold - last_warm) / last_cold:8.1f}% faster")
    log("=" * 58)
    log(f"artifacts: {tmp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
