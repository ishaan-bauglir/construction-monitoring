"""Identify which storey a capture frames - VLM ladder with an on-disk cache.

Progress counting is floor-anchored: geometry (slab decks + vertical bands)
numbers the floors it can see, and THIS script supplies the absolute anchor -
the storey the photo was actually taken on - written to
``outputs/<stem>.storey.json`` for ``progress_counts.storey_anchor`` to read.
A manual ``captures.json`` ``storey`` always wins over this record (checked
here too, so a manually-anchored capture never pays for a VLM call).

Provider ladder (the first provider whose question ladder yields a parseable
floor wins; the model is cached for the whole process):

1. ``hf``     - the local HF snapshot of vikhyatk/moondream2 through
                 transformers (trust_remote_code). Repairs a snapshot that is
                 missing its ``*.py`` files from the hub when online.
2. ``ollama`` - the running Ollama service (model ``moondream``), the exact
                 HTTP path describe_element.py already uses.

Inside a provider, ``LADDER`` asks a short plain "floor" question first and
falls through to the top-or-lower rung and a bare caption; answered text is
parsed by ``parse_storey_answer`` into an absolute ``storey_index`` or a
symbolic ``storey_symbol`` ("top"/"lower"), and the winning answer plus every
attempt are kept in the cached JSON for audit.

Everything is best-effort: any failure becomes a JSON line with ``ok: false``
and the caller (pipeline.py / app_server.py) logs it and moves on.  Outside
the ``hf`` rung and image encoding the script is stdlib-only, so it keeps
working with torch switched off (it just falls through to Ollama).

Usage (pick the block for YOUR platform - this file is shared by both):
  Windows:  .venv/Scripts/python.exe scripts/storey_identify.py
  Linux:    .venv/bin/python       scripts/storey_identify.py
  options:  --provider ollama
            --out projects/test-site2/outputs --stems a,b --force
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import progress_counts as pc  # noqa: E402  (same-dir, stdlib-only helpers)
import runtime_env as RT  # noqa: E402  (platform shim: device selection)

HF_REPO = "vikhyatk/moondream2"
HF_REVISION = "2025-01-09"
OLLAMA_MODEL = "moondream"

VERBOSE_CONSTRUCTION_PROMPT = (
    "As a civil and structural site inspection engineer, analyze this construction photo in detail. "
    "1. Identify the current physical construction site state (e.g. column shuttering and formwork, "
    "rebar cage installation, shoring props, floor slab casting, or superstructure framing). "
    "2. State which floor of the building is actively under construction (ground floor, 1st floor, 2nd floor, top floor, etc.). "
    "3. State the condition of each visible lower and upper floor level."
)

# Question ladder inside every provider rung - the first rung whose answer
# parses to a floor wins, and every attempt is kept in the .storey.json audit
# log.
LADDER = (
    ("floor-under-construction",
     "Which floor of the building is under construction in this photo?"),
    ("floor-of-photo",
     "What floor of the building does this photo show?"),
    ("top-or-lower",
     "Are the construction workers working on the top floor or on a lower floor?"),
    ("caption", "Caption this image."),
)
# Back-compat aliases for callers/tests that still import the old constants.
_PROMPT_HF = LADDER[0][1]
_PROMPT_OLLAMA = LADDER[0][1]

_P_GROUND = re.compile(r"\b(?:ground floor|ground level|gf)\b", re.I)
_P_ORD = re.compile(
    r"\b(1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th|first|second|third|"
    r"fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+"
    r"(?:floor|storey|story|level)\b", re.I)
_P_NUM = re.compile(r"\b(?:floor|storey|story|level)\s*[:#-]?\s*(\d{1,2})\b", re.I)
_P_LTR = re.compile(r"\bF(\d{1,2})\b")
_P_TOP = re.compile(r"\b(?:top|topmost|uppermost|highest)\s+"
                    r"(?:floor|storey|story|level)\b", re.I)
_P_LOW = re.compile(r"\b(?:lower|bottom|lowest)\s+"
                    r"(?:floor|storey|story|level)\b", re.I)


def parse_storey_answer(text):
    """Answer -> {"index", "symbol", "phrase", "confidence"} floor reference.

    ``index`` is absolute floor numbering in the site's own speech - ground =
    0, first = 1, second = 2 ... - the same convention as
    ``progress_counts.parse_storey_index``.  ``symbol`` covers answers that
    are real but not absolute ("top floor", "lower floor"): they cannot
    number the stack, so callers keep the geometric floor numbers and only
    record the evidence.  The earliest mention wins (models put the photo's
    own floor first); a floor mention beats a bare symbol at the same
    position.  Deliberately does NOT fall back to bare-digit scanning of the
    whole answer: "3 columns on level 2" would otherwise yield floor 31 from
    the digits '3' and '2'.
    """
    s = str(text or "")
    hits = []  # (position, priority, kind, value)
    for m in _P_ORD.finditer(s):
        word = m.group(1).lower()
        for w, idx in pc.STOREY_WORDS:
            if w == word:
                hits.append((m.start(), 0, "index", idx))
                break
    for m in _P_GROUND.finditer(s):
        hits.append((m.start(), 1, "index", 0))
    for rx in (_P_NUM, _P_LTR):
        for m in rx.finditer(s):
            hits.append((m.start(), 2, "index", max(0, int(m.group(1)) - 1)))
    for m in _P_TOP.finditer(s):
        hits.append((m.start(), 3, "symbol", "top"))
    for m in _P_LOW.finditer(s):
        hits.append((m.start(), 4, "symbol", "lower"))
    if not hits:
        return {"index": None, "symbol": None, "phrase": None,
                "confidence": "low"}
    hits.sort(key=lambda h: (h[0], h[1]))
    _pos, _pri, kind, value = hits[0]
    phrase = s.strip()[:120]
    if kind == "index":
        return {"index": value, "symbol": None, "phrase": phrase,
                "confidence": "high"}
    return {"index": None, "symbol": value, "phrase": phrase,
            "confidence": "medium"}


def parse_storey_text(text):
    """(index | None, confidence) - legacy wrapper over parse_storey_answer."""
    got = parse_storey_answer(text)
    return got["index"], got["confidence"]


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #

_HF: dict = {}


def _load_image(path: Path, max_side: int = 1024):
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side))
    return img


def _attempt_log(rung: str, prompt: str, answer: str, got: dict,
                 error: str | None = None) -> dict:
    """One ladder rung's outcome, kept verbatim for the audit trail."""
    return {"rung": rung, "prompt": prompt, "answer": str(answer or "").strip(),
            "index": got.get("index"), "symbol": got.get("symbol"),
            "confidence": got.get("confidence"), "error": error}


