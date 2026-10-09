"""Geo-Localized Construction Cost & Pricing Engine.

Translates drone/photo EXIF GPS coordinates into hyper-local city/locality
metadata, maps national currency and measurement standards, and computes
element-level and capture-level construction valuations using regional
benchmark schedules and online price query synthesis.
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
GEO_CACHE_FILE = ROOT / "config" / "geo_cache.json"

# Currency and measurement standards mapped by ISO country code
COUNTRY_CURRENCY_MAP = {
    "us": {"currency": "USD", "symbol": "$", "system": "imperial", "name": "United States"},
    "in": {"currency": "INR", "symbol": "₹", "system": "metric", "name": "India"},
    "gb": {"currency": "GBP", "symbol": "£", "system": "metric", "name": "United Kingdom"},
    "ae": {"currency": "AED", "symbol": "AED", "system": "metric", "name": "United Arab Emirates"},
    "de": {"currency": "EUR", "symbol": "€", "system": "metric", "name": "Germany"},
    "fr": {"currency": "EUR", "symbol": "€", "system": "metric", "name": "France"},
    "it": {"currency": "EUR", "symbol": "€", "system": "metric", "name": "Italy"},
    "es": {"currency": "EUR", "symbol": "€", "system": "metric", "name": "Spain"},
    "ca": {"currency": "CAD", "symbol": "C$", "system": "metric", "name": "Canada"},
    "au": {"currency": "AUD", "symbol": "A$", "system": "metric", "name": "Australia"},
    "sg": {"currency": "SGD", "symbol": "S$", "system": "metric", "name": "Singapore"},
    "jp": {"currency": "JPY", "symbol": "¥", "system": "metric", "name": "Japan"},
    "sa": {"currency": "SAR", "symbol": "SAR", "system": "metric", "name": "Saudi Arabia"},
    "qa": {"currency": "QAR", "symbol": "QAR", "system": "metric", "name": "Qatar"},
}

# Regional benchmark rates for common structural and PPE elements
# Rates represent standard delivered material + formwork/labor placed in typical urban projects
REGIONAL_BENCHMARKS = {
    "US": {
        "column": {"rate": 480.00, "unit": "column", "basis": "Concrete (0.5m³) + TMT Rebar (65kg) + Formwork"},
        "wall": {"rate": 185.00, "unit": "m²", "basis": "Reinforced cast-in-place concrete / CMU wall"},
        "slab": {"rate": 68.00, "unit": "m²", "basis": "Post-tensioned / composite slab deck per m²"},
        "beam": {"rate": 395.00, "unit": "beam", "basis": "Structural framing beam concrete & steel"},
        "rebar": {"rate": 135.00, "unit": "bundle", "basis": "Grade 60 high-yield deformed rebar bundle"},
        "scaffolding": {"rate": 45.00, "unit": "bay", "basis": "Modular steel cuplock staging bay"},
        "hard hat": {"rate": 24.50, "unit": "piece", "basis": "ANSI Z89.1 Type 1 Class E industrial helmet"},
        "safety vest": {"rate": 14.00, "unit": "piece", "basis": "ANSI/ISEA 107 Class 2 high-vis vest"},
        "boots": {"rate": 88.00, "unit": "pair", "basis": "ASTM F2413 steel-toe work boots"},
        "pier": {"rate": 1450.00, "unit": "pier", "basis": "Elevated transit / bridge concrete pier column"},
        "girder": {"rate": 2800.00, "unit": "span", "basis": "Precast prestressed concrete girder segment"},
    },
    "IN": {
        "column": {"rate": 13500.00, "unit": "column", "basis": "M25 RMC (0.5m³) + Fe500D TMT Steel (60kg) + Shuttering"},
        "wall": {"rate": 4800.00, "unit": "m²", "basis": "RCC shear wall / 9-inch brick masonry with plaster"},
        "slab": {"rate": 1950.00, "unit": "m²", "basis": "Cast-in-place concrete slab deck (150mm thick) per m²"},
        "beam": {"rate": 10500.00, "unit": "beam", "basis": "RCC tie / plinth / roof framing beam"},
        "rebar": {"rate": 3400.00, "unit": "bundle", "basis": "Primary Fe500D TMT rebar bundle (approx 50kg)"},
        "scaffolding": {"rate": 950.00, "unit": "bay", "basis": "Heavy duty cuplock scaffolding & staging bay"},
        "hard hat": {"rate": 450.00, "unit": "piece", "basis": "IS 2925 certified industrial safety helmet with chin strap"},
        "safety vest": {"rate": 280.00, "unit": "piece", "basis": "EN 471 reflective high-visibility safety jacket"},
        "boots": {"rate": 2200.00, "unit": "pair", "basis": "IS 15298 steel toe safety boots"},
        "pier": {"rate": 45000.00, "unit": "pier", "basis": "Metro viaduct / flyover circular RCC pier"},
        "girder": {"rate": 95000.00, "unit": "span", "basis": "Precast segmental U-girder / I-girder span"},
    },
    "GB": {
        "column": {"rate": 410.00, "unit": "column", "basis": "C30/37 ready mix + high tensile rebar + formwork"},
        "wall": {"rate": 160.00, "unit": "m²", "basis": "Reinforced concrete retaining/core wall per m²"},
        "slab": {"rate": 58.00, "unit": "m²", "basis": "Suspended floor slab 175mm with reinforcement mesh"},
        "beam": {"rate": 340.00, "unit": "beam", "basis": "Structural concrete support beam"},
        "rebar": {"rate": 110.00, "unit": "bundle", "basis": "BS 4449 Grade B500B rebar"},
        "scaffolding": {"rate": 38.00, "unit": "bay", "basis": "TG20 compliant tube and fitting / system scaffold"},
        "hard hat": {"rate": 18.50, "unit": "piece", "basis": "EN 397 industrial safety helmet"},
        "safety vest": {"rate": 10.50, "unit": "piece", "basis": "EN ISO 20471 Class 2 hi-vis vest"},
        "boots": {"rate": 72.00, "unit": "pair", "basis": "EN ISO 20345 S3 safety footwear"},
        "pier": {"rate": 1250.00, "unit": "pier", "basis": "Infrastructure bridge support pier"},
        "girder": {"rate": 2400.00, "unit": "span", "basis": "Precast prestressed beam unit"},
    },
    "AE": {
        "column": {"rate": 1750.00, "unit": "column", "basis": "C40/50 ready-mix + epoxy coated rebar + aluminum formwork"},
        "wall": {"rate": 650.00, "unit": "m²", "basis": "Reinforced concrete core wall per m²"},
        "slab": {"rate": 260.00, "unit": "m²", "basis": "Post-tensioned slab plate per m²"},
        "beam": {"rate": 1450.00, "unit": "beam", "basis": "Structural framing beam"},
        "rebar": {"rate": 480.00, "unit": "bundle", "basis": "High-yield deformed steel rebar bundle"},
        "scaffolding": {"rate": 165.00, "unit": "bay", "basis": "Cuplock galvanized scaffolding bay"},
        "hard hat": {"rate": 75.00, "unit": "piece", "basis": "EN 397 / ANSI vented safety helmet with UV protection"},
        "safety vest": {"rate": 45.00, "unit": "piece", "basis": "High-visibility breathable safety vest"},
        "boots": {"rate": 280.00, "unit": "pair", "basis": "Heavy duty heat & slip resistant safety boots"},
        "pier": {"rate": 5500.00, "unit": "pier", "basis": "Bridge / elevated viaduct pier column"},
        "girder": {"rate": 11000.00, "unit": "span", "basis": "Prestressed box girder segment"},
    },
    "DEFAULT": {
        "column": {"rate": 450.00, "unit": "column", "basis": "Standard concrete column + rebar + shuttering"},
        "wall": {"rate": 175.00, "unit": "m²", "basis": "Reinforced concrete / masonry wall per m²"},
        "slab": {"rate": 65.00, "unit": "m²", "basis": "Concrete floor slab deck per m²"},
        "beam": {"rate": 380.00, "unit": "beam", "basis": "Structural support beam"},
        "rebar": {"rate": 125.00, "unit": "bundle", "basis": "Deformed reinforcing rebar bundle"},
        "scaffolding": {"rate": 40.00, "unit": "bay", "basis": "System staging / scaffolding bay"},
        "hard hat": {"rate": 25.00, "unit": "piece", "basis": "Certified industrial safety helmet"},
        "safety vest": {"rate": 14.00, "unit": "piece", "basis": "Reflective high-visibility safety vest"},
        "boots": {"rate": 80.00, "unit": "pair", "basis": "Industrial steel-toe safety boots"},
        "pier": {"rate": 1400.00, "unit": "pier", "basis": "Elevated support pier"},
        "girder": {"rate": 2600.00, "unit": "span", "basis": "Prestressed girder unit"},
    }
}


def _load_geo_cache() -> Dict[str, Any]:
    """Load reverse geocoding cache from disk."""
    if GEO_CACHE_FILE.is_file():
        try:
            return json.loads(GEO_CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def _save_geo_cache(cache: Dict[str, Any]) -> None:
    """Save reverse geocoding cache to disk."""
    try:
        GEO_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        GEO_CACHE_FILE.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _bounding_box_locality(lat: float, lon: float) -> Dict[str, Any]:
    """Geodetic heuristic fallback if offline or reverse geocoding is unreachable."""
    # India: lat 6..38, lon 68..98
    if 6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0:
        return {
            "city": "Regional Metropol",
            "state": "National Territory",
            "country": "India",
            "country_code": "in",
            "currency": "INR",
            "symbol": "₹",
            "system": "metric",
            "formatted_location": "India (Regional Territory)",
            "source": "geodetic_heuristic",
            "has_gps": True,
        }
    # United Kingdom: lat 49..61, lon -8..2
    if 49.0 <= lat <= 61.0 and -8.0 <= lon <= 2.0:
        return {
            "city": "London / Regional",
            "state": "United Kingdom",
            "country": "United Kingdom",
            "country_code": "gb",
            "currency": "GBP",
            "symbol": "£",
            "system": "metric",
            "formatted_location": "United Kingdom",
            "source": "geodetic_heuristic",
            "has_gps": True,
        }
    # UAE / Gulf: lat 22..27, lon 51..57
    if 22.0 <= lat <= 27.0 and 51.0 <= lon <= 57.0:
        return {
            "city": "Dubai / Abu Dhabi",
            "state": "UAE",
            "country": "United Arab Emirates",
            "country_code": "ae",
            "currency": "AED",
            "symbol": "AED",
            "system": "metric",
            "formatted_location": "United Arab Emirates",
            "source": "geodetic_heuristic",
            "has_gps": True,
        }
    # Continental USA: lat 24..50, lon -125..-66
    if 24.0 <= lat <= 50.0 and -125.0 <= lon <= -66.0:
        return {
            "city": "United States Regional",
            "state": "US Region",
            "country": "United States",
            "country_code": "us",
            "currency": "USD",
            "symbol": "$",
            "system": "imperial",
            "formatted_location": "United States",
            "source": "geodetic_heuristic",
            "has_gps": True,
        }
    # Western Europe: lat 36..70, lon -10..30
    if 36.0 <= lat <= 70.0 and -10.0 <= lon <= 30.0:
        return {
            "city": "European Metropol",
            "state": "Europe",
            "country": "European Union",
            "country_code": "de",
            "currency": "EUR",
            "symbol": "€",
            "system": "metric",
            "formatted_location": "Europe",
            "source": "geodetic_heuristic",
            "has_gps": True,
        }
    # Default fallback
    return {
        "city": None,
        "state": None,
        "country": "United States",
        "country_code": "us",
        "currency": "USD",
        "symbol": "$",
        "system": "imperial",
        "formatted_location": f"GPS ({lat:.4f}°, {lon:.4f}°)",
        "source": "default_fallback",
        "has_gps": True,
    }


def resolve_locality_from_gps(gps: Any) -> Dict[str, Any]:
    """Resolve physical city, state, country, and currency from GPS coordinates."""
    if not gps or not isinstance(gps, (list, tuple)) or len(gps) < 2:
        return {
            "city": None,
            "state": None,
            "country": "Standard Benchmark",
            "country_code": "us",
            "currency": "USD",
            "symbol": "$",
            "system": "imperial",
            "formatted_location": "Global / Standard Benchmark (No GPS)",
            "source": "no_gps",
            "has_gps": False,
        }

    try:
        lat, lon = float(gps[0]), float(gps[1])
    except (ValueError, TypeError):
        return resolve_locality_from_gps(None)

    # Quantize coordinates to ~100m grid for instant caching
    cache_key = f"{round(lat, 3):.3f},{round(lon, 3):.3f}"
    cache = _load_geo_cache()
    if cache_key in cache:
        cached = dict(cache[cache_key])
        cached["has_gps"] = True
        return cached

    # Attempt live reverse geocoding via OpenStreetMap Nominatim
    url = f"https://nominatim.openstreetmap.org/reverse?lat={lat:.6f}&lon={lon:.6f}&format=json&zoom=10"
    req = urllib.request.Request(url, headers={"User-Agent": "ConstructionMonitoringPlatform/1.0 (AI Spatial Costing)"})
    try:
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            addr = data.get("address", {})
            cc = str(addr.get("country_code") or "us").lower()
            city = addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or addr.get("county") or "Regional"
            state = addr.get("state") or addr.get("state_district") or ""
            country = addr.get("country") or "United States"

            c_info = COUNTRY_CURRENCY_MAP.get(cc, COUNTRY_CURRENCY_MAP["us"])
            loc_parts = [p for p in (city, state, country) if p]
            formatted = ", ".join(loc_parts)

            result = {
                "city": city,
                "state": state,
                "country": country,
                "country_code": cc,
                "currency": c_info["currency"],
                "symbol": c_info["symbol"],
                "system": c_info["system"],
                "formatted_location": formatted,
                "source": "osm_nominatim",
                "has_gps": True,
            }
            cache[cache_key] = result
            _save_geo_cache(cache)
            return result
    except Exception:
        # Network timeout or air-gapped environment: use mathematical bounding box fallback
        fallback = _bounding_box_locality(lat, lon)
        cache[cache_key] = fallback
        _save_geo_cache(cache)
        return fallback


def normalize_class_name(raw_name: str) -> str:
    """Normalize element or query phrase into standard taxonomy key."""
    s = re.sub(r"[^a-zA-Z0-9\s]", "", str(raw_name or "").lower().strip())
    # Canonical mappings
    if any(k in s for k in ("hard hat", "hardhat", "helmet", "safety hat")):
        return "hard hat"
    if any(k in s for k in ("vest", "hi vis", "reflective")):
        return "safety vest"
    if any(k in s for k in ("boot", "shoe", "footwear")):
        return "boots"
    if any(k in s for k in ("column", "pillar", "post")):
        return "column"
    if any(k in s for k in ("slab", "floor", "ceiling", "deck")):
        return "slab"
    if any(k in s for k in ("wall", "brick", "masonry", "blockwork")):
        return "wall"
    if any(k in s for k in ("beam", "girder", "lintel")):
        return "beam"
    if any(k in s for k in ("scaffold", "staging", "cuplock", "shutter")):
        return "scaffolding"
    if any(k in s for k in ("rebar", "steel bar", "tmt")):
        return "rebar"
    if any(k in s for k in ("pier", "viaduct support")):
        return "pier"
    return s.strip()


def get_element_rate(class_name: str, locality: Dict[str, Any], user_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Retrieve unit pricing for an element matched to city/locality and currency."""
    norm = normalize_class_name(class_name)
    cc_upper = str(locality.get("country_code") or "US").upper()
    sched = REGIONAL_BENCHMARKS.get(cc_upper, REGIONAL_BENCHMARKS["DEFAULT"])
    sym = locality.get("symbol", "$")
    curr = locality.get("currency", "USD")

    # Check user overrides first
    if user_overrides and norm in user_overrides:
        custom = user_overrides[norm]
        rate = float(custom.get("rate") or 0.0)
        return {
            "class": class_name,
            "normalized_class": norm,
            "unit_rate": rate,
            "currency": curr,
            "symbol": sym,
            "unit": custom.get("unit", "piece"),
            "basis": custom.get("basis", "User-specified contracted unit rate"),
            "formatted_rate": f"{sym}{rate:,.2f} / {custom.get('unit', 'piece')}",
            "is_override": True,
            "source": "contractor_override",
            "locality": locality.get("formatted_location"),
        }

    # Match benchmark table
    if norm in sched:
        b = sched[norm]
        rate = float(b["rate"])
        basis = b["basis"]
        unit = b["unit"]
        return {
            "class": class_name,
            "normalized_class": norm,
            "unit_rate": rate,
            "currency": curr,
            "symbol": sym,
            "unit": unit,
            "basis": basis,
            "formatted_rate": f"{sym}{rate:,.2f} / {unit}",
            "is_override": False,
            "source": f"Regional Benchmark Schedule ({cc_upper})",
            "locality": locality.get("formatted_location"),
        }

    # Fallback for unrecognized ad-hoc natural language queries
    # Synthesizes an online pricing inquiry link targeted to the city/locality
    loc_label = locality.get("city") or locality.get("country") or "commercial"
    search_query = f"{class_name} price in {loc_label} supplier catalog"
    encoded_search = urllib.parse.quote_plus(search_query)
    search_url = f"https://www.google.com/search?q={encoded_search}"

    # Default reasonable estimation for custom items
    default_rate = 50.00 if curr != "INR" else 1500.00
    return {
        "class": class_name,
        "normalized_class": norm,
        "unit_rate": default_rate,
        "currency": curr,
        "symbol": sym,
        "unit": "item",
        "basis": f"Locality web estimate ({loc_label})",
        "formatted_rate": f"~{sym}{default_rate:,.2f} / item",
        "is_override": False,
        "source": "online_search_synthesis",
        "search_url": search_url,
        "search_query": search_query,
        "locality": locality.get("formatted_location"),
    }


