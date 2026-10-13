"""Deep describe via local Ollama (Moondream) - part 1/3: header + prompt."""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import runtime_env as RT
except Exception:
    RT = None

OLLAMA_HOST = "http://127.0.0.1:11434"
OLLAMA_MODEL = "moondream"
DEFAULT_GPU_VLM = "qwen2.5-vl:72b"
DEFAULT_GPU_VLM_FALLBACK = "qwen2.5-vl:7b"
DEFAULT_CPU_VLM = "moondream"

PRIORITIES = (
    "what the object is (identity, in construction terms if applicable)",
    "what it is made of (material)",
    "its state in the construction sequence",
    "condition and any visible defects (cracks, rust, damage, spills, wear)",
    "rough quantity or count if multiple similar items are visible",
    "where it is / what it is next to (position and immediate context)",
    "one notable detail a site engineer would want to know",
)
# NOTE (verified live): the Ollama `moondream` build answers caption/describe
# prompts but returns EMPTY for QA-style prompts ("What is...?", "Answer:").
# So both description and tags come from ONE describe call; tags are mined
# from the description text with keyword lists, not follow-up questions.
_DESC_INSTR = ("Describe what you see in this photo in one short paragraph. "
               "Name the main object, its colour and material, its state "
               "(new, in use, stored, finished, damaged), how many are "
               "visible, and where it is / what it is next to.")


def build_prompt(known_class: str, phrase: str, identity: str = "",
                 hints: list | None = None) -> str:
    claim = ""
    if known_class:
        claim = f" The main object is: {known_class}."
    if phrase and phrase.lower() != str(known_class).lower():
        claim += f" (also described as: {phrase})"
    claim = ""
    if known_class:
        claim = f" The main object is: {known_class}."
    if phrase and phrase.lower() != str(known_class).lower():
        claim += f" (also described as: {phrase})"
    if identity and identity.lower() not in claim.lower():
        claim += f" An image classifier identified it as: {identity}."
    if hints:
        top = "; ".join(f"{h['label']} ({h['score']:.0%})"
                        for h in hints[:3])
        claim += (f" A trained classifier ranked the most likely objects as: "
                  f"{top}. Your description MUST be consistent with the "
                  "top-ranked of these unless the image very clearly shows "
                  "something else. Do NOT invent exotic objects (urns, "
                  "statues, furniture) that contradict the classifier.")
    return _DESC_INSTR + claim


def mine_tags(desc: str):
    """Mine colour/material/state tags from description text (QA is dead)."""
    d = (desc or "").lower()
    tags: list = []

    def first(words):
        for w in words:
            if re.search(r"\b" + re.escape(w) + r"\b", d):
                return w
        return None

    c = first(["yellow", "blue", "red", "orange", "green", "grey", "gray",
               "white", "black", "brown", "rusty", "silver", "beige"])
    if c:
        tags.append({"key": "colour", "value": c})
    m = first(["concrete", "steel", "timber", "wood", "wooden", "plastic",
               "metal", "brick", "masonry", "glass", "fabric", "rubber"])
    if m:
        tags.append({"key": "material", "value": m})
    s = first(["under construction", "new", "fresh", "stored", "stacked",
               "in use", "finished", "damaged", "rusted", "weathered",
               "abandoned"])
    if s:
        tags.append({"key": "state", "value": s})
    n = re.search(r"\b(one|two|three|four|five|six|several|many|multiple|"
                  r"single|a pair of|a stack of|a pile of)\b", d)
    if n:
        tags.append({"key": "count", "value": n.group(1)})
    return tags[:6]
_IDENT_WORDS = {
    "column", "wall", "slab", "beam", "barrel", "drum", "pallet", "rebar",
    "scaffold", "formwork", "excavator", "worker", "helmet", "hard hat",
    "barrow", "skip", "bin", "bags", "blocks", "brick", "conduit", "pipe",
    "crate", "tank", "mesh", "pile", "stack", "rubble", "sand", "cement",
    "concrete", "steel", "timber", "wood", "bucket",
}


def parse_answer(text: str):
    text = (text or "").strip()
    if not text:
        return "", []
    tag_re = re.compile(r"^([A-Za-z][A-Za-z _/-]{1,24})\s*:\s*(.{1,120})$")
    tags: list = []
    desc_lines: list = []
    for ln in text.splitlines():
        ln = ln.strip().strip("-*").strip()
        if not ln:
            continue
        m = tag_re.match(ln)
        if m:
            tags.append({"key": m.group(1).strip().lower(),
                         "value": m.group(2).strip()})
        else:
            desc_lines.append(ln)
    desc = " ".join(desc_lines).strip()
    parts = re.split(r"(?<=[.!?])\s+", desc)
    if len(parts) > 3:
        desc = " ".join(parts[:3])
    return desc, tags[:6]
