"""Spatial Geo-Clustering & Radius Bucket Manager for Drone Captures.

Uses EXIF metadata (GPS Latitude & Longitude) to automatically cluster drone images
into spatial area buckets based on a configurable distance radius (in meters).
"""

from __future__ import annotations

import json
import math
import re
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any

ROOT = Path(__file__).resolve().parent.parent
GEO_CACHE_FILE = ROOT / "config" / "geo_cache.json"


def resolve_sector_locality(lat: float, lon: float, cache_file: Optional[Path] = None) -> str:
    """Reverse geocode coordinates to a clean human locality (e.g. 'Sholinganallur', 'Perungudi')."""
    if cache_file is None:
        cache_file = GEO_CACHE_FILE

    # Quantize coordinates to ~100m grid for instant caching
    cache_key = f"{round(lat, 3):.3f},{round(lon, 3):.3f}"
    locality_cache_key = f"loc_{cache_key}"

    cache = {}
    if cache_file.is_file():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    if locality_cache_key in cache and cache[locality_cache_key]:
        return str(cache[locality_cache_key])

    # Known landmarks along Chennai OMR corridor (Old Mahabalipuram Road) ordered geographically
    omr_landmarks = [
        ("Perungudi", 12.971, 80.246),
        ("Kandanchavadi", 12.964, 80.247),
        ("Thoraipakkam", 12.949, 80.240),
        ("Mettukuppam", 12.932, 80.233),
        ("Karapakkam", 12.915, 80.229),
        ("Sholinganallur", 12.895, 80.228),
    ]
    if 12.85 <= lat <= 13.05 and 80.20 <= lon <= 80.27:
        best_dist = 999999.0
        best_name = "Perungudi"
        for name, l_lat, l_lon in omr_landmarks:
            dy = (lat - l_lat) * 111320.0
            dx = (lon - l_lon) * (111320.0 * math.cos(math.radians(lat)))
            d = math.hypot(dx, dy)
            if d < best_dist:
                best_dist = d
                best_name = name
        # If very close to an OMR landmark (< 1.8km), use that precise locality
        if best_dist < 1800.0:
            cache[locality_cache_key] = best_name
            try:
                cache_file.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
            return best_name

    if locality_cache_key in cache and cache[locality_cache_key]:
        return str(cache[locality_cache_key])

    # Query OpenStreetMap Nominatim with zoom 16 to get hyper-local suburb/neighbourhood
    url = f"https://nominatim.openstreetmap.org/reverse?lat={lat:.6f}&lon={lon:.6f}&format=json&zoom=16"
    req = urllib.request.Request(url, headers={"User-Agent": "ConstructionMonitoringPlatform/1.0 (Sector Locality Resolution)"})
    try:
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            addr = data.get("address", {})

            # Clean suburb or neighbourhood (strip 'Zone 15', 'Ward 197', etc.)
            suburb = addr.get("suburb") or ""
            cleaned_suburb = re.sub(r"^(?:Zone\s*\d+\s*[-:]?\s*|Ward\s*\d+\s*[-:]?\s*)", "", suburb, flags=re.IGNORECASE).strip()

            candidates = [
                cleaned_suburb,
                addr.get("neighbourhood"),
                addr.get("quarter"),
                addr.get("residential"),
                addr.get("hamlet"),
                addr.get("county"),
                addr.get("city_district"),
                addr.get("municipality"),
                addr.get("town"),
                addr.get("village"),
                addr.get("city"),
            ]

            loc = None
            for c in candidates:
                if c:
                    cleaned = re.sub(r"^(?:Zone\s*\d+\s*[-:]?\s*|Ward\s*\d+\s*[-:]?\s*)", "", str(c), flags=re.IGNORECASE).strip()
                    if cleaned and not cleaned.lower().startswith("ward "):
                        loc = cleaned
                        break

            if not loc:
                loc = "Corridor"

            cache[locality_cache_key] = loc
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
            return loc
    except Exception:
        # Fallback heuristic if offline or network unreachable
        if cache_key in cache and isinstance(cache[cache_key], dict):
            city = cache[cache_key].get("city")
            if city and city != "Regional Metropol":
                return city
        # India OMR fallback heuristics if coordinates match Chennai corridor
        if 12.85 <= lat <= 13.05 and 80.20 <= lon <= 80.27:
            if lat >= 12.96:
                return "Perungudi"
            elif lat <= 12.92:
                return "Sholinganallur"
            else:
                return "Karapakkam"
        return "Corridor"


