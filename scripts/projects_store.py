"""Multi-project store: every capture, output and analysis lives in its own project.

Layout (per project):
  projects/<slug>/project.json      name, created, description
  projects/<slug>/captures.json     per-image metadata (date, label, zone, storey)
  projects/<slug>/plan.json         optional expected totals
  projects/<slug>/uploads/          the dropped site photos
  projects/<slug>/outputs/          *_instances.json + pngs + masks
  projects/<slug>/data.json         dashboard payload (built by progress_counts)
  projects/<slug>/progress_counts.csv
  projects/index.json               home-page list

stdlib only. Dates are the UI's ordering key (Krug: the user should never
have to think about order), so an empty date falls back to file mtime and
still sorts sensibly.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECTS_DIR = ROOT / "projects"
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def slugify(name: str) -> str:
    """Filesystem-safe project id from a human name (keeps URLs readable)."""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:48] or "project"


def unique_slug(name: str) -> str:
    base = slugify(name)
    if not (PROJECTS_DIR / base).exists():
        return base
    for i in range(2, 1000):
        cand = f"{base}-{i}"
        if not (PROJECTS_DIR / cand).exists():
            return cand
    return f"{base}-{int(time.time())}"


def project_dir(pid: str) -> Path:
    """Guard against traversal - only ids that are plain slugs are allowed."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", str(pid)):
        raise ValueError("bad project id")
    return PROJECTS_DIR / pid


def create_project(name: str, description: str = "", site_type: str = "building", geo_clustering: dict = None,
                   stages: list = None, macro_milestones: list = None, taxonomy: list = None, stages_input: list = None,
                   automation: dict = None) -> dict:
    pid = unique_slug(name)
    d = project_dir(pid)
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    (d / "outputs").mkdir(parents=True, exist_ok=True)
    
    import site_profiles as SP
    if stages_input and isinstance(stages_input, list) and len(stages_input) > 0:
        autofill = SP.build_config_from_user_stages(stages_input, site_name=name)
        if site_type:
            autofill["site_type"] = site_type
    else:
        autofill = SP.autofill_config(site_type)

    if geo_clustering and isinstance(geo_clustering, dict):
        autofill["geo_clustering"].update(geo_clustering)
    if stages and isinstance(stages, list):
        autofill["stages"] = stages
    if macro_milestones and isinstance(macro_milestones, list):
        autofill["macro_milestones"] = macro_milestones
    if taxonomy and isinstance(taxonomy, list):
        autofill["taxonomy"] = taxonomy

    meta = {
        "id": pid,
        "name": str(name).strip() or "Untitled project",
        "description": description,
        "site_type": autofill["site_type"],
        "site_type_name": autofill.get("site_type_name") or autofill["site_type"].title(),
        "tracking_mode": autofill.get("tracking_mode", "stage" if autofill["site_type"] != "building" else "floor"),
        "geo_clustering": autofill["geo_clustering"],
        "taxonomy": autofill.get("taxonomy", []),
        "stages": autofill.get("stages", []),
        "macro_milestones": autofill.get("macro_milestones", []),
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "engine": {"mode": "thorough"},
        "automation": automation if isinstance(automation, dict) else {"enabled": False},
    }
    save_json(d / "project.json", meta)
    save_json(d / "captures.json", {})
    save_json(d / "plan.json", {})
    save_json(PROJECTS_DIR / "index.json", _refresh_index())
    return meta

