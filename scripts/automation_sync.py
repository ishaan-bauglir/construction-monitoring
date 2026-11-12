"""Automated Photo Ingestion: DJI Drone and Google Drive Sync.

Allows projects to automatically pull and ingest site photos from:
1. Connected DJI Drone / microSD card / DCIM mount path
2. DJI Drone Wi-Fi / FTP network server
3. Google Drive folder via Drive API (API Key or OAuth Bearer Token)

Photos are ingested directly into the project's uploads folder,
with EXIF GPS coordinates extracted, captures metadata updated,
and ROI boundaries queued for background precomputation.
"""

from __future__ import annotations

import io
import json
import os
import re
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".dng")


def extract_google_drive_folder_id(val: str) -> str:
    """Extract clean folder ID from a raw ID or Google Drive URL."""
    val = (val or "").strip()
    if not val:
        return ""
    # Matches /folders/<id>
    m = re.search(r"folders/([a-zA-Z0-9_-]+)", val)
    if m:
        return m.group(1)
    # Matches ?id=<id> or &id=<id>
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", val)
    if m:
        return m.group(1)
    # If it's already a clean ID
    if re.fullmatch(r"[a-zA-Z0-9_-]{10,100}", val):
        return val
    return val


def detect_dji_drives() -> List[Dict[str, Any]]:
    """Scan mounted drives/volumes for connected DJI drones or SD cards."""
    found: List[Dict[str, Any]] = []

    candidates: List[Path] = []
    if sys.platform == "win32":
        # Check all possible drive letters on Windows
        for letter in string.ascii_uppercase:
            drive_path = Path(f"{letter}:\\")
            try:
                if drive_path.exists():
                    candidates.append(drive_path)
            except Exception:
                continue
    else:
        # Linux / macOS mount points
        for base in ("/media", "/mnt", "/Volumes"):
            bp = Path(base)
            if bp.is_dir():
                try:
                    candidates.extend([p for p in bp.iterdir() if p.is_dir()])
                except Exception:
                    pass

    dji_subpaths = [
        Path("DCIM") / "100MEDIA",
        Path("DCIM") / "DJI_001",
        Path("DCIM") / "PANORAMA",
        Path("DCIM"),
    ]

    for root_cand in candidates:
        for sub in dji_subpaths:
            target = root_cand / sub
            try:
                if target.is_dir():
                    # Count image files
                    img_files = []
                    for f in target.iterdir():
                        if f.is_file() and f.suffix.lower() in IMG_EXTS:
                            img_files.append(f.name)
                            if len(img_files) >= 500:
                                break
                    if img_files or "dji" in str(target).lower() or sub.name == "100MEDIA":
                        found.append({
                            "path": str(target),
                            "drive": str(root_cand),
                            "folder": str(sub),
                            "image_count": len(img_files),
                            "samples": img_files[:5],
                            "label": f"DJI Drone ({root_cand.drive or root_cand.name} - {len(img_files)} photos found)"
                        })
                        break
            except Exception:
                continue

    return found


def test_dji_connection(config: Dict[str, Any]) -> Dict[str, Any]:
    """Test connection to DJI Drone via local DCIM or Network FTP."""
    mode = config.get("mode", "local_dcim")

    if mode == "local_dcim":
        path_str = (config.get("path") or "").strip()
        if not path_str:
            # Try auto-detecting
            detected = detect_dji_drives()
            if detected:
                best = detected[0]
                return {
                    "ok": True,
                    "mode": "local_dcim",
                    "path": best["path"],
                    "detected_automatically": True,
                    "image_count": best["image_count"],
                    "samples": best["samples"],
                    "message": f"Successfully auto-detected DJI storage at {best['path']} ({best['image_count']} photos found)",
                }
            return {
                "ok": False,
                "mode": "local_dcim",
                "error": "No DCIM folder path provided, and no connected DJI drone or SD card was detected. Please plug in the drone or SD card, or enter the folder path manually.",
            }

        p = Path(path_str)
        if not p.exists():
            return {
                "ok": False,
                "mode": "local_dcim",
                "error": f"Path '{path_str}' does not exist. Check that the DJI drone or SD card is inserted and mounted.",
            }
        if not p.is_dir():
            return {
                "ok": False,
                "mode": "local_dcim",
                "error": f"Path '{path_str}' is not a directory.",
            }

        try:
            files = [f.name for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMG_EXTS]
            return {
                "ok": True,
                "mode": "local_dcim",
                "path": str(p),
                "image_count": len(files),
                "samples": files[:5],
                "message": f"Connected to DJI DCIM folder ({len(files)} photos available)",
            }
        except Exception as exc:
            return {
                "ok": False,
                "mode": "local_dcim",
                "error": f"Failed reading path: {exc}",
            }

    elif mode == "network_ftp":
        import ftplib

        host = (config.get("host") or "").strip()
        port = int(config.get("port") or 21)
        user = (config.get("username") or "anonymous").strip()
        pwd = config.get("password") or ""
        remote_path = (config.get("remote_path") or "/DCIM/100MEDIA").strip()

        if not host:
            return {"ok": False, "mode": "network_ftp", "error": "DJI Drone IP address is required."}

        try:
            ftp = ftplib.FTP()
            ftp.connect(host, port, timeout=6)
            ftp.login(user, pwd)
            try:
                ftp.cwd(remote_path)
            except Exception:
                pass
            lines = []
            ftp.retrlines("NLST", lines.append)
            ftp.quit()

            img_files = [name for name in lines if Path(name).suffix.lower() in IMG_EXTS]
            return {
                "ok": True,
                "mode": "network_ftp",
                "host": host,
                "port": port,
                "image_count": len(img_files),
                "samples": img_files[:5],
                "message": f"Connected to DJI Drone FTP at {host}:{port} ({len(img_files)} photos found)",
            }
        except Exception as exc:
            return {
                "ok": False,
                "mode": "network_ftp",
                "error": f"Failed connecting to DJI Drone FTP at {host}:{port}: {exc}",
            }

    return {"ok": False, "error": f"Unknown DJI connection mode: {mode}"}


