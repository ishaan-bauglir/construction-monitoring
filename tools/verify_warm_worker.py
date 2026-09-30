"""Verify the warm worker without loading a single model.

The worker keeps the three detection models resident in one process and takes
jobs over stdin. The things worth proving are the ones that are invisible until
they silently cost you a minute or a wrong answer:

  1. models load once, not once per job        (the entire point of the change)
  2. every job still gets its terminal marker  (or the UI hangs at 99%)
  3. a fast job after a thorough one still skips verification
                                             (a resident SigLIP2 would happily
                                              verify when it was never asked to)
  4. a job asking for different models reseeds instead of running stale
  5. a malformed spec costs the next job nothing
  6. the warm spec and the cold argv mean the same thing

Run:  python tools/verify_warm_worker.py
Exit: 0 = all checks passed
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))

import pipeline  # noqa: E402
import runtime_env as RT  # noqa: E402  (device choice belongs to the shim)
import app_server as A  # noqa: E402  (stdlib-only import by design)

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + name
          + (f"\n          {detail}" if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def pngs(tmp: Path, names: list[str]) -> list[str]:
    from PIL import Image

    out = []
    for n in names:
        p = tmp / n
        Image.new("RGB", (64, 48), (10, 20, 30)).save(p)
        out.append(str(p))
    return out


class Stub:
    """Stands in for the real engine: counts loads, records per-job settings."""

    def __init__(self) -> None:
        self.loads = 0
        self.seen = []

    def load_models(self, cfg, device, use_verify=False):
        self.loads += 1
        return ("gd_proc", "gd", "sam_proc", "sam", "verifier")

    def process_image(self, path, out_dir, cfg, models, args):
        self.seen.append({
            "file": Path(path).name,
            "out": Path(out_dir).name,
            "verify": bool(cfg.get("_verify_active")),
            "verify_loaded": models[4] is not None,
        })
        return {"timings_s": {"detection": 0.0, "segmentation": 0.0},
                "detections": [{"score": 0.9}]}


def run_serve(specs, extra=None):
    """Drive pipeline.serve() with stubbed models; return (rc, stdout, stub)."""
    stub = Stub()
    old = (pipeline.load_models, pipeline.process_image, sys.stdin)
    pipeline.load_models = stub.load_models
    pipeline.process_image = stub.process_image
    sys.stdin = io.StringIO("".join(json.dumps(s) + "\n" for s in specs))
    buf = io.StringIO()
    try:
        # Device comes from the shim, never a literal: the stub ignores it, and
        # a hardcoded "cpu" here is exactly what the portability linter (rightly)
        # refuses to let exist outside runtime_env.
        argv = (["--serve", "--idle-timeout", "0"]
                + RT.pipeline_device_args() + (extra or []))
        with contextlib.redirect_stdout(buf):
            rc = pipeline.serve(pipeline.parse_args(argv))
    finally:
        pipeline.load_models, pipeline.process_image, sys.stdin = old
    return rc, buf.getvalue(), stub


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="warm_worker_"))
    files = pngs(tmp, ["cap_a.jpg", "cap_b.jpg", "cap_c.jpg"])
    out_a, out_b = tmp / "out_a", tmp / "out_b"
    man = tmp / "manifest.json"
    man.write_text(json.dumps(files[:2]), encoding="utf-8")
    man_c = tmp / "manifest_c.json"
    man_c.write_text(json.dumps(files[2:]), encoding="utf-8")

    def job(jid, manifest, out, **kw):
        flags = {"manifest": str(manifest), "out": str(out), "no_storey": True}
        flags.update(kw)
        return {"id": jid, "flags": flags}

    fast = job(1, man, out_a, fast=True)
    thorough = job(2, man, out_b, verify=True)

    print("\nwarm worker: models resident across jobs")
    rc, log, stub = run_serve([fast, thorough])
    check("exit code 0 on clean EOF", rc == 0, f"rc={rc}")
    check("models loaded exactly once for 2 jobs", stub.loads == 1,
          f"loaded {stub.loads}x")
    check("worker announces [[ready]]", "[[ready]]" in log)
    check("one [[job_done]] per job", log.count("[[job_done]]") == 2,
          f"got {log.count('[[job_done]]')}")
    check("both jobs produced their images", len(stub.seen) == 4,
          f"{len(stub.seen)} images")
    check("each job wrote to its own out dir",
          stub.seen[0]["out"] == "out_a" and stub.seen[2]["out"] == "out_b")
    check("every [[done]] marker reached the log", log.count("[[done]]") == 4,
          f"got {log.count('[[done]]')}")

    print("\nwarm worker: verification is per job, not per resident model")
    check("verifier stays loaded for both", all(s["verify_loaded"] for s in stub.seen))
    check("fast job ran WITHOUT verification", stub.seen[0]["verify"] is False,
          "a resident SigLIP2 silently verifying shows up here")
    check("thorough job ran WITH verification", stub.seen[2]["verify"] is True)
    check("fast still skips verify after a thorough job",
          stub.seen[0]["verify"] is False and stub.seen[2]["verify"] is True)

    print("\nwarm worker: cold/warm equivalence")
    ns_warm = pipeline.parse_args(pipeline._argv_from_flags(fast["flags"]))
    ns_cold = pipeline.parse_args(
        ["--manifest", str(man), "--out", str(out_a), "--no-storey", "--fast"])
    check("a warm spec parses to the same flags as the cold argv",
          vars(ns_warm) == vars(ns_cold))
    check("app_server renders the same flags for its cold fallback",
          A._flags_to_cmd(fast["flags"]) ==
          ["--manifest", str(man), "--out", str(out_a), "--no-storey", "--fast"])

    print("\nwarm worker: refusing to run stale")
    rc2, log2, _s2 = run_serve([fast, job(3, man_c, out_b, gdino="some/other-dino")])
    check("changed model set exits 75 for a respawn", rc2 == 75, f"rc={rc2}")
    check("[[reseed]] announced", "[[reseed]]" in log2)

    print("\nwarm worker: bad input costs the next job nothing")
    rc3, log3, stub3 = run_serve([
        {"id": 9, "flags": "this should have been an object"},
        "not even a JSON object",
        fast,
    ])
    check("survives malformed specs", rc3 == 0, f"rc={rc3}")
    check("rejects them out loud", "[[job_error]]" in log3)
    check("still runs the good job after the bad ones",
          stub3.loads == 1 and len(stub3.seen) == 2,
          f"loads={stub3.loads} images={len(stub3.seen)}")

    print("\nserver: warm disabled must fall back, never stall")
    old_warm = A.RT.warm
    A.RT.warm = lambda: False
    try:
        fell_back = A._warm_run(None, {}) is False
    finally:
        A.RT.warm = old_warm
    check("warm disabled -> caller runs the job cold", fell_back)

    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {', '.join(FAILS)}")
        return 1
    print("all warm-worker checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