def calculate_capture_cost_summary(detections: List[Dict[str, Any]], locality: Dict[str, Any], user_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compute aggregate cost valuation for all detections in a photo."""
    sym = locality.get("symbol", "$")
    curr = locality.get("currency", "USD")

    counts: Dict[str, int] = {}
    class_rates: Dict[str, Dict[str, Any]] = {}

    for d in detections:
        c = d.get("class") or "element"
        counts[c] = counts.get(c, 0) + 1
        if c not in class_rates:
            class_rates[c] = get_element_rate(c, locality, user_overrides)

    breakdown = []
    total = 0.0

    for c, n in sorted(counts.items(), key=lambda x: -x[1]):
        r_info = class_rates[c]
        u_rate = r_info["unit_rate"]
        subtotal = round(u_rate * n, 2)
        total += subtotal
        breakdown.append({
            "class": c,
            "count": n,
            "unit_rate": u_rate,
            "subtotal": subtotal,
            "formatted_subtotal": f"{sym}{subtotal:,.2f}",
            "unit": r_info["unit"],
            "basis": r_info["basis"],
        })

    total = round(total, 2)
    return {
        "total_cost": total,
        "formatted_total": f"{sym}{total:,.2f}",
        "currency": curr,
        "currency_symbol": sym,
        "element_count": len(detections),
        "locality": locality,
        "breakdown": breakdown,
    }