def cross_check(description: str, identity, cls: str):
    d = (description or "").lower()
    hay = " ".join([str(identity or ""), str(cls or "")]).lower()
    if not d or not hay.strip():
        return None
    hits = [w for w in _IDENT_WORDS if w in d and w in hay]
    if hits:
        return True
    words = set(re.findall(r"[a-z][a-z\- ]{2,}", hay))
    rivals = [w for w in _IDENT_WORDS if w in d and w not in hay]
    if rivals and words:
        return False
    return None

def _load_vlm_config() -> dict:
    """Load VLM config from config/settings.json + environment variables.

    To switch from local Ollama to OpenAI / OpenRouter / Anthropic / Gemini:
    just paste your api_key in config/settings.json under 'vlm.api_key', or set
    environment variable VLM_API_KEY or OPENAI_API_KEY.
    """
    cfg = {
        "provider": "ollama",
        "api_key": "",
        "model": "",
        "endpoint": "",
    }
    settings_file = ROOT / "config" / "settings.json"
    if settings_file.exists():
        try:
            with open(settings_file, "r", encoding="utf-8") as f:
                s = json.load(f).get("vlm", {})
                if isinstance(s, dict):
                    cfg.update({k: v for k, v in s.items() if v is not None})
        except Exception:
            pass

    env_key = (os.environ.get("VLM_API_KEY")
               or os.environ.get("OPENAI_API_KEY")
               or os.environ.get("OPENROUTER_API_KEY")
               or os.environ.get("ANTHROPIC_API_KEY")
               or os.environ.get("GEMINI_API_KEY"))
    if env_key:
        cfg["api_key"] = env_key

    env_provider = os.environ.get("VLM_PROVIDER")
    if env_provider:
        cfg["provider"] = env_provider.lower()

    env_model = os.environ.get("VLM_MODEL")
    if env_model:
        cfg["model"] = env_model

    key = cfg["api_key"].strip()
    if key and (cfg["provider"] == "ollama" or not cfg["provider"]):
        if key.startswith("sk-or-"):
            cfg["provider"] = "openrouter"
        elif key.startswith("sk-ant-"):
            cfg["provider"] = "anthropic"
        elif key.startswith("AIza"):
            cfg["provider"] = "gemini"
        elif key.startswith("sk-"):
            cfg["provider"] = "openai"
        else:
            cfg["provider"] = "openai"

    return cfg


def _cloud_generate(image_bytes: bytes, prompt: str, vlm_cfg: dict,
                    timeout: int = 60, temperature: float = 0.2) -> str:
    """Generic cloud VLM caller using stdlib urllib (zero external dependencies)."""
    provider = vlm_cfg.get("provider", "openai").lower()
    api_key = vlm_cfg.get("api_key", "").strip()
    model = vlm_cfg.get("model", "").strip()
    b64_img = base64.b64encode(image_bytes).decode("ascii")

    if provider in ("anthropic", "claude"):
        endpoint = vlm_cfg.get("endpoint") or "https://api.anthropic.com/v1/messages"
        model = model or "claude-3-5-sonnet-20241022"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": model, "max_tokens": 300, "temperature": temperature,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64_img}},
                    {"type": "text", "text": prompt},
                ],
            }],
        }
        req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            content = data.get("content") or []
            return "".join(c.get("text", "") for c in content if c.get("type") == "text").strip()

    if provider in ("gemini", "google"):
        model = model or "gemini-1.5-flash"
        endpoint = (vlm_cfg.get("endpoint")
                    or f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}")
        headers = {"Content-Type": "application/json"}
        payload = {
            "contents": [{
                "parts": [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": b64_img}},
                ],
            }],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 300},
        }
        req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts).strip()
            return ""

    # Default: OpenAI / OpenRouter / compatible
    if provider == "openrouter":
        endpoint = vlm_cfg.get("endpoint") or "https://openrouter.ai/api/v1/chat/completions"
        model = model or "google/gemini-flash-1.5"
    else:
        endpoint = vlm_cfg.get("endpoint") or "https://api.openai.com/v1/chat/completions"
        model = model or "gpt-4o-mini"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    payload = {
        "model": model, "temperature": temperature, "max_tokens": 300,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
            ],
        }],
    }
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if choices:
            return (choices[0].get("message", {}).get("content") or "").strip()
        return ""



