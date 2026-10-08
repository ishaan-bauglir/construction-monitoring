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