def test_google_drive_connection(config: Dict[str, Any]) -> Dict[str, Any]:
    """Test Google Drive folder connection using API key or OAuth Bearer token."""
    raw_folder = (config.get("folder_id") or config.get("folder_url") or "").strip()
    folder_id = extract_google_drive_folder_id(raw_folder)
    auth_key = (config.get("api_key") or config.get("auth_key") or config.get("token") or "").strip()

    if not folder_id:
        return {
            "ok": False,
            "error": "Google Drive Folder ID or Share Link is required.",
        }

    # Prepare Google Drive API v3 request
    query = f"'{folder_id}' in parents and trashed = false"
    params = {
        "q": query,
        "fields": "files(id, name, mimeType, size, modifiedTime)",
        "pageSize": "50",
    }
    if auth_key and not auth_key.startswith("ya29."):
        # Standard Google Cloud API Key
        params["key"] = auth_key

    url = "https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url)

    if auth_key and auth_key.startswith("ya29."):
        # OAuth 2.0 Bearer Token
        req.add_header("Authorization", f"Bearer {auth_key}")
    elif auth_key and len(auth_key) > 50 and not auth_key.startswith("AIza"):
        # Generic Bearer token
        req.add_header("Authorization", f"Bearer {auth_key}")

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            files = data.get("files", [])
            img_files = [
                f for f in files
                if f.get("mimeType", "").startswith("image/")
                or Path(f.get("name", "")).suffix.lower() in IMG_EXTS
            ]
            return {
                "ok": True,
                "folder_id": folder_id,
                "total_files": len(files),
                "image_count": len(img_files),
                "samples": [f.get("name") for f in img_files[:5]],
                "message": f"Successfully connected to Google Drive folder! Found {len(img_files)} photo(s).",
            }
    except urllib.error.HTTPError as exc:
        err_msg = ""
        try:
            err_json = json.loads(exc.read().decode("utf-8"))
            err_msg = err_json.get("error", {}).get("message", "")
        except Exception:
            err_msg = str(exc)

        if exc.code == 404:
            return {
                "ok": False,
                "folder_id": folder_id,
                "error": f"Google Drive folder '{folder_id}' not found. Verify the folder link and ensure it is shared properly.",
            }
        elif exc.code in (401, 403):
            return {
                "ok": False,
                "folder_id": folder_id,
                "error": f"Authentication failed ({exc.code}): {err_msg or 'Invalid API key or insufficient folder access permissions.'}",
            }
        return {
            "ok": False,
            "folder_id": folder_id,
            "error": f"Google Drive API error ({exc.code}): {err_msg}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "folder_id": folder_id,
            "error": f"Connection error: {exc}",
        }