# Haversine distance formula (in meters) between two GPS points
def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371000.0  # Earth radius in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return R * c


def extract_gps_from_exif(image_path_or_bytes) -> Optional[Tuple[float, float]]:
    """Extract (latitude, longitude) float tuple from image EXIF metadata using Pillow."""
    try:
        from PIL import Image, ExifTags
        if isinstance(image_path_or_bytes, Image.Image):
            img = image_path_or_bytes
        elif isinstance(image_path_or_bytes, (str, Path)):
            img = Image.open(image_path_or_bytes)
        else:
            import io
            img = Image.open(io.BytesIO(image_path_or_bytes))

        gps_info = {}

        # 1. Try modern Pillow IFD GPS retrieval
        try:
            exif_obj = img.getexif()
            if exif_obj:
                # Pillow 10+ uses ExifTags.IFD.GPSInfo, earlier uses 0x8825
                ifd_id = getattr(getattr(ExifTags, "IFD", None), "GPSInfo", 0x8825)
                raw_gps = exif_obj.get_ifd(ifd_id)
                if raw_gps:
                    for k, v in raw_gps.items():
                        name = ExifTags.GPSTAGS.get(k, k)
                        gps_info[name] = v
        except Exception:
            pass

        # 2. Fall back to legacy _getexif()
        if not gps_info and hasattr(img, "_getexif"):
            try:
                exif = img._getexif()
                if exif:
                    for tag, value in exif.items():
                        tag_name = ExifTags.TAGS.get(tag, tag)
                        if tag_name == "GPSInfo" and isinstance(value, dict):
                            for gps_tag, val in value.items():
                                sub_name = ExifTags.GPSTAGS.get(gps_tag, gps_tag)
                                gps_info[sub_name] = val
            except Exception:
                pass

        if not gps_info or "GPSLatitude" not in gps_info or "GPSLongitude" not in gps_info:
            return None

        def _to_float(v):
            if hasattr(v, "numerator") and hasattr(v, "denominator"):
                return float(v.numerator) / float(v.denominator) if v.denominator != 0 else 0.0
            if isinstance(v, (tuple, list)) and len(v) >= 2:
                return float(v[0]) / float(v[1]) if float(v[1]) != 0 else 0.0
            return float(v)

        def _convert_to_degrees(val):
            if isinstance(val, (tuple, list)) and len(val) >= 3:
                d = _to_float(val[0])
                m = _to_float(val[1])
                s = _to_float(val[2])
                return d + (m / 60.0) + (s / 3600.0)
            return _to_float(val)

        lat = _convert_to_degrees(gps_info["GPSLatitude"])
        lat_ref = str(gps_info.get("GPSLatitudeRef") or "N").upper()
        if "S" in lat_ref:
            lat = -abs(lat)

        lon = _convert_to_degrees(gps_info["GPSLongitude"])
        lon_ref = str(gps_info.get("GPSLongitudeRef") or "E").upper()
        if "W" in lon_ref:
            lon = -abs(lon)

        return (round(lat, 7), round(lon, 7))
    except Exception:
        return None


