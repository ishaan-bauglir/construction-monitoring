"""5D Cost, Earned Value Management (EVM), and Material Quantity Takeoff (QTO) Engine.

Translates verified BIM element states into physical material consumption
(concrete m³, rebar tonnes, formwork m²) and financial valuations using geo-localized
benchmark rates from scripts/geo_pricing.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import geo_pricing as GP

# Baseline default unit rates (USD fallback) if geo_pricing does not have specific material keys
DEFAULT_MATERIAL_RATES = {
    "concrete_m3": 135.0,        # Delivered ready-mix + placing per m³
    "rebar_tonne": 950.0,        # Fe500 / Grade 60 high-tensile steel placed per metric tonne
    "shuttering_m2": 28.0,       # Plywood / steel shuttering labor & staging per m²
    "earthwork_m3": 14.0,        # Bulk excavation per m³
}


def get_localized_material_rates(lat: Optional[float], lon: Optional[float], user_overrides: Optional[dict] = None) -> Dict[str, Any]:
    """Derives regional material unit rates and currency from GPS coordinates."""
    locality = GP.resolve_locality_from_gps([lat, lon] if lat is not None and lon is not None else None)
    country_code = str(locality.get("country_code", "DEFAULT")).upper()
    currency = locality.get("currency", "USD")
    symbol = locality.get("symbol", "$")

    rates = dict(DEFAULT_MATERIAL_RATES)

    # Convert to INR if in India
    if country_code == "IN":
        rates = {
            "concrete_m3": 7200.0,      # M25 RMC placed per m³
            "rebar_tonne": 68000.0,     # Primary TMT Fe500D per metric tonne
            "shuttering_m2": 450.0,     # Steel / ply shuttering per m²
            "earthwork_m3": 160.0,      # Mechanical excavation per m³
        }
    elif country_code == "GB":
        rates = {
            "concrete_m3": 115.0,       # £ per m³
            "rebar_tonne": 820.0,       # £ per tonne
            "shuttering_m2": 24.0,
            "earthwork_m3": 12.0,
        }
    elif country_code == "AE":
        rates = {
            "concrete_m3": 380.0,       # AED per m³
            "rebar_tonne": 3100.0,      # AED per tonne
            "shuttering_m2": 85.0,
            "earthwork_m3": 35.0,
        }

    # Apply user overrides if specified
    if user_overrides:
        for k, v in user_overrides.items():
            if k in rates and isinstance(v, (int, float)) and v > 0:
                rates[k] = float(v)

    return {
        "locality": locality,
        "currency": currency,
        "symbol": symbol,
        "rates": rates
    }


def compute_element_cost(element: dict, rates: dict) -> float:
    """Computes total estimated installed cost for a single BIM element."""
    q = element.get("quantities", {})
    vol_m3 = float(q.get("volume_m3", 0.0))
    rebar_kg = float(q.get("rebar_kg", 0.0))
    area_m2 = float(q.get("area_m2", 0.0))

    cost_concrete = vol_m3 * rates.get("concrete_m3", 135.0)
    cost_steel = (rebar_kg / 1000.0) * rates.get("rebar_tonne", 950.0)
    # Estimate formwork contact area (approx 3x footprint area for columns, 1x for slabs)
    contact_area = area_m2 * 2.5 if element.get("group") in ("columns", "walls") else area_m2
    cost_formwork = contact_area * rates.get("shuttering_m2", 28.0)

    return round(cost_concrete + cost_steel + cost_formwork, 2)


def calculate_bim_financials_and_materials(
    elements: List[Dict[str, Any]],
    element_states: Dict[str, Dict[str, Any]],
    site_origin_lat: Optional[float] = None,
    site_origin_lon: Optional[float] = None,
    user_rate_overrides: Optional[dict] = None
) -> Dict[str, Any]:
    """Calculates overall 5D material consumption ledger and Earned Value financial summary."""
    rate_bundle = get_localized_material_rates(site_origin_lat, site_origin_lon, user_rate_overrides)
    rates = rate_bundle["rates"]
    sym = rate_bundle["symbol"]
    currency = rate_bundle["currency"]

    total_concrete_m3 = 0.0
    consumed_concrete_m3 = 0.0

    total_rebar_tonnes = 0.0
    placed_rebar_tonnes = 0.0

    total_formwork_m2 = 0.0
    active_formwork_m2 = 0.0

    total_budget = 0.0
    earned_value = 0.0

    category_costs: Dict[str, Dict[str, float]] = {}
    element_valuations: Dict[str, Dict[str, Any]] = {}

    for el in elements:
        guid = el["guid"]
        group = el.get("group", "general")
        q = el.get("quantities", {})
        
        v_m3 = float(q.get("volume_m3", 0.0))
        reb_t = float(q.get("rebar_kg", 0.0)) / 1000.0
        area_m2 = float(q.get("area_m2", 0.0))

        el_cost = compute_element_cost(el, rates)
        total_budget += el_cost
        total_concrete_m3 += v_m3
        total_rebar_tonnes += reb_t
        total_formwork_m2 += area_m2

        # Status check
        state_info = element_states.get(guid, {})
        status = state_info.get("status", "NOT_STARTED")

        weight = 0.0
        if status in ("VERIFIED_BUILT", "INFERRED_COMPLETE"):
            weight = 1.0
        elif status == "IN_PROGRESS":
            weight = 0.50  # 50% earned value for in-progress rebar/shuttering

        el_earned = el_cost * weight
        earned_value += el_earned
        consumed_concrete_m3 += v_m3 * weight
        placed_rebar_tonnes += reb_t * weight
        if status == "IN_PROGRESS":
            active_formwork_m2 += area_m2

        # Group rollup
        if group not in category_costs:
            category_costs[group] = {"budget": 0.0, "earned": 0.0, "volume_m3": 0.0}
        category_costs[group]["budget"] += el_cost
        category_costs[group]["earned"] += el_earned
        category_costs[group]["volume_m3"] += v_m3

        element_valuations[guid] = {
            "name": el.get("name"),
            "status": status,
            "cost_installed": el_cost,
            "earned_value": round(el_earned, 2),
            "volume_m3": round(v_m3, 3),
            "rebar_tonnes": round(reb_t, 3),
        }

    financial_pct = round((earned_value / max(1.0, total_budget)) * 100.0, 1)
    estimate_to_complete = max(0.0, total_budget - earned_value)

    return {
        "currency": currency,
        "symbol": sym,
        "locality_name": rate_bundle["locality"].get("formatted_location"),
        "unit_rates_used": rates,
        "materials": {
            "concrete": {
                "unit": "m³",
                "planned": round(total_concrete_m3, 2),
                "consumed": round(consumed_concrete_m3, 2),
                "remaining": round(max(0.0, total_concrete_m3 - consumed_concrete_m3), 2),
                "consumed_pct": round((consumed_concrete_m3 / max(1.0, total_concrete_m3)) * 100.0, 1)
            },
            "rebar": {
                "unit": "tonnes",
                "planned": round(total_rebar_tonnes, 2),
                "placed": round(placed_rebar_tonnes, 2),
                "remaining": round(max(0.0, total_rebar_tonnes - placed_rebar_tonnes), 2),
                "placed_pct": round((placed_rebar_tonnes / max(1.0, total_rebar_tonnes)) * 100.0, 1)
            },
            "formwork": {
                "unit": "m²",
                "total_surface_m2": round(total_formwork_m2, 1),
                "active_cycle_m2": round(active_formwork_m2, 1)
            }
        },
        "financials": {
            "budget_at_completion": round(total_budget, 2),
            "earned_value": round(earned_value, 2),
            "estimate_to_complete": round(estimate_to_complete, 2),
            "financial_progress_pct": financial_pct,
            "categories": {
                grp: {
                    "budget": round(v["budget"], 2),
                    "earned": round(v["earned"], 2),
                    "pct": round((v["earned"] / max(1.0, v["budget"])) * 100.0, 1),
                    "volume_m3": round(v["volume_m3"], 2)
                }
                for grp, v in category_costs.items()
            }
        },
        "element_valuations": element_valuations
    }