def _hf_ask_once(model, image, prompt: str) -> str:
    """One question to a moondream2 build, across its API generations.

    The 2025-01-09 revision exposes ``query(image, question)`` returning
    ``{"answer": ...}``; older builds expose ``ask``/``answer`` or the classic
    ``encode`` -> ``generate`` -> ``decode`` triple.
    """
    if hasattr(model, "query"):
        out = model.query(image=image, question=prompt)
        if isinstance(out, dict):
            out = out.get("answer") or ""
    elif hasattr(model, "ask"):
        out = model.ask(image, prompt)
    elif hasattr(model, "answer"):
        out = model.answer(image, prompt)
    else:  # classic moondream API: encode -> generate -> decode
        enc = model.encode(image=image, question=prompt)
        try:
            tokens = model.generate(enc, max_new_tokens=48)
        except TypeError:
            tokens = model.generate(enc)
        out = model.decode(tokens, trim=True)
    if isinstance(out, (tuple, list)):
        out = out[0]
    return str(out).strip()


def _ask_hf(image_path: Path) -> list:
    """Rung 1: local moondream2 snapshot; returns the ladder attempt log."""
    import os
    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    try:  # repair snapshots downloaded without the repo's *.py code files
        from huggingface_hub import snapshot_download
        snapshot_download(HF_REPO, revision=HF_REVISION, allow_patterns=["*.py"])
    except Exception:  # noqa: BLE001 - complete cache or offline: not fatal
        pass
    import torch
    from transformers import AutoModelForCausalLM
    if _HF.get("model") is None:
        # The shim decides: 'cpu' on the laptop, 'cuda' on the GPU box.  Fall
        # back to CPU if the configured device is not actually usable, so a
        # broken CUDA install degrades instead of raising here.
        device = RT.device()
        if device == "cuda" and not torch.cuda.is_available():
            device = "cpu"
        model = AutoModelForCausalLM.from_pretrained(
            HF_REPO, revision=HF_REVISION, trust_remote_code=True,
            torch_dtype="auto").to(device).eval()
        _HF["model"] = model
    model = _HF["model"]
    image = _load_image(image_path, max_side=1024)
    attempts: list = []
    for rung, prompt in LADDER:
        try:
            answer = _hf_ask_once(model, image, prompt)
            error = None
        except Exception as exc:  # noqa: BLE001 - next rung decides
            answer, error = "", f"{type(exc).__name__}: {exc}"[:300]
        got = parse_storey_answer(answer)
        attempts.append(_attempt_log(rung, prompt, answer, got, error))
        if got["index"] is not None or got["symbol"]:
            break
    return attempts


