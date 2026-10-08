"""Spatial Geo-Clustering & Radius Bucket Manager for Drone Captures.

Uses EXIF metadata (GPS Latitude & Longitude) to automatically cluster drone images
into spatial area buckets based on a configurable distance radius (in meters).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any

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
                # Update centroid running mean
                n = assigned_bucket["count"]
                assigned_bucket["centroid_lat"] += (lat - assigned_bucket["centroid_lat"]) / n
                assigned_bucket["centroid_lon"] += (lon - assigned_bucket["centroid_lon"]) / n
                meta["geo_bucket"] = assigned_bucket["label"]
            else:
                # Create a new area bucket
                bucket_index = len(buckets) + 1
                b_label = f"{self.prefix} #{bucket_index}"
                new_bucket = {
                    "id": f"bucket_{bucket_index}",
                    "label": b_label,
                    "centroid_lat": lat,
                    "centroid_lon": lon,
                    "count": 1,
                    "stems": [stem]
                }
                buckets.append(new_bucket)
                meta["geo_bucket"] = b_label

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

            # GPS SubIFD altitude
            try:
                gps_sub = exif_obj.get_ifd(ExifTags.IFD.GPSInfo)
                if gps_sub and 6 in gps_sub:
                    alt = gps_sub[6]
                    if hasattr(alt, "numerator") and hasattr(alt, "denominator") and alt.denominator:
                        res["altitude_m"] = round(float(alt.numerator) / float(alt.denominator), 1)
                    elif isinstance(alt, (tuple, list)) and len(alt) >= 2 and alt[1]:
                        res["altitude_m"] = round(float(alt[0]) / float(alt[1]), 1)
                    elif isinstance(alt, (int, float)):
                        res["altitude_m"] = round(float(alt), 1)
            except Exception:
                pass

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
        if meta.get("software"):
            parts.append(f"Software: {meta['software']}")
    else:
        parts.append("EXIF: None (metadata stripped or format without EXIF)")

    return " | ".join(parts)