def _list_ollama_models(host: str = OLLAMA_HOST, timeout: int = 4) -> list[str]:
    """Return model names currently installed in local Ollama service."""
    try:
        req = urllib.request.Request(f"{host.rstrip('/')}/api/tags")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = data.get("models") or []
            return [m.get("name", "") for m in models if isinstance(m, dict) and m.get("name")]
    except Exception:
        return []


def resolve_local_vlm_model(vlm_cfg: dict | None = None) -> tuple[str, bool]:
    """Resolve the optimal local VLM model name based on available hardware.

    Returns:
        (model_name, is_gpu_tier)
    - If explicit 'model' is configured in settings or VLM_MODEL, that wins.
    - If running on GPU / CUDA (e.g. H200 server):
        Picks high-capacity open VLM (qwen2.5-vl:72b, falling back to 7b, or
        any installed vision model).
    - If running on CPU:
        Picks lightweight moondream (1.8B) for fast, low-RAM execution.
    """
    cfg = vlm_cfg or _load_vlm_config()
    explicit = str(cfg.get("model") or "").strip()
    if explicit:
        return explicit, ("qwen" in explicit.lower() or "72b" in explicit.lower() or "7b" in explicit.lower())

    auto_tier = cfg.get("auto_tier", True)
    if not auto_tier:
        return str(cfg.get("cpu_model") or OLLAMA_MODEL), False

    # Probe hardware
    has_gpu = False
    if RT is not None:
        try:
            dev = RT.device()
            has_gpu = (dev.startswith("cuda") or RT.gpu_present())
        except Exception:
            has_gpu = False

    host = cfg.get("endpoint") or OLLAMA_HOST
    installed = _list_ollama_models(host=host)

    if has_gpu:
        wanted_gpu = cfg.get("gpu_model") or DEFAULT_GPU_VLM
        wanted_fb = cfg.get("gpu_model_fallback") or DEFAULT_GPU_VLM_FALLBACK

        # Check installed models if Ollama is responsive
        if installed:
            for cand in (wanted_gpu, wanted_fb, "qwen2.5-vl:72b", "qwen2.5-vl:7b", "llama3.2-vision", "llava:34b", "llava:13b", "llava"):
                for m in installed:
                    if cand.lower() in m.lower():
                        return m, True
        # If Ollama has not responded yet or models match config, default to configured GPU model
        return wanted_gpu, True

    # CPU environment: moondream
    wanted_cpu = cfg.get("cpu_model") or DEFAULT_CPU_VLM
    if installed:
        for m in installed:
            if wanted_cpu.lower() in m.lower():
                return m, False
    return wanted_cpu, False