def _ask_ollama(image_path: Path, timeout: int = 180) -> list:
    """Rung 2: the running Ollama service; returns the ladder attempt log.

    Automatically resolves between high-capacity GPU tier (Qwen2.5-VL 72B/7B)
    and lightweight CPU tier (Moondream). When running on GPU, it tries the
    rich civil-engineering prompt first to gather comprehensive site state
    and active floor analysis.
    """
    from describe_element import _ollama_generate, resolve_local_vlm_model
    model_name, is_gpu_tier = resolve_local_vlm_model()

    buf = io.BytesIO()
    _load_image(image_path, max_side=1024 if is_gpu_tier else 768).save(
        buf, format="JPEG", quality=88)
    attempts: list = []

    # If high-capacity VLM (e.g. Qwen2.5-VL on H200 server), run the verbose civil analysis prompt first
    ladder_to_run = list(LADDER)
    if is_gpu_tier:
        ladder_to_run.insert(0, ("verbose-construction-state", VERBOSE_CONSTRUCTION_PROMPT))

    for rung, prompt in ladder_to_run:
        raw, last_err = "", None
        temps = (0.0, 0.7) if not is_gpu_tier else (0.1,)
        for temp in temps:
            try:
                raw = _ollama_generate(buf.getvalue(), prompt, timeout=timeout,
                                       images=1, temperature=temp,
                                       model=model_name)
            except Exception as exc:  # noqa: BLE001 - next retry decides
                last_err = (f"{type(exc).__name__}: {exc} "
                            f"(is `ollama serve` running with {model_name}?)")
                continue
            if str(raw or "").strip():
                break
        answer = str(raw or "").strip()
        got = parse_storey_answer(answer)
        attempts.append(_attempt_log(rung, prompt, answer, got,
                                     None if answer else
                                     (last_err or "empty answer")))
        if got["index"] is not None or got["symbol"]:
            break
    if not any(a["answer"] for a in attempts):
        raise RuntimeError(attempts[-1]["error"] or "empty answer on every rung")
    return attempts


def ask_storey(image_path: Path, provider: str = "auto",
               timeout: int = 180) -> dict:
    """Walk the provider ladder; the first parseable floor wins."""
    rungs = {"hf": lambda p: _ask_hf(p),
             "ollama": lambda p: _ask_ollama(p, timeout)}
    order = ["hf", "ollama"] if provider == "auto" else [provider]
    errors: dict = {}
    for name in order:
        t0 = time.time()
        try:
            attempts = rungs[name](image_path)
        except Exception as exc:  # noqa: BLE001 - ladder: record + fall through
            errors[name] = f"{type(exc).__name__}: {exc}"[:300]
            continue
        won = next((a for a in attempts
                    if a.get("index") is not None or a.get("symbol")), None)
        if won is None:
            errors[name] = ("no floor in any answer: "
                            + "; ".join(f"{a['rung']}={a['answer'][:60]!r}"
                                        for a in attempts))[:300]
            continue
        idx, sym = won.get("index"), won.get("symbol")
        label = (pc.ordinal_label(idx) if isinstance(idx, int)
                 else "Top floor" if sym == "top" else "Lower floor")
        from describe_element import resolve_local_vlm_model
        resolved_model, _ = resolve_local_vlm_model()
        return {"ok": True, "provider": name, "model": resolved_model if name == "ollama" else HF_REPO,
                "storey_index": idx,
                "storey_symbol": sym, "storey_label": label,
                "confidence": won.get("confidence") or
                ("high" if isinstance(idx, int) else "medium"),
                "answer": won.get("answer") or "", "attempts": attempts,
                "elapsed_s": round(time.time() - t0, 2), "errors": errors}
    return {"ok": False, "errors": errors}


# --------------------------------------------------------------------------- #
# Resolution, manual override, cache
# --------------------------------------------------------------------------- #