class GeoClusterManager:
    """Manages spatial area buckets for images within a project."""

    def __init__(self, radius_meters: float = 100.0, prefix: str = "Area Sector", enabled: bool = True):
        self.radius_meters = float(radius_meters)
        self.prefix = prefix
        self.enabled = enabled

    def cluster_captures(self, captures_meta: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """Group captures into spatial buckets based on lat/long.

        Returns updated captures_meta (with 'geo_bucket' and 'gps' fields)
        and a list of generated Area Bucket summaries.
        """
        if not self.enabled:
            return captures_meta, []

        buckets: List[Dict[str, Any]] = []  # [{id, label, centroid_lat, centroid_lon, count, stems: []}]
        updated_meta = dict(captures_meta)

        for stem, meta in updated_meta.items():
            if not isinstance(meta, dict):
                continue

            gps = meta.get("gps")
            if not gps or not isinstance(gps, (list, tuple)) or len(gps) < 2:
                # No GPS available for this capture
                continue

            lat, lon = float(gps[0]), float(gps[1])
            assigned_bucket = None

            # Find nearest bucket within radius
            min_dist = float("inf")
            for b in buckets:
                d = haversine_distance_meters(lat, lon, b["centroid_lat"], b["centroid_lon"])
                if d <= self.radius_meters and d < min_dist:
                    min_dist = d
                    assigned_bucket = b

            if assigned_bucket:
                assigned_bucket["stems"].append(stem)
                assigned_bucket["count"] += 1
                n = assigned_bucket["count"]
                assigned_bucket["centroid_lat"] += (lat - assigned_bucket["centroid_lat"]) / n
                assigned_bucket["centroid_lon"] += (lon - assigned_bucket["centroid_lon"]) / n
            else:
                new_bucket = {
                    "centroid_lat": lat,
                    "centroid_lon": lon,
                    "count": 1,
                    "stems": [stem]
                }
                buckets.append(new_bucket)

        # Sort sectors sequentially along linear alignment (North to South descending latitude)
        buckets.sort(key=lambda b: (-b["centroid_lat"], b["centroid_lon"]))

        # First pass: resolve locality for each bucket from lat/long & map data
        locality_counts = {}
        for b in buckets:
            loc = resolve_sector_locality(b["centroid_lat"], b["centroid_lon"])
            b["locality"] = loc
            locality_counts[loc] = locality_counts.get(loc, 0) + 1

        # Second pass: assign locality-based naming and indexing
        locality_seen = {}
        for idx, b in enumerate(buckets, 1):
            loc = b["locality"]
            loc_idx = locality_seen.get(loc, 0) + 1
            locality_seen[loc] = loc_idx

            b["id"] = f"sector_{idx}"
            b["index"] = idx
            b["locality_index"] = loc_idx

            # If multiple buckets inside same locality: 'Sholinganallur Sector - 2', etc.
            if locality_counts[loc] > 1:
                sec_name = f"{loc} Sector - {loc_idx}"
            else:
                sec_name = f"{loc} Sector"

            b["label"] = sec_name
            b["name"] = sec_name
            b["chainage"] = f"CH {(idx - 1) * 100:04d} - {idx * 100:04d}m"
            for s in b["stems"]:
                if s in updated_meta:
                    updated_meta[s]["geo_bucket"] = b["label"]
                    updated_meta[s]["sector_id"] = b["id"]
                    updated_meta[s]["sector_name"] = b["name"]
                    updated_meta[s]["locality"] = loc

        return updated_meta, buckets


def extract_full_image_metadata(image_path_or_bytes) -> Dict[str, Any]:
    """Inspect and extract all available technical & EXIF metadata from an image."""
    try:
        from PIL import Image, ExifTags
        if isinstance(image_path_or_bytes, Image.Image):
            img = image_path_or_bytes
        elif isinstance(image_path_or_bytes, (str, Path)):
            img = Image.open(image_path_or_bytes)
        else:
            import io
            img = Image.open(io.BytesIO(image_path_or_bytes))

        w, h = img.size
        fmt = str(img.format or "").upper()
        res = {
            "format": fmt,
            "dimensions": f"{w}x{h}",
            "width": w,
            "height": h,
            "megapixels": round((w * h) / 1_000_000, 2),
            "has_exif": False,
            "camera": None,
            "camera_make": None,
            "camera_model": None,
            "software": None,
            "date_taken": None,
            "gps": None,
            "altitude_m": None,
            "focal_length": None,
            "iso": None,
            "raw_tags_count": 0,
        }

        # Check GPS first
        gps = extract_gps_from_exif(img)
        if gps:
            res["gps"] = [gps[0], gps[1]]

        exif_obj = None
        try:
            exif_obj = img.getexif()
        except Exception:
            pass

        if not exif_obj or len(exif_obj) == 0:
            return res

        res["has_exif"] = True
        res["raw_tags_count"] = len(exif_obj)

        # Make & Model
        make = str(exif_obj.get(271) or "").strip()
        model = str(exif_obj.get(272) or "").strip()
        if make:
            res["camera_make"] = make
        if model:
            res["camera_model"] = model
        if make or model:
            res["camera"] = " ".join(filter(None, [make, model]))

        # Software
        soft = str(exif_obj.get(305) or "").strip()
        if soft:
            res["software"] = soft

        # Date
        dt = str(exif_obj.get(306) or "").strip()
        if dt:
            res["date_taken"] = dt

        # Sub-IFDs
        if hasattr(ExifTags, "IFD"):
            # Exif SubIFD
            try:
                exif_sub = exif_obj.get_ifd(ExifTags.IFD.Exif)
                if exif_sub:
                    dt_orig = exif_sub.get(36867) or exif_sub.get(36868)
                    if dt_orig:
                        res["date_taken"] = str(dt_orig).strip()
                    focal = exif_sub.get(37386)
                    if focal is not None:
                        f_val = float(focal) if not isinstance(focal, tuple) else (float(focal[0]) / float(focal[1]))
                        res["focal_length"] = f"{round(f_val, 1)}mm"
                    iso = exif_sub.get(34855)
                    if iso:
                        res["iso"] = int(iso) if isinstance(iso, (int, str)) else iso
            except Exception:
                pass

            # GPS SubIFD altitude & direction
            try:
                gps_sub = exif_obj.get_ifd(ExifTags.IFD.GPSInfo)
                if gps_sub:
                    if 6 in gps_sub:
                        alt = gps_sub[6]
                        if hasattr(alt, "numerator") and hasattr(alt, "denominator") and alt.denominator:
                            res["altitude_m"] = round(float(alt.numerator) / float(alt.denominator), 1)
                        elif isinstance(alt, (tuple, list)) and len(alt) >= 2 and alt[1]:
                            res["altitude_m"] = round(float(alt[0]) / float(alt[1]), 1)
                        elif isinstance(alt, (int, float)):
                            res["altitude_m"] = round(float(alt), 1)
                    if 17 in gps_sub:
                        img_dir = gps_sub[17]
                        if hasattr(img_dir, "numerator") and hasattr(img_dir, "denominator") and img_dir.denominator:
                            res["heading"] = round(float(img_dir.numerator) / float(img_dir.denominator), 1)
                        elif isinstance(img_dir, (int, float)):
                            res["heading"] = round(float(img_dir), 1)
                        if res["heading"] is not None and res["yaw"] is None:
                            res["yaw"] = res["heading"]
            except Exception:
                pass

        # Extract XMP metadata (drone-dji, camera telemetry, gimbal yaw/pitch/roll)
        xmp_str = ""
        xmp_obj = getattr(img, "info", {}).get("xmp") or getattr(img, "info", {}).get("XML:com.adobe.xmp")
        if isinstance(xmp_obj, bytes):
            xmp_str = xmp_obj.decode("utf-8", errors="ignore")
        elif isinstance(xmp_obj, str):
            xmp_str = xmp_obj
        elif isinstance(image_path_or_bytes, (str, Path)):
            try:
                with open(image_path_or_bytes, "rb") as f:
                    chunk = f.read(131072)
                    idx = chunk.find(b"<x:xmpmeta")
                    if idx != -1:
                        end_idx = chunk.find(b"</x:xmpmeta>", idx)
                        if end_idx != -1:
                            xmp_str = chunk[idx:end_idx+12].decode("utf-8", errors="ignore")
            except Exception:
                pass
        elif isinstance(image_path_or_bytes, bytes):
            try:
                idx = image_path_or_bytes.find(b"<x:xmpmeta")
                if idx != -1:
                    end_idx = image_path_or_bytes.find(b"</x:xmpmeta>", idx)
                    if end_idx != -1:
                        xmp_str = image_path_or_bytes[idx:end_idx+12].decode("utf-8", errors="ignore")
            except Exception:
                pass

        if xmp_str:
            import re
            def _extract_xmp_float(pat):
                m = re.search(pat, xmp_str)
                if m:
                    try:
                        return float(m.group(1))
                    except ValueError:
                        pass
                return None

            g_yaw = _extract_xmp_float(r'GimbalYawDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            g_pitch = _extract_xmp_float(r'GimbalPitchDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            g_roll = _extract_xmp_float(r'GimbalRollDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            f_yaw = _extract_xmp_float(r'FlightYawDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            f_pitch = _extract_xmp_float(r'FlightPitchDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            f_roll = _extract_xmp_float(r'FlightRollDegree=["\']([+-]?\d+(?:\.\d+)?)["\']')
            rel_alt = _extract_xmp_float(r'RelativeAltitude=["\']([+-]?\d+(?:\.\d+)?)["\']')
            lrf_lat = _extract_xmp_float(r'LRFTargetLat=["\']([+-]?\d+(?:\.\d+)?)["\']')
            lrf_lon = _extract_xmp_float(r'LRFTargetLon=["\']([+-]?\d+(?:\.\d+)?)["\']')
            lrf_dist = _extract_xmp_float(r'LRFTargetDistance=["\']([+-]?\d+(?:\.\d+)?)["\']')

            if g_yaw is not None:
                res["gimbal_yaw"] = round(g_yaw, 1)
            if g_pitch is not None:
                res["gimbal_pitch"] = round(g_pitch, 1)
            if g_roll is not None:
                res["gimbal_roll"] = round(g_roll, 1)
            if f_yaw is not None:
                res["flight_yaw"] = round(f_yaw, 1)
            if f_pitch is not None:
                res["flight_pitch"] = round(f_pitch, 1)
            if f_roll is not None:
                res["flight_roll"] = round(f_roll, 1)
            if rel_alt is not None:
                res["relative_altitude_m"] = round(rel_alt, 1)

            chosen_yaw = g_yaw if g_yaw is not None else f_yaw
            if chosen_yaw is not None:
                res["yaw"] = round(chosen_yaw, 1)
                res["heading"] = round(((chosen_yaw % 360.0) + 360.0) % 360.0, 1)

            chosen_pitch = g_pitch if g_pitch is not None else f_pitch
            if chosen_pitch is not None:
                res["pitch"] = round(chosen_pitch, 1)

            chosen_roll = g_roll if g_roll is not None else f_roll
            if chosen_roll is not None:
                res["roll"] = round(chosen_roll, 1)

            if lrf_lat and lrf_lon:
                res["lrf_target"] = {
                    "lat": round(lrf_lat, 6),
                    "lon": round(lrf_lon, 6),
                    "distance_m": round(lrf_dist or 0, 1)
                }

        return res
    except Exception:
        return {"has_exif": False, "format": "UNKNOWN", "gps": None}


def format_metadata_summary(stem: str, meta: Dict[str, Any]) -> str:
    """Format human-readable metadata line for terminal & server.log."""
    if not meta:
        return f"{stem}: No metadata available"

    parts = [f"{stem}: {meta.get('format', 'IMG')} {meta.get('dimensions', '')} ({meta.get('megapixels', 0)} MP)"]
    if meta.get("has_exif"):
        if meta.get("camera"):
            parts.append(f"Camera: {meta['camera']}")
        if meta.get("date_taken"):
            parts.append(f"Taken: {meta['date_taken']}")
        if meta.get("gps"):
            gps_str = f"GPS: ({meta['gps'][0]:.5f}, {meta['gps'][1]:.5f})"
            if meta.get("altitude_m"):
                gps_str += f" (Alt: {meta['altitude_m']}m)"
            parts.append(gps_str)
        else:
            parts.append("GPS: None (no coordinates in EXIF)")
        if meta.get("yaw") is not None or meta.get("heading") is not None:
            orient_parts = []
            if meta.get("heading") is not None:
                orient_parts.append(f"Hdg: {meta['heading']}°")
            if meta.get("pitch") is not None:
                orient_parts.append(f"Pitch: {meta['pitch']}°")
            if meta.get("roll") is not None:
                orient_parts.append(f"Roll: {meta['roll']}°")
            if orient_parts:
                parts.append("Cam: " + " ".join(orient_parts))
        if meta.get("software"):
            parts.append(f"Software: {meta['software']}")
    else:
        parts.append("EXIF: None (metadata stripped or format without EXIF)")

    return " | ".join(parts)


class CameraSpatialDeduplicator:
    """Uses all available camera metadata (GPS coordinates, altitude, compass heading,
    gimbal pitch/roll, laser rangefinder target, and EXIF timestamps) to project
    detected 2D bounding boxes into estimated 3D ground/corridor space and prevent
    double-counting across overlapping captures, multi-pass flights, and survey dates.
    """

    DEFAULT_HFOV = 68.0  # degrees (standard drone lens ~24mm eq.)
    DEFAULT_VFOV = 54.0  # degrees
    DEFAULT_ALTITUDE_M = 45.0
    DEFAULT_PITCH_DEG = -30.0

    @classmethod
    def project_detection_to_world(
        cls,
        box_xyxy: list[float],
        img_width: float,
        img_height: float,
        meta: dict[str, Any]
    ) -> Optional[dict[str, Any]]:
        """Project bounding box center to estimated geographic coordinate (lat, lon, distance)."""
        if not meta or not meta.get("gps"):
            return None

        gps = meta.get("gps")
        if not isinstance(gps, (list, tuple)) or len(gps) < 2:
            return None

        lat_c, lon_c = float(gps[0]), float(gps[1])
        alt = float(meta.get("altitude_m") or meta.get("relative_altitude_m") or cls.DEFAULT_ALTITUDE_M)
        heading = float(meta.get("heading") if meta.get("heading") is not None else (meta.get("yaw") or 0.0))
        pitch = float(meta.get("pitch") if meta.get("pitch") is not None else cls.DEFAULT_PITCH_DEG)

        W = max(1.0, float(img_width or 4032))
        H = max(1.0, float(img_height or 3024))

        x1, y1, x2, y2 = box_xyxy
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0

        # Normalized screen offset [-1.0, 1.0] from image center
        u = (cx - (W / 2.0)) / (W / 2.0)
        v = (cy - (H / 2.0)) / (H / 2.0)

        # Angular ray offsets
        delta_azimuth = u * (cls.DEFAULT_HFOV / 2.0)
        azimuth = ((heading + delta_azimuth) % 360.0 + 360.0) % 360.0

        # Downward pitch angle (pitch is usually negative, e.g. -25 to -87)
        eff_pitch = abs(pitch) + (v * (cls.DEFAULT_VFOV / 2.0))
        eff_pitch_deg = max(12.0, min(88.0, eff_pitch))

        # Ground distance calculation
        lrf = meta.get("lrf_target")
        if lrf and isinstance(lrf, dict) and lrf.get("distance_m"):
            dist_m = float(lrf["distance_m"]) * (1.0 - 0.20 * v)
        else:
            dist_m = alt / math.tan(math.radians(eff_pitch_deg))

        dist_m = max(10.0, min(250.0, dist_m))

        # Project coordinate using flat earth approximation for local distance
        d_north = dist_m * math.cos(math.radians(azimuth))
        d_east = dist_m * math.sin(math.radians(azimuth))

        lat_e = lat_c + (d_north / 111320.0)
        lon_e = lon_c + (d_east / (111320.0 * max(0.01, math.cos(math.radians(lat_c)))))

        return {
            "lat": round(lat_e, 7),
            "lon": round(lon_e, 7),
            "dist_m": round(dist_m, 1),
            "azimuth": round(azimuth, 1),
            "camera_gps": [round(lat_c, 7), round(lon_c, 7)],
            "camera_heading": round(heading, 1),
            "camera_alt_m": round(alt, 1),
        }

    @classmethod
    def deduplicate_captures(
        cls,
        captures: list[dict[str, Any]],
        distance_threshold_m: float = 14.0
    ) -> dict[str, Any]:
        """Re-identifies structural elements across multiple captures using camera telemetry.

        Prevents double-counting of piers, pier caps, girders, and foundations when
        multiple drone shots capture the same physical scene.
        """
        if not captures:
            return {
                "total_raw": 0,
                "total_unique": 0,
                "duplicates_prevented": 0,
                "unique_by_class": {},
                "clusters": []
            }

        # Collect all confirmed detections with their estimated world coordinates
        all_items: list[dict[str, Any]] = []

        for cap in captures:
            stem = cap.get("stem") or ""
            meta = cap.get("metadata") or {}
            if not meta.get("gps") and cap.get("gps"):
                meta = dict(meta)
                meta["gps"] = cap.get("gps")

            w = float(cap.get("width") or 4032)
            h = float(cap.get("height") or 3024)

            # Detections may come from raw instances or aggregated summary
            dets = cap.get("detections") or []
            if not dets and isinstance(cap.get("by_class"), dict):
                # Synthesize placeholder items if raw box array is missing
                for c_name, cnt in cap.get("by_class", {}).items():
                    for i in range(cnt):
                        all_items.append({
                            "stem": stem,
                            "class": c_name,
                            "score": 0.85,
                            "world": None,
                            "det_ref": None,
                        })
                continue

            for idx, d in enumerate(dets):
                if not isinstance(d, dict):
                    continue
                # Include detections for spatial tracking
                tier = d.get("tier") or "confirmed"

                b = d.get("box_xyxy") or [0, 0, w, h]
                cls_name = d.get("class") or "structure"
                score = float(d.get("score") or 0.8)

                world_proj = cls.project_detection_to_world(b, w, h, meta)
                if world_proj:
                    d["world_coords"] = [world_proj["lat"], world_proj["lon"]]
                    d["est_distance_m"] = world_proj["dist_m"]

                all_items.append({
                    "stem": stem,
                    "class": cls_name,
                    "score": score,
                    "box": b,
                    "world": world_proj,
                    "det_ref": d,
                    "date": cap.get("date") or "",
                })

        # Group items by class
        items_by_class: dict[str, list[dict[str, Any]]] = {}
        for it in all_items:
            items_by_class.setdefault(it["class"], []).append(it)

        unique_by_class: dict[str, int] = {}
        total_unique = 0
        duplicates_prevented = 0
        clusters_output = []

        for c_name, items in items_by_class.items():
            # Separate items with world projection from items without
            geo_items = [it for it in items if it["world"] is not None]
            no_geo_items = [it for it in items if it["world"] is None]

            # Spatial grid-indexed clustering on geo_items for O(N) instant execution
            clusters: list[list[dict[str, Any]]] = []
            grid: dict[tuple[int, int], list[int]] = {}
            # ~15 meters in degrees (lat: 111320m/deg, lon: ~108000m/deg)
            cell_deg = max(0.0001, distance_threshold_m / 111320.0)

            for it in geo_items:
                w_it = it["world"]
                lat_it, lon_it = w_it["lat"], w_it["lon"]
                gx = int(lon_it / cell_deg)
                gy = int(lat_it / cell_deg)

                matched_idx = None
                min_d = float("inf")

                # Check 3x3 neighboring spatial cells
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        cell_key = (gx + dx, gy + dy)
                        for c_idx in grid.get(cell_key, []):
                            cl = clusters[c_idx]
                            rep = cl[0]
                            w_rep = rep["world"]
                            dist = haversine_distance_meters(lat_it, lon_it, w_rep["lat"], w_rep["lon"])
                            same_photo = any(member["stem"] == it["stem"] for member in cl)
                            if not same_photo and dist <= distance_threshold_m and dist < min_d:
                                min_d = dist
                                matched_idx = c_idx

                if matched_idx is not None:
                    clusters[matched_idx].append(it)
                else:
                    new_idx = len(clusters)
                    clusters.append([it])
                    grid.setdefault((gx, gy), []).append(new_idx)

            # Sort clusters and assign canonical global IDs
            for cl_idx, cl in enumerate(clusters, 1):
                cl.sort(key=lambda x: -x["score"])
                primary = cl[0]
                global_id = f"{c_name}_{cl_idx:03d}"

                if primary["det_ref"]:
                    primary["det_ref"]["global_id"] = global_id
                    primary["det_ref"]["is_primary_instance"] = True

                for dup in cl[1:]:
                    if dup["det_ref"]:
                        dup["det_ref"]["global_id"] = global_id
                        dup["det_ref"]["is_duplicate_of"] = primary["stem"]
                        dup["det_ref"]["is_primary_instance"] = False
                    duplicates_prevented += 1

                clusters_output.append({
                    "class": c_name,
                    "global_id": global_id,
                    "observations_count": len(cl),
                    "primary_stem": primary["stem"],
                    "stems": list(set(x["stem"] for x in cl)),
                    "world_coords": [primary["world"]["lat"], primary["world"]["lon"]],
                })

            # For captures without GPS: fallback to max-observed per capture
            no_geo_count = 0
            if no_geo_items:
                stems_map: dict[str, int] = {}
                for it in no_geo_items:
                    stems_map[it["stem"]] = stems_map.get(it["stem"], 0) + 1
                no_geo_count = max(stems_map.values()) if stems_map else 0

            n_unique_for_class = len(clusters) + no_geo_count
            unique_by_class[c_name] = n_unique_for_class
            total_unique += n_unique_for_class

        total_raw = len(all_items)
        return {
            "total_raw": total_raw,
            "total_unique": total_unique,
            "duplicates_prevented": max(0, total_raw - total_unique),
            "unique_by_class": unique_by_class,
            "clusters_count": len(clusters_output),
            "clusters": clusters_output
        }