def _ollama_generate(image_bytes: bytes, prompt: str, timeout: int = 180,
                     images: int = 1, temperature: float = 0.0,
                     model: str = "", num_predict: int = 0):
    if not model:
        model, is_gpu = resolve_local_vlm_model()
        if not num_predict:
            num_predict = 512 if is_gpu else 220
    elif not num_predict:
        is_gpu = ("qwen" in model.lower() or "72b" in model.lower() or "7b" in model.lower() or "34b" in model.lower())
        num_predict = 512 if is_gpu else 220

    payload = {
        "model": model, "prompt": prompt, "stream": False,
        "options": {"temperature": temperature, "num_predict": num_predict},
    }
    if image_bytes:
        payload["images"] = ([base64.b64encode(image_bytes).decode("ascii")]
                             * max(1, images))
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        OLLAMA_HOST + "/api/generate", data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (data.get("response") or "").strip()


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def describe(crop_path: str, identity: str = "", cls: str = "",
             phrase: str = "", max_side: int = 768, timeout: int = 180,
             hints: list | None = None):
    t0 = time.time()
    vlm_cfg = _load_vlm_config()
    is_cloud = bool(vlm_cfg.get("api_key", "").strip())
    resolved_local_model, is_gpu_tier = resolve_local_vlm_model(vlm_cfg)
    model_name = vlm_cfg.get("model") or (f"{vlm_cfg['provider']}-cloud" if is_cloud else resolved_local_model)

    result = {"ok": False, "model": model_name, "provider": vlm_cfg["provider"],
              "description": "", "tags": [], "agree": None, "elapsed_s": 0.0,
              "errors": {}}
    try:
        from PIL import Image, ImageOps
    except Exception as exc:
        result["errors"]["pillow"] = f"{type(exc).__name__}: {exc}"
        return result
    try:
        image = Image.open(crop_path)
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as exc:
        result["errors"]["load"] = f"{type(exc).__name__}: {exc}"
        return result
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=88)
    prompt = build_prompt(cls, phrase, identity, hints=hints)

    raw = ""
    last_err = None

    if is_cloud:
        try:
            _log(f"using cloud VLM provider '{vlm_cfg['provider']}' (model: {model_name})")
            raw = _cloud_generate(buf.getvalue(), prompt, vlm_cfg, timeout=timeout)
        except Exception as exc:
            last_err = f"Cloud VLM ({vlm_cfg['provider']}) error: {type(exc).__name__}: {exc}"
            _log(last_err)
    else:
        # Moondream (Ollama build) intermittently returns EMPTY answers for some
        # crops at temperature 0 (verified live). Escalate temperature + simplify
        # the prompt on retries before giving up gracefully.
        attempts = ((prompt, 0.0), (prompt, 0.7),
                    ("Caption this image.", 0.7))
        for att_prompt, att_temp in attempts:
            try:
                raw = _ollama_generate(buf.getvalue(), att_prompt,
                                       timeout=timeout, images=1,
                                       temperature=att_temp,
                                       model=resolved_local_model)
                _log(f"attempt(temp={att_temp}) raw answer: {raw[:200]!r}")
            except Exception as exc:
                last_err = (f"{type(exc).__name__}: {exc} "
                            "(is `ollama serve` running?)")
                continue
            if raw.strip():
                break

    if not raw.strip():
        if last_err:
            result["errors"]["vlm"] = last_err
        else:
            result["errors"]["vlm"] = "empty answer from model"
        result["elapsed_s"] = round(time.time() - t0, 2)
        return result
    desc, _parsed = parse_answer(raw)
    tags = mine_tags(desc) or _parsed
    result["description"] = desc
    result["tags"] = tags
    result["agree"] = cross_check(desc, identity, cls or "")
    result["ok"] = bool(desc) or bool(tags)
    result["elapsed_s"] = round(time.time() - t0, 2)
    return result

def main() -> int:
    ap = argparse.ArgumentParser(description="VLM describe via Ollama")
    ap.add_argument("--crop", default="")
    ap.add_argument("--image", default="")
    ap.add_argument("--box", default="")
    ap.add_argument("--class", dest="cls", default="")
    ap.add_argument("--phrase", default="")
    ap.add_argument("--identity", default="")
    ap.add_argument("--identity-json", default="")
    ap.add_argument("--hints", default="")
    ap.add_argument("--max-side", type=int, default=768)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    crop_path = args.crop
    if not crop_path and args.image and args.box:
        try:
            from PIL import Image, ImageOps
            box = [float(v) for v in str(args.box).replace(";", ",").split(",")]
            img = ImageOps.exif_transpose(Image.open(args.image)).convert("RGB")
            x, y, w, h = box
            pad = 0.08
            x0 = max(0, int(x - w * pad)); y0 = max(0, int(y - h * pad))
            x1 = min(img.width, int(x + w * (1 + pad)))
            y1 = min(img.height, int(y + h * (1 + pad)))
            tmp = (Path(args.out).parent / "_vlm_tmp.jpg" if args.out
                   else ROOT / "outputs" / "_vlm_tmp.jpg")
            tmp.parent.mkdir(parents=True, exist_ok=True)
            img.crop((x0, y0, x1, y1)).save(tmp)
            crop_path = str(tmp)
        except Exception as exc:
            print(json.dumps({"ok": False, "errors": {"crop": str(exc)}}))
            return 1
    if not crop_path:
        print(json.dumps({"ok": False,
                          "errors": {"args": "need --crop or --image+--box"}}))
        return 1
    ident = args.identity
    if not ident and args.identity_json:
        try:
            d = json.loads(Path(args.identity_json).read_text(encoding="utf-8"))
            ident = d.get("top_label") or d.get("identity") or ""
        except Exception:
            pass
    hints: list = []
    if args.hints:
        try:
            h = json.loads(args.hints)
            if isinstance(h, list):
                hints = [x for x in h
                         if isinstance(x, dict) and x.get("label")]
        except Exception:
            pass
    res = describe(crop_path, ident, args.cls, args.phrase,
                   args.max_side, args.timeout, hints=hints)
    payload = json.dumps(res, ensure_ascii=False)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(payload, encoding="utf-8")
    print(payload)
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