def resolve_image(out_dir: Path, stem: str, image_field: str) -> Path | None:
    """Find the source photo for a stem in either project layout.

    ``image`` in *_instances.json is repo-relative at the root
    (``sample_images\\x.jpg``), an absolute path, or a URL-ish
    ``/projects/...`` string inside a project - try them all, then fall back
    to a stem search in uploads/ and sample_images/.
    """
    cands: list = []
    if image_field:
        p = Path(image_field)
        cands.append(p)
        rel = str(image_field).replace("\\", "/").lstrip("/")
        cands.append(ROOT / rel)
        if "uploads/" in rel:
            cands.append(out_dir.parent / rel.split("uploads/", 1)[1])
    for base in (out_dir.parent / "uploads", ROOT / "sample_images",
                 ROOT / "uploads"):
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            cands.append(base / (stem + ext))
    seen: set = set()
    for c in cands:
        try:
            key = str(c)
            if key in seen:
                continue
            seen.add(key)
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def manual_storey(out_dir: Path, stem: str) -> str:
    """Non-empty captures.json ``storey`` for this stem (the winning anchor)."""
    for meta_path in (out_dir.parent / "captures.json",
                      ROOT / "config" / "captures.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        m = meta.get(stem) if isinstance(meta, dict) else None
        v = str(m.get("storey") or "").strip() if isinstance(m, dict) else ""
        if v:
            return v
    return ""


def process_stem(out_dir: Path, stem: str, provider: str, timeout: int,
                 force: bool) -> dict:
    cache = out_dir / f"{stem}.storey.json"
    base = {"stem": stem}
    if cache.is_file() and not force:
        return {**base, "status": "cached"}
    manual = manual_storey(out_dir, stem)
    if manual:
        return {**base, "status": "manual", "storey": manual}
    image_field = ""
    rep = out_dir / f"{stem}_instances.json"
    if rep.is_file():
        try:
            image_field = str(json.loads(rep.read_text(encoding="utf-8"))
                              .get("image") or "")
        except (OSError, json.JSONDecodeError):
            pass
    image = resolve_image(out_dir, stem, image_field)
    if image is None:
        return {**base, "status": "failed",
                "errors": {"image": f"no source image found for {stem}"}}
    t0 = time.time()
    res = ask_storey(image, provider=provider, timeout=timeout)
    if not res.get("ok"):
        return {**base, "status": "failed", "errors": res.get("errors") or {}}
    rec = {k: res[k] for k in ("provider", "model", "storey_index", "storey_symbol",
                               "storey_label", "confidence", "answer",
                               "attempts", "errors")}
    rec.update(stem=stem, image=str(image), source=res.get("provider"),
               generated_at=datetime.now().isoformat(timespec="seconds"),
               elapsed_s=round(time.time() - t0, 2))
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    tmp.replace(cache)  # atomic: a reader never sees a half-written anchor
    return {**base, "status": "ok", "storey_index": res["storey_index"],
            "storey_symbol": res.get("storey_symbol"),
            "storey_label": res["storey_label"], "provider": res["provider"]}


def main() -> int:
    ap = argparse.ArgumentParser(
        description="VLM storey anchor -> <stem>.storey.json")
    ap.add_argument("--out", default=str(ROOT / "outputs"),
                    help="directory holding <stem>_instances.json")
    ap.add_argument("--stems", default="",
                    help="comma-separated stems (default: every uncached one)")
    ap.add_argument("--provider", choices=["auto", "hf", "ollama"], default="auto")
    ap.add_argument("--timeout", type=int, default=180, help="per-call seconds")
    ap.add_argument("--force", action="store_true", help="recompute cached stems")
    ap.add_argument("--limit", type=int, default=0, help="process first N (0 = all)")
    args = ap.parse_args()

    out_dir = Path(args.out)
    stems = [s.strip() for s in args.stems.split(",") if s.strip()]
    if not stems:
        stems = sorted(p.name[:-len("_instances.json")]
                       for p in out_dir.glob("*_instances.json"))
    if args.limit > 0:
        stems = stems[: args.limit]
    if not stems:
        print(json.dumps({"ok": True, "status": "empty",
                          "detail": f"no *_instances.json in {out_dir}"}))
        return 0

    counts: dict = {"ok": 0, "cached": 0, "manual": 0, "failed": 0}
    for stem in stems:
        res = process_stem(out_dir, stem, args.provider, args.timeout, args.force)
        counts[res["status"]] = counts.get(res["status"], 0) + 1
        print(json.dumps(res, ensure_ascii=False), flush=True)
    print(json.dumps({"ok": counts["failed"] == 0, "summary": counts,
                      "out": str(out_dir)}, ensure_ascii=False))
    return 0 if counts["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