def fetch_photos_from_source(automation_cfg: Dict[str, Any], existing_names: Set[str], max_fetch: int = 50) -> List[Dict[str, Any]]:
    """Fetch binary photos from configured automation source."""
    source = automation_cfg.get("source", "dji_drone")
    results: List[Dict[str, Any]] = []

    if source == "dji_drone":
        dji_cfg = automation_cfg.get("dji_drone", {})
        mode = dji_cfg.get("mode", "local_dcim")

        if mode == "local_dcim":
            path_str = (dji_cfg.get("path") or "").strip()
            if not path_str:
                detected = detect_dji_drives()
                if detected:
                    path_str = detected[0]["path"]
            if not path_str:
                return []
            src_dir = Path(path_str)
            if not src_dir.is_dir():
                return []

            try:
                for entry in sorted(src_dir.iterdir(), key=lambda p: p.stat().st_mtime):
                    if entry.is_file() and entry.suffix.lower() in IMG_EXTS:
                        # Check if stem or name already imported
                        if entry.name in existing_names or entry.stem in existing_names:
                            continue
                        try:
                            data = entry.read_bytes()
                            results.append({
                                "name": entry.name,
                                "bytes": data,
                                "source": "dji_local",
                            })
                            if len(results) >= max_fetch:
                                break
                        except Exception:
                            continue
            except Exception:
                pass

        elif mode == "network_ftp":
            import ftplib

            host = (dji_cfg.get("host") or "").strip()
            port = int(dji_cfg.get("port") or 21)
            user = (dji_cfg.get("username") or "anonymous").strip()
            pwd = dji_cfg.get("password") or ""
            remote_path = (dji_cfg.get("remote_path") or "/DCIM/100MEDIA").strip()

            if not host:
                return []

            try:
                ftp = ftplib.FTP()
                ftp.connect(host, port, timeout=10)
                ftp.login(user, pwd)
                try:
                    ftp.cwd(remote_path)
                except Exception:
                    pass
                nlst = []
                ftp.retrlines("NLST", nlst.append)
                for fname in nlst:
                    ext = Path(fname).suffix.lower()
                    if ext in IMG_EXTS:
                        stem = Path(fname).stem
                        if fname in existing_names or stem in existing_names:
                            continue
                        buf = io.BytesIO()
                        ftp.retrbinary(f"RETR {fname}", buf.write)
                        results.append({
                            "name": fname,
                            "bytes": buf.getvalue(),
                            "source": "dji_ftp",
                        })
                        if len(results) >= max_fetch:
                            break
                ftp.quit()
            except Exception:
                pass

    elif source == "google_drive":
        gdrive_cfg = automation_cfg.get("google_drive", {})
        folder_id = extract_google_drive_folder_id(gdrive_cfg.get("folder_id") or gdrive_cfg.get("folder_url") or "")
        auth_key = (gdrive_cfg.get("api_key") or gdrive_cfg.get("auth_key") or "").strip()

        if not folder_id:
            return []

        query = f"'{folder_id}' in parents and trashed = false"
        params = {
            "q": query,
            "fields": "files(id, name, mimeType, size, modifiedTime)",
            "pageSize": "100",
        }
        if auth_key and not auth_key.startswith("ya29."):
            params["key"] = auth_key

        url = "https://www.googleapis.com/drive/v3/files?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url)
        if auth_key and auth_key.startswith("ya29."):
            req.add_header("Authorization", f"Bearer {auth_key}")

        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                files = data.get("files", [])
                for f in files:
                    fname = f.get("name") or "photo.jpg"
                    fid = f.get("id")
                    ext = Path(fname).suffix.lower()
                    mime = f.get("mimeType", "")
                    if ext not in IMG_EXTS and not mime.startswith("image/"):
                        continue
                    if fname in existing_names or Path(fname).stem in existing_names:
                        continue

                    # Download file media
                    dl_params = {"alt": "media"}
                    if auth_key and not auth_key.startswith("ya29."):
                        dl_params["key"] = auth_key
                    dl_url = f"https://www.googleapis.com/drive/v3/files/{fid}?" + urllib.parse.urlencode(dl_params)
                    dl_req = urllib.request.Request(dl_url)
                    if auth_key and auth_key.startswith("ya29."):
                        dl_req.add_header("Authorization", f"Bearer {auth_key}")

                    with urllib.request.urlopen(dl_req, timeout=30) as dl_resp:
                        raw_bytes = dl_resp.read()
                        results.append({
                            "name": fname,
                            "bytes": raw_bytes,
                            "source": "google_drive",
                        })
                        if len(results) >= max_fetch:
                            break
        except Exception:
            pass

    return results


