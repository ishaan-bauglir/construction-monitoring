"""Client-Side 3D BIM Digital Twin Sync & Self-Hosted Vector GIS Cache (0% GPU)."""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

# Standard color scheme for 3D BIM WebGL rendering on the client laptop
BIM_STATUS_COLORS = {
    "COMPLETED": "#15803D",    # Green
    "IN_PROGRESS": "#EAB308",  # Amber/Yellow
    "NOT_STARTED": "#64748B",  # Neutral Slate
}


class GISVectorCacheService:
    """In-memory LRU cache modeling Nginx/Martin vector tile RAM caching (+0.29ms/user)."""

    def __init__(self, max_entries: int = 256, ttl_s: float = 300.0):
        self.max_entries = max(8, int(max_entries))
        self.ttl_s = float(ttl_s)
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get_corridor_geojson(
        self,
        project_id: str,
        project_dir: Path,
        chainage_state: dict,
        zoom: int = 15,
    ) -> dict:
        """Return cached GeoJSON corridor stations & capture nodes for WebGL map rendering."""
        cache_key = f"{project_id}:z{zoom}"
        now = time.time()
        with self._lock:
            entry = self._cache.get(cache_key)
            if entry is not None:
                ts, payload = entry
                if now - ts <= self.ttl_s:
                    self._cache.move_to_end(cache_key)
                    self.hits += 1
                    return {**payload, "cache": "HIT", "cache_hits": self.hits}
                del self._cache[cache_key]
            self.misses += 1

        # Build GeoJSON FeatureCollection on cache miss (simulating PostGIS -> Martin .mvt build)
        features = []
        line_coords = []
        for st in (chainage_state.get("stations") or []):
            gps = st.get("gps")
            if isinstance(gps, (list, tuple)) and len(gps) >= 2:
                lat, lon = float(gps[0]), float(gps[1])
                line_coords.append([lon, lat])
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {
                        "chainage": st.get("chainage"),
                        "n_captures": len(st.get("captures") or []),
                        "unique_counts": st.get("unique_counts") or {},
                    },
                })
        if len(line_coords) >= 2:
            features.insert(0, {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": line_coords},
                "properties": {"layer": "corridor_alignment", "project_id": project_id},
            })

        doc = {
            "type": "FeatureCollection",
            "project_id": project_id,
            "zoom": zoom,
            "features": features,
            "generated_at": now,
        }
        with self._lock:
            self._cache[cache_key] = (now, doc)
            while len(self._cache) > self.max_entries:
                self._cache.popitem(last=False)
        return {**doc, "cache": "MISS", "cache_hits": self.hits}

    def invalidate(self, project_id: str) -> None:
        prefix = f"{project_id}:"
        with self._lock:
            for k in [k for k in self._cache.keys() if k.startswith(prefix)]:
                del self._cache[k]

    def stats(self) -> dict:
        with self._lock:
            return {
                "entries": len(self._cache),
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(self.hits / max(1, self.hits + self.misses), 4),
            }


class BIMStateService:
    """Computes lightweight JSON BIM Digital Twin states for client-side WebGL rendering."""

    def get_bim_sync_state(
        self,
        project_id: str,
        project_dir: Path,
        chainage_state: dict,
    ) -> dict:
        """Map detected AI assets onto IFC elements and return Three.js/glTF color states."""
        bim_dir = project_dir / "bim"
        elements_file = bim_dir / "elements.json"
        project_meta = {}
        p_file = project_dir / "project.json"
        if p_file.is_file():
            try:
                project_meta = json.loads(p_file.read_text(encoding="utf-8"))
            except Exception:
                pass

        # Map taxonomy class -> IFC class
        class_to_ifc = {
            str(t.get("name")): str(t.get("ifc") or "IfcBuildingElementProxy")
            for t in (project_meta.get("taxonomy") or [])
            if isinstance(t, dict) and t.get("name")
        }

        if elements_file.is_file():
            try:
                raw_elements = json.loads(elements_file.read_text(encoding="utf-8"))
            except Exception:
                raw_elements = []
        else:
            raw_elements = []

        unique_totals = chainage_state.get("unique_totals") or {}
        element_states: dict[str, dict[str, Any]] = {}

        if raw_elements:
            # Allocate verified AI detection counts across parsed IFC elements by class/group
            remaining_by_cls = {k.lower(): int(v) for k, v in unique_totals.items()}
            for el in raw_elements:
                guid = str(el.get("guid") or el.get("id") or "")
                ifc_type = str(el.get("ifc_type") or el.get("type") or "")
                matched = False
                for cls_name, rem in list(remaining_by_cls.items()):
                    if rem > 0 and class_to_ifc.get(cls_name, "").lower() == ifc_type.lower():
                        remaining_by_cls[cls_name] -= 1
                        matched = True
                        break
                status = "COMPLETED" if matched else "NOT_STARTED"
                element_states[guid] = {
                    "guid": guid,
                    "ifc_type": ifc_type,
                    "status": status,
                    "color": BIM_STATUS_COLORS[status],
                }
        else:
            # Synthesize lightweight digital twin element nodes from Chainage Stations & IFC map
            for st in (chainage_state.get("stations") or []):
                ch = str(st.get("chainage") or "CH00")
                for cls_name, cnt in (st.get("unique_counts") or {}).items():
                    ifc_type = class_to_ifc.get(cls_name, "IfcBuildingElementProxy")
                    for idx in range(1, int(cnt) + 1):
                        guid = f"{ifc_type}_{ch.replace(' ', '_').replace('+', '_')}_{cls_name}_{idx}"
                        element_states[guid] = {
                            "guid": guid,
                            "ifc_type": ifc_type,
                            "class": cls_name,
                            "chainage": ch,
                            "status": "COMPLETED",
                            "color": BIM_STATUS_COLORS["COMPLETED"],
                        }

        has_gltf = (bim_dir / "model.glb").is_file() or (bim_dir / "model.gltf").is_file()
        return {
            "project_id": project_id,
            "render_mode": "client_webgl_threejs",
            "gpu_compute_used_pct": 0.0,
            "lod_stream_available": has_gltf,
            "lod_url": f"/projects/{project_id}/bim/model.glb" if has_gltf else None,
            "total_synced_elements": len(element_states),
            "element_states": element_states,
            "status_palette": BIM_STATUS_COLORS,
        }
