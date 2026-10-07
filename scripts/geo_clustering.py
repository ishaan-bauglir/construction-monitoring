"""Spatial Geo-Clustering & Radius Bucket Manager for Drone Captures.

Uses EXIF metadata (GPS Latitude & Longitude) to automatically cluster drone images
into spatial area buckets based on a configurable distance radius (in meters).
"""

from __future__ import annotations

import math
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
        if isinstance(image_path_or_bytes, (str, Image.Image)):
            img = image_path_or_bytes if isinstance(image_path_or_bytes, Image.Image) else Image.open(image_path_or_bytes)
        else:
            import io
            img = Image.open(io.BytesIO(image_path_or_bytes))

        exif = img._getexif()
        if not exif:
            return None

        gps_info = {}
        for tag, value in exif.items():
            tag_name = ExifTags.TAGS.get(tag, tag)
            if tag_name == "GPSInfo":
                for gps_tag in value:
                    sub_tag_name = ExifTags.GPSTAGS.get(gps_tag, gps_tag)
                    gps_info[sub_tag_name] = value[gps_tag]

        if not gps_info:
            return None

        def _convert_to_degrees(value):
            d, m, s = value
            return float(d) + (float(m) / 60.0) + (float(s) / 3600.0)

        lat = _convert_to_degrees(gps_info["GPSLatitude"])
        if gps_info.get("GPSLatitudeRef", "N") != "N":
            lat = -lat

        lon = _convert_to_degrees(gps_info["GPSLongitude"])
        if gps_info.get("GPSLongitudeRef", "E") != "E":
            lon = -lon

        return (lat, lon)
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