def ingest_photos_into_project(project_id: str, photos: List[Dict[str, Any]], log_fn=None) -> Dict[str, Any]:
    """Ingest downloaded photos into the project directory, extracting EXIF and updating captures."""
    if not photos:
        return {"ok": True, "added_count": 0, "added_stems": []}

    import projects_store as PS

    p_dir = PS.project_dir(project_id)
    uploads_dir = p_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    captures_file = p_dir / "captures.json"
    captures_meta = PS.load_json(captures_file, {})

    added_stems = []

    for photo in photos:
        raw_name = photo.get("name") or "capture.jpg"
        raw_bytes = photo.get("bytes") or b""
        if not raw_bytes or len(raw_bytes) < 32:
            continue

        orig_ext = Path(raw_name).suffix.lower() or ".jpg"
        if orig_ext not in IMG_EXTS:
            orig_ext = ".jpg"

        base_stem = Path(raw_name).stem[:80] or "capture"
        base_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", base_stem)

        cand, k = base_stem, 1
        while (uploads_dir / f"{cand}{orig_ext}").exists():
            k += 1
            cand = f"{base_stem}-{k}"
        final_stem = cand
        target_path = uploads_dir / f"{final_stem}{orig_ext}"

        # Write image bytes
        target_path.write_bytes(raw_bytes)

        # Extract EXIF metadata
        img_meta = {"has_exif": False, "format": orig_ext.lstrip(".").upper()}
        gps = None
        date_taken = ""
        try:
            import geo_clustering as GC
            img_meta = GC.extract_full_image_metadata(raw_bytes)
            gps = img_meta.get("gps")
            raw_dt = img_meta.get("date_taken")
            if raw_dt and isinstance(raw_dt, str):
                m_exif = re.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})(?:[T\s](\d{2}):(\d{2}):(\d{2}))?", raw_dt.strip())
                if m_exif:
                    y, mo, d, h, mi, s = m_exif.groups()
                    if 1990 <= int(y) <= 2100:
                        date_taken = f"{y}-{mo}-{d}"
                        if h and mi and s:
                            img_meta["datetime_taken"] = f"{y}-{mo}-{d}T{h}:{mi}:{s}"
        except Exception as exc:
            if log_fn:
                log_fn(f"[automation] EXIF extraction skipped for {final_stem}: {exc}")

        if not date_taken:
            date_taken = datetime.now().strftime("%Y-%m-%d")

        label = final_stem.replace("_", " ").title()

        entry = captures_meta.get(final_stem) or {}
        entry["date"] = date_taken
        entry["label"] = label
        entry["zone"] = entry.get("zone", "")
        entry["storey"] = entry.get("storey", "")
        entry["gps"] = gps
        entry["metadata"] = img_meta
        if img_meta.get("datetime_taken"):
            entry["datetime_taken"] = img_meta["datetime_taken"]
        entry["auto_imported"] = True
        entry["auto_source"] = photo.get("source", "automation")

        captures_meta[final_stem] = entry
        added_stems.append(final_stem)

        if log_fn:
            log_fn(f"[automation] Ingested {final_stem}{orig_ext} ({round(len(raw_bytes)/1024, 1)} KB)")

    if added_stems:
        PS.save_json(captures_file, captures_meta)
        PS.save_json(PS.PROJECTS_DIR / "index.json", PS._refresh_index())

    return {
        "ok": True,
        "added_count": len(added_stems),
        "added_stems": added_stems,
    }


def sync_project_automation(project_id: str, log_fn=None) -> Dict[str, Any]:
    """Execute automated sync for a given project. Returns summary report."""
    import projects_store as PS

    try:
        p_dir = PS.project_dir(project_id)
    except ValueError:
        return {"ok": False, "error": f"Invalid project id {project_id}"}

    p_file = p_dir / "project.json"
    if not p_file.is_file():
        return {"ok": False, "error": f"Project file not found for {project_id}"}

    meta = PS.load_json(p_file, {})
    auto_cfg = meta.get("automation") or {}

    if not auto_cfg.get("enabled"):
        return {"ok": False, "error": f"Automation is disabled for project '{project_id}'"}

    # Get set of existing filenames/stems in project uploads
    uploads_dir = p_dir / "uploads"
    existing_stems = set()
    if uploads_dir.is_dir():
        for p in uploads_dir.iterdir():
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                existing_stems.add(p.name)
                existing_stems.add(p.stem)

    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Fetch new photos
    photos = fetch_photos_from_source(auto_cfg, existing_names=existing_stems, max_fetch=50)

    if not photos:
        auto_cfg["last_sync"] = now_iso
        auto_cfg["last_status"] = f"Checked at {now_iso[-8:]} — No new photos"
        meta["automation"] = auto_cfg
        PS.save_json(p_file, meta)
        return {
            "ok": True,
            "project_id": project_id,
            "added_count": 0,
            "status": "up-to-date",
            "message": "No new photos found at source.",
            "last_sync": now_iso,
        }

    # Ingest new photos
    report = ingest_photos_into_project(project_id, photos, log_fn=log_fn)
    added_count = report.get("added_count", 0)

    total_synced = int(auto_cfg.get("synced_count") or 0) + added_count
    auto_cfg["last_sync"] = now_iso
    auto_cfg["synced_count"] = total_synced
    auto_cfg["last_status"] = f"Synced {added_count} new photo(s) at {now_iso[-8:]}"
    meta["automation"] = auto_cfg
    PS.save_json(p_file, meta)

    return {
        "ok": True,
        "project_id": project_id,
        "added_count": added_count,
        "added_stems": report.get("added_stems", []),
        "total_synced": total_synced,
        "status": "synced",
        "message": f"Successfully pulled and ingested {added_count} new photo(s)!",
        "last_sync": now_iso,
        "auto_analyze": bool(auto_cfg.get("auto_analyze")),
    }