def update_project(pid: str, name: str = None, description: str = None, site_type: str = None, geo_clustering: dict = None,
                   stages: list = None, macro_milestones: list = None, taxonomy: list = None, stages_input: list = None,
                   automation: dict = None) -> dict | None:
    try:
        d = project_dir(pid)
    except ValueError:
        return None
    p_file = d / "project.json"
    if not p_file.is_file():
        return None
    meta = load_json(p_file, {})
    if name is not None:
        meta["name"] = str(name).strip() or meta.get("name", "Untitled project")
    if description is not None:
        meta["description"] = str(description).strip()
    
    import site_profiles as SP
    if stages_input and isinstance(stages_input, list) and len(stages_input) > 0:
        custom_cfg = SP.build_config_from_user_stages(stages_input, site_name=meta.get("name", "Custom Site"))
        meta["stages"] = custom_cfg["stages"]
        meta["macro_milestones"] = custom_cfg["macro_milestones"]
        meta["taxonomy"] = custom_cfg["taxonomy"]
        meta["tracking_mode"] = "stage"
        if site_type:
            meta["site_type"] = site_type
    elif site_type:
        autofill = SP.autofill_config(site_type)
        meta["site_type"] = autofill["site_type"]
        meta["site_type_name"] = autofill["site_type_name"]
        meta["tracking_mode"] = autofill.get("tracking_mode", "stage")
        if geo_clustering and isinstance(geo_clustering, dict):
            autofill["geo_clustering"].update(geo_clustering)
        meta["geo_clustering"] = autofill["geo_clustering"]
        meta["taxonomy"] = autofill["taxonomy"]
        meta["stages"] = autofill.get("stages", [])
        meta["macro_milestones"] = autofill.get("macro_milestones", [])
    
    if geo_clustering and isinstance(geo_clustering, dict):
        gc = meta.get("geo_clustering", {})
        gc.update(geo_clustering)
        meta["geo_clustering"] = gc

    if stages and isinstance(stages, list):
        meta["stages"] = stages
    if macro_milestones and isinstance(macro_milestones, list):
        meta["macro_milestones"] = macro_milestones
    if taxonomy and isinstance(taxonomy, list):
        meta["taxonomy"] = taxonomy

    if automation is not None and isinstance(automation, dict):
        cur_auto = meta.get("automation") or {}
        cur_auto.update(automation)
        meta["automation"] = cur_auto

    save_json(p_file, meta)
    save_json(PROJECTS_DIR / "index.json", _refresh_index())
    return meta


def touch_project(pid: str) -> dict | None:
    """Record that the user opened this project (drives MRU ordering)."""
    try:
        d = project_dir(pid)
    except ValueError:
        return None
    if not d.is_dir():
        return None
    p_file = d / "project.json"
    meta = load_json(p_file, {})
    meta["opened"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_json(p_file, meta)
    save_json(PROJECTS_DIR / "index.json", _refresh_index())
    return meta


def delete_project(pid: str) -> bool:
    d = project_dir(pid)
    if not d.is_dir():
        return False
    import shutil

    shutil.rmtree(d, ignore_errors=True)
    save_json(PROJECTS_DIR / "index.json", _refresh_index())
    return True






def _refresh_index() -> list:
    """Home-page list: name, created, image count, last activity, thumbnail."""
    out = []
    if not PROJECTS_DIR.is_dir():
        return out
    for d in sorted(PROJECTS_DIR.iterdir()):
        if not (d / "project.json").is_file():
            continue
        meta = load_json(d / "project.json", {})
        n_images = sum(1 for p in (d / "uploads").glob("*") if p.suffix.lower() in IMG_EXTS)
        n_analyzed = sum(1 for p in (d / "outputs").glob("*_instances.json"))
        last = 0.0
        for sub in ("outputs", "uploads"):
            for p in (d / sub).glob("*"):
                if p.is_file():
                    last = max(last, p.stat().st_mtime)
        thumb = ""
        newest = ""
        if n_analyzed:
            cand = sorted((d / "outputs").glob("*_annotated.png"),
                          key=lambda p: p.stat().st_mtime)
            if cand:
                thumb = f"/projects/{d.name}/outputs/{cand[-1].name}"
                newest = cand[-1].name.replace("_annotated.png", "")
        out.append({
            "id": d.name,
            "name": meta.get("name") or d.name,
            "created": meta.get("created") or "",
            "opened": meta.get("opened") or "",
            "images": n_images,
            "analyzed": n_analyzed,
            "last_modified": datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M") if last else "",
            "thumb": thumb,
            "automation": meta.get("automation") or {"enabled": False},
        })
    return out


def list_projects() -> list:
    lst = load_json(PROJECTS_DIR / "index.json", []) or _refresh_index()
    # Most recently opened first; never-opened fall back to creation recency.
    return sorted(
        lst,
        key=lambda p: (p.get("opened") or "", p.get("created") or ""),
        reverse=True,
    )
