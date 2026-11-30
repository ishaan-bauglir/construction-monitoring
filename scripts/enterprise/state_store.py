"""ACID Concurrent Project State Store, Cross-Image Deduplication & Live Event Bus."""

from __future__ import annotations

import json
import math
import os
import queue
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON atomically using temp file + os.replace to prevent partial/corrupted writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters between two WGS84 coordinates."""
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


class ProjectEventBus:
    """Thread-safe room-scoped pub/sub event bus for live SSE / WebSocket updates."""

    def __init__(self, max_queue_per_client: int = 128):
        self._lock = threading.Lock()
        self._rooms: dict[str, list[queue.Queue]] = defaultdict(list)
        self._history: dict[str, list[dict]] = defaultdict(list)
        self._max_q = max_queue_per_client

    def subscribe(self, project_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=self._max_q)
        with self._lock:
            self._rooms[project_id].append(q)
        return q

    def unsubscribe(self, project_id: str, q: queue.Queue) -> None:
        with self._lock:
            clients = self._rooms.get(project_id, [])
            if q in clients:
                clients.remove(q)

    def publish(self, project_id: str, event: dict) -> int:
        """Broadcast an event to all subscribers in project:<project_id>; returns delivered count."""
        enriched = {"ts": time.time(), "project_id": project_id, **event}
        delivered = 0
        with self._lock:
            hist = self._history[project_id]
            hist.append(enriched)
            if len(hist) > 100:
                del hist[:-100]
            clients = list(self._rooms.get(project_id, []))
        for q in clients:
            try:
                q.put_nowait(enriched)
                delivered += 1
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(enriched)
                    delivered += 1
                except Exception:
                    pass
        return delivered

    def recent_events(self, project_id: str, limit: int = 20) -> list[dict]:
        with self._lock:
            return list(self._history.get(project_id, [])[-limit:])


class ConcurrentProjectStateStore:
    """Serializes per-project state mutations with ACID atomic writes & spatial dedup.

    Prevents concurrent uploads from User A and User B from overwriting each other's
    captures or corrupting chainage graphs.
    """

    def __init__(self, event_bus: Optional[ProjectEventBus] = None):
        self._registry_lock = threading.Lock()
        self._project_locks: dict[str, threading.RLock] = {}
        self.event_bus = event_bus or ProjectEventBus()

    def _lock_for(self, project_id: str) -> threading.RLock:
        with self._registry_lock:
            lk = self._project_locks.get(project_id)
            if lk is None:
                lk = threading.RLock()
                self._project_locks[project_id] = lk
            return lk

    def commit_capture_result(
        self,
        *,
        project_dir: Path,
        project_id: str,
        tenant_id: str,
        stem: str,
        detections: list[dict],
        gps: Optional[list[float]] = None,
        chainage: Optional[str] = None,
        sector_id: Optional[str] = None,
        date: Optional[str] = None,
        label: Optional[str] = None,
        uploaded_by: Optional[str] = None,
        dedup_radius_m: float = 30.0,
    ) -> dict:
        """Atomically record one analyzed capture and rebuild the project's Chainage Graph."""
        lk = self._lock_for(project_id)
        with lk:
            captures_path = project_dir / "captures.json"
            outputs_dir = project_dir / "outputs"
            outputs_dir.mkdir(parents=True, exist_ok=True)

            # 1. Read latest captures ledger inside per-project transaction lock
            meta = _read_json(captures_path, {})
            if not isinstance(meta, dict):
                meta = {}

            resolved_chainage = chainage or (meta.get(stem, {}) if isinstance(meta.get(stem), dict) else {}).get("chainage") or "CH 00+000"
            resolved_sector = sector_id or resolved_chainage

            meta[stem] = {
                "gps": [float(gps[0]), float(gps[1])] if gps and len(gps) >= 2 else None,
                "chainage": resolved_chainage,
                "sector_id": resolved_sector,
                "date": date or time.strftime("%Y-%m-%d"),
                "label": label or stem,
                "tenant_id": tenant_id,
                "uploaded_by": uploaded_by or "unknown",
                "updated_at": time.time(),
            }
            _atomic_write_json(captures_path, meta)

            # 2. Write capture instances & summary atomically
            confirmed_counts: dict[str, int] = {}
            unconfirmed_counts: dict[str, int] = {}
            for d in detections:
                cls_name = str(d.get("class") or "element")
                if d.get("tier", "confirmed") == "confirmed":
                    confirmed_counts[cls_name] = confirmed_counts.get(cls_name, 0) + 1
                else:
                    unconfirmed_counts[cls_name] = unconfirmed_counts.get(cls_name, 0) + 1

            summary_payload = {
                "stem": stem,
                "project_id": project_id,
                "tenant_id": tenant_id,
                "gps": meta[stem]["gps"],
                "chainage": resolved_chainage,
                "sector_id": resolved_sector,
                "n_detections": len(detections),
                "n_confirmed": sum(confirmed_counts.values()),
                "n_unconfirmed": sum(unconfirmed_counts.values()),
                "counts_confirmed": confirmed_counts,
                "counts_unconfirmed": unconfirmed_counts,
                "updated_at": time.time(),
            }
            _atomic_write_json(outputs_dir / f"{stem}.summary.json", summary_payload)

            inst_path = outputs_dir / f"{stem}_instances.json"
            existing_inst = _read_json(inst_path, {})
            existing_inst.update({
                "stem": stem,
                "detections": detections,
                "counts_confirmed": confirmed_counts,
                "counts_unconfirmed": unconfirmed_counts,
            })
            _atomic_write_json(inst_path, existing_inst)

            # 3. Recompute Chainage Graph with spatial deduplication across all captures
            chainage_state = self._rebuild_chainage_unlocked(
                project_dir=project_dir,
                project_id=project_id,
                tenant_id=tenant_id,
                meta=meta,
                dedup_radius_m=dedup_radius_m,
            )

        # 4. Broadcast live update outside the lock
        self.event_bus.publish(
            project_id,
            {
                "type": "chainage_updated",
                "stem": stem,
                "chainage": resolved_chainage,
                "n_captures": chainage_state["n_captures"],
                "unique_totals": chainage_state["unique_totals"],
                "duplicates_prevented": chainage_state["duplicates_prevented"],
            },
        )
        return chainage_state

    def _rebuild_chainage_unlocked(
        self,
        *,
        project_dir: Path,
        project_id: str,
        tenant_id: str,
        meta: dict,
        dedup_radius_m: float,
    ) -> dict:
        outputs_dir = project_dir / "outputs"
        stations: dict[str, dict[str, Any]] = {}
        raw_totals: dict[str, int] = {}
        unique_totals: dict[str, int] = {}
        duplicates_prevented = 0

        # Track seen physical element anchors: list of (lat, lon, class_name, qcx, qcy)
        seen_anchors: list[tuple[Optional[float], Optional[float], str, int, int]] = []

        for stem in sorted(k for k in meta.keys() if not str(k).startswith("_")):
            cap_info = meta[stem]
            if not isinstance(cap_info, dict):
                continue
            ch = str(cap_info.get("chainage") or cap_info.get("sector_id") or "CH 00+000")
            gps = cap_info.get("gps")
            lat = float(gps[0]) if isinstance(gps, (list, tuple)) and len(gps) >= 2 else None
            lon = float(gps[1]) if isinstance(gps, (list, tuple)) and len(gps) >= 2 else None

            inst = _read_json(outputs_dir / f"{stem}_instances.json", {})
            dets = [d for d in (inst.get("detections") or []) if d.get("tier", "confirmed") == "confirmed"]

            st = stations.setdefault(
                ch,
                {
                    "chainage": ch,
                    "captures": [],
                    "raw_counts": {},
                    "unique_counts": {},
                    "gps": [lat, lon] if lat is not None and lon is not None else None,
                },
            )
            st["captures"].append(stem)

            for d in dets:
                cls_name = str(d.get("class") or "element")
                raw_totals[cls_name] = raw_totals.get(cls_name, 0) + 1
                st["raw_counts"][cls_name] = st["raw_counts"].get(cls_name, 0) + 1

                centroid = d.get("centroid") or [0.0, 0.0]
                # Quantize centroid into ~80px grid bucket for overlapping camera overlap checks
                qcx = int(float(centroid[0]) // 80)
                qcy = int(float(centroid[1]) // 80)

                is_dup = False
                if lat is not None and lon is not None:
                    for s_lat, s_lon, s_cls, s_qcx, s_qcy in seen_anchors:
                        if s_cls != cls_name or s_lat is None or s_lon is None:
                            continue
                        dist = _haversine_m(lat, lon, s_lat, s_lon)
                        if dist <= dedup_radius_m and abs(qcx - s_qcx) <= 1 and abs(qcy - s_qcy) <= 1:
                            is_dup = True
                            break

                if is_dup:
                    duplicates_prevented += 1
                else:
                    seen_anchors.append((lat, lon, cls_name, qcx, qcy))
                    unique_totals[cls_name] = unique_totals.get(cls_name, 0) + 1
                    st["unique_counts"][cls_name] = st["unique_counts"].get(cls_name, 0) + 1

        chainage_doc = {
            "project_id": project_id,
            "tenant_id": tenant_id,
            "n_captures": sum(len(v["captures"]) for v in stations.values()),
            "stations": [stations[k] for k in sorted(stations.keys())],
            "raw_totals": raw_totals,
            "unique_totals": unique_totals,
            "duplicates_prevented": duplicates_prevented,
            "updated_at": time.time(),
        }
        _atomic_write_json(project_dir / "chainage_state.json", chainage_doc)
        return chainage_doc

    def get_chainage_state(self, project_dir: Path, project_id: str) -> dict:
        with self._lock_for(project_id):
            doc = _read_json(project_dir / "chainage_state.json", None)
            if isinstance(doc, dict):
                return doc
            meta = _read_json(project_dir / "captures.json", {})
            return self._rebuild_chainage_unlocked(
                project_dir=project_dir,
                project_id=project_id,
                tenant_id="default-org",
                meta=meta if isinstance(meta, dict) else {},
                dedup_radius_m=30.0,
            )
