"""Site Profiles & Configuration Registry (autofill defaults & taxonomy rules).

Defines configuration defaults, EXIF radius parameters (100m standard),
Grounding DINO natural language prompt taxonomy, and metrics for each
infrastructure domain (Building, Metro, Rail, Road, Bridge, General).
"""

from __future__ import annotations

SITE_PROFILES = {
    "building": {
        "id": "building",
        "name": "Building Construction",
        "description": "Vertical multi-storey structures, framing, columns, walls, slabs.",
        "tracking_mode": "floor",
        "geo_clustering": {
            "enabled": False,
            "radius_meters": 100,
            "naming_prefix": "Tower Section"
        },
        "taxonomy": [
            {
                "name": "column", "group": "columns", "ifc": "IfcColumn", "metric": "count",
                "color": "#FF3B30",
                "prompts": ["a reinforced concrete column", "a concrete column", "a concrete pillar", "a column under construction"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_ratio": 1.10, "min_area_frac": 0.0001, "max_area_frac": 0.35,
                "verify": ["a photo of a concrete column", "a photo of a concrete pillar"]
            },
            {
                "name": "wall", "group": "walls", "ifc": "IfcWall", "metric": "area",
                "color": "#FF9500",
                "prompts": ["a vertical concrete wall", "a concrete wall", "a concrete block wall", "a red brick wall", "a brick masonry wall"],
                "box_threshold": 0.14, "text_threshold": 0.10,
                "min_area_frac": 0.002, "max_area_frac": 0.80,
                "verify": ["a photo of a concrete wall", "a photo of a brick wall"]
            },
            {
                "name": "slab", "group": "slabs", "ifc": "IfcSlab", "metric": "area",
                "color": "#0A84FF",
                "prompts": ["a concrete ceiling", "a concrete floor plate", "a suspended concrete slab", "a concrete roof slab", "a horizontal concrete surface", "a concrete floor"],
                "box_threshold": 0.15, "text_threshold": 0.10,
                "min_area_frac": 0.01, "max_area_frac": 0.90,
                "verify": ["a photo of a concrete slab", "a photo of a concrete ceiling"]
            }
        ]
    },
    "metro": {
        "id": "metro",
        "name": "Metro Viaduct & Station",
        "description": "Elevated metro line viaducts, pile caps, piers, pier caps, girders, and deck plinths.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "foundation", "name": "Piling & Foundation", "classes": ["pile_cap"], "required_for_complete": ["pile_cap"]},
            {"stage": 2, "id": "substructure", "name": "Pier Substructure", "classes": ["pier"], "required_for_complete": ["pier"]},
            {"stage": 3, "id": "crosshead", "name": "Pier Cap & Crosshead", "classes": ["pier_cap"], "required_for_complete": ["pier_cap"]},
            {"stage": 4, "id": "superstructure", "name": "Girder Superstructure", "classes": ["girder"], "required_for_complete": ["girder"]},
            {"stage": 5, "id": "deck", "name": "Viaduct Deck & Plinth", "classes": ["deck_track"], "required_for_complete": ["deck_track"]}
        ],
        "macro_milestones": [
            {
                "order": 1,
                "id": "earthwork",
                "name": "Earthwork",
                "subtitle": "Site Prep & Foundations",
                "closing_label": "All Earthwork Finished",
                "weight": 25,
                "micro_milestones": [
                    {"id": "earthwork_activity", "name": "Earthwork & Site Prep", "type": "inception"},
                    {"id": "piling_drilling", "name": "Piling Drill Active", "type": "proxy"},
                    {"id": "all_earthwork_finished", "name": "All Earthwork Finished", "type": "finish_gate"}
                ]
            },
            {
                "order": 2,
                "id": "substructure",
                "name": "Substructure",
                "subtitle": "Piles, Piers & Pier Caps",
                "closing_label": "Substructure Finished",
                "weight": 35,
                "micro_milestones": [
                    {"id": "first_pile_cap", "name": "First Pile Cap Placed", "type": "inception"},
                    {"id": "all_pile_caps_finished", "name": "All Pile Caps Finished", "type": "finish_gate"},
                    {"id": "first_pier", "name": "First Pier Placed", "type": "inception"},
                    {"id": "all_piers_finished", "name": "All Piers Finished", "type": "finish_gate"},
                    {"id": "first_pier_cap", "name": "First Pier Cap Placed", "type": "inception"},
                    {"id": "all_pier_caps_finished", "name": "All Pier Caps Finished", "type": "finish_gate"},
                    {"id": "all_substructure_finished", "name": "Substructure Finished", "type": "macro_gate"}
                ]
            },
            {
                "order": 3,
                "id": "superstructure",
                "name": "Superstructure",
                "subtitle": "Viaduct Girder Erection",
                "closing_label": "Superstructure Finished",
                "weight": 25,
                "micro_milestones": [
                    {"id": "first_girder", "name": "First Girder Placed", "type": "inception"},
                    {"id": "girder_erection_ongoing", "name": "Girder Erection Ongoing", "type": "progress"},
                    {"id": "all_girders_finished", "name": "All Girders Finished", "type": "macro_gate"}
                ]
            },
            {
                "order": 4,
                "id": "rail_deck",
                "name": "Rail & Deck",
                "subtitle": "Track Plinth & Rail Work",
                "closing_label": "All Rail Work Finished",
                "weight": 15,
                "micro_milestones": [
                    {"id": "deck_slab_cast", "name": "Viaduct Deck Slab Cast", "type": "inception"},
                    {"id": "all_rail_finished", "name": "All Rail Work Finished", "type": "macro_gate"}
                ]
            }
        ],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Metro Span"
        },
        "taxonomy": [
            {
                "name": "pile_cap", "group": "foundation", "ifc": "IfcFooting", "metric": "count",
                "color": "#AC8E68",
                "prompts": ["concrete pile cap foundation footing", "ground pile cap footing", "bored pile foundation footing at ground"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.50,
                "verify": ["a photo of a concrete pile cap foundation footing", "a photo of a foundation footing at ground level"]
            },
            {
                "name": "pier", "group": "piers", "ifc": "IfcColumn", "metric": "count",
                "color": "#FF3B30",
                "prompts": ["vertical concrete metro pier shaft", "vertical cylindrical bridge pier column", "vertical viaduct pier pillar", "circular concrete pier shaft"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.60,
                "verify": ["a photo of a vertical concrete pier shaft", "a photo of a vertical cylindrical bridge column"]
            },
            {
                "name": "pier_cap", "group": "pier_caps", "ifc": "IfcBeam", "metric": "count",
                "color": "#FF9500",
                "prompts": ["hammerhead pier cap", "pier cap crosshead beam", "viaduct pier cap crosshead", "cantilevered pier cap beam"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.45,
                "verify": ["a photo of a hammerhead pier cap", "a photo of a pier cap crosshead beam"]
            },
            {
                "name": "girder", "group": "girders", "ifc": "IfcBeam", "metric": "count",
                "color": "#BF5AF2",
                "prompts": ["horizontal u-girder beam", "horizontal precast segmental box girder span", "horizontal viaduct girder beam span", "precast concrete bridge girder"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.002, "max_area_frac": 0.70,
                "verify": ["a photo of a horizontal viaduct girder span", "a photo of a precast segmental box girder beam"]
            },
            {
                "name": "deck_track", "group": "deck", "ifc": "IfcSlab", "metric": "area",
                "color": "#0A84FF",
                "prompts": ["viaduct deck slab surface", "track plinth slab", "concrete viaduct deck surface"],
                "box_threshold": 0.14, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of a viaduct deck surface", "a photo of a concrete track slab"]
            }
        ]
    },
    "rail": {
        "id": "rail",
        "name": "Railway Line & Trackbed",
        "description": "Linear railway trackbed, subgrade, ballast layer, concrete sleepers, steel rails, and catenary masts.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "formation", "name": "Earthwork & Subgrade", "classes": ["subgrade"], "required_for_complete": ["subgrade"]},
            {"stage": 2, "id": "ballast", "name": "Ballast Bed Course", "classes": ["ballast"], "required_for_complete": ["ballast"]},
            {"stage": 3, "id": "sleepers", "name": "Track Sleepers / Ties", "classes": ["sleepers"], "required_for_complete": ["sleepers"]},
            {"stage": 4, "id": "rails", "name": "Steel Rail Linking", "classes": ["steel_rail"], "required_for_complete": ["steel_rail"]},
            {"stage": 5, "id": "catenary", "name": "Electrification Masts", "classes": ["catenary_mast"], "required_for_complete": ["catenary_mast"]}
        ],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Rail Ch."
        },
        "taxonomy": [
            {
                "name": "subgrade", "group": "formation", "ifc": "IfcEarthworkCut", "metric": "area",
                "color": "#AC8E68",
                "prompts": ["compacted subgrade", "formation soil bed", "geotextile blanket layer", "railway formation layer"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.95,
                "verify": ["a photo of compacted railway subgrade", "a photo of dirt trackbed formation"]
            },
            {
                "name": "ballast", "group": "ballast", "ifc": "IfcCourse", "metric": "area",
                "color": "#8E8E93",
                "prompts": ["crushed rock ballast", "sub-ballast gravel layer", "stone track ballast bed"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of crushed rock track ballast", "a photo of gravel railway ballast"]
            },
            {
                "name": "sleepers", "group": "sleepers", "ifc": "IfcTrackElement", "metric": "count",
                "color": "#FF9500",
                "prompts": ["concrete railway sleepers", "railroad ties", "concrete railway ties"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.0005, "max_area_frac": 0.35,
                "verify": ["a photo of concrete railway ties", "a photo of railroad sleepers"]
            },
            {
                "name": "steel_rail", "group": "rails", "ifc": "IfcRail", "metric": "area",
                "color": "#34C759",
                "prompts": ["steel running rail", "railway steel track rails", "parallel steel rail lines"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.85,
                "verify": ["a photo of steel running rails", "a photo of railway track"]
            },
            {
                "name": "catenary_mast", "group": "electrification", "ifc": "IfcColumn", "metric": "count",
                "color": "#FF375F",
                "prompts": ["catenary mast pole", "overhead electrification mast", "traction power portal mast"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.0005, "max_area_frac": 0.35,
                "verify": ["a photo of a catenary mast pole", "a photo of overhead electrification pole"]
            }
        ]
    },
    "road": {
        "id": "road",
        "name": "Road & Highway",
        "description": "Linear surface earthworks, embankment subgrade, asphalt/concrete pavement courses, curbs, and barriers.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "subgrade", "name": "Earthwork & Subgrade", "classes": ["subgrade_earthwork"], "required_for_complete": ["subgrade_earthwork"]},
            {"stage": 2, "id": "base", "name": "Granular Base Course", "classes": ["base_course"], "required_for_complete": ["base_course"]},
            {"stage": 3, "id": "pavement", "name": "Paved Surface Course", "classes": ["paved_surface"], "required_for_complete": ["paved_surface"]},
            {"stage": 4, "id": "appurtenances", "name": "Curbs & Crash Barriers", "classes": ["curb_barrier"], "required_for_complete": ["curb_barrier"]}
        ],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Road Ch."
        },
        "taxonomy": [
            {
                "name": "subgrade_earthwork", "group": "subgrade", "ifc": "IfcEarthworkCut", "metric": "area",
                "color": "#AC8E68",
                "prompts": ["compacted soil subgrade", "road embankment fill", "graded dirt subgrade", "excavated road cutting"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.95,
                "verify": ["a photo of compacted road subgrade", "a photo of dirt roadbed"]
            },
            {
                "name": "base_course", "group": "base", "ifc": "IfcCourse", "metric": "area",
                "color": "#8E8E93",
                "prompts": ["granular sub-base gravel", "wet mix macadam layer", "crushed stone road base course"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of gravel sub-base", "a photo of crushed stone road base"]
            },
            {
                "name": "paved_surface", "group": "pavement", "ifc": "IfcCourse", "metric": "area",
                "color": "#34C759",
                "prompts": ["asphalt wearing course", "paved asphalt road surface", "blacktop road pavement", "concrete highway surface"],
                "box_threshold": 0.14, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.95,
                "verify": ["a photo of paved asphalt road", "a photo of road surface pavement"]
            },
            {
                "name": "curb_barrier", "group": "barriers", "ifc": "IfcKerb", "metric": "count",
                "color": "#64D2FF",
                "prompts": ["concrete road curb", "w-beam guardrail crash barrier", "concrete median barrier", "drainage kerbstone"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.40,
                "verify": ["a photo of a concrete road curb", "a photo of road guardrail"]
            }
        ]
    },
    "bridge": {
        "id": "bridge",
        "name": "Bridge & Flyover",
        "description": "Concrete piers, abutments, precast girders, and bridge deck slabs.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "piers", "name": "Pier Substructure", "classes": ["bridge_pier"], "required_for_complete": ["bridge_pier"]},
            {"stage": 2, "id": "caps", "name": "Pier Cap Crosshead", "classes": ["pier_cap"], "required_for_complete": ["pier_cap"]},
            {"stage": 3, "id": "girders", "name": "Girder Superstructure", "classes": ["bridge_girder"], "required_for_complete": ["bridge_girder"]},
            {"stage": 4, "id": "deck", "name": "Deck Slab & Plinth", "classes": ["bridge_deck"], "required_for_complete": ["bridge_deck"]}
        ],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Bridge Span"
        },
        "taxonomy": [
            {
                "name": "bridge_pier", "group": "piers", "ifc": "IfcColumn", "metric": "count",
                "color": "#FF3B30",
                "prompts": ["bridge pier column", "concrete bridge pier", "bridge abutment wall", "viaduct pillar"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.60,
                "verify": ["a photo of a bridge pier column", "a photo of a concrete bridge pillar"]
            },
            {
                "name": "pier_cap", "group": "pier_caps", "ifc": "IfcBeam", "metric": "count",
                "color": "#FF9500",
                "prompts": ["bridge pier cap", "pier hammerhead", "beam seat pier cap"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.45,
                "verify": ["a photo of a bridge pier cap", "a photo of a hammerhead pier cap"]
            },
            {
                "name": "bridge_girder", "group": "girders", "ifc": "IfcBeam", "metric": "count",
                "color": "#BF5AF2",
                "prompts": ["bridge girder beam", "precast concrete girder", "steel truss girder span"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.002, "max_area_frac": 0.70,
                "verify": ["a photo of a bridge girder beam", "a photo of a bridge span girder"]
            },
            {
                "name": "bridge_deck", "group": "deck", "ifc": "IfcSlab", "metric": "area",
                "color": "#0A84FF",
                "prompts": ["bridge deck slab", "concrete bridge road deck", "viaduct deck slab"],
                "box_threshold": 0.14, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of a bridge deck slab", "a photo of a bridge road deck"]
            }
        ]
    },
    "general": {
        "id": "general",
        "name": "General Site / Infrastructure",
        "description": "Multi-purpose site monitoring with generalized spatial grouping.",
        "tracking_mode": "floor",
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Site Sector"
        },
        "taxonomy": [
            {
                "name": "structure", "group": "structures", "ifc": "IfcBuildingElement", "metric": "count",
                "color": "#0A84FF",
                "prompts": ["concrete structure", "construction element", "building framework"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.85,
                "verify": ["a photo of a concrete structure", "a photo of construction"]
            },
            {
                "name": "earthwork", "group": "earthworks", "ifc": "IfcEarthworkCut", "metric": "area",
                "color": "#AC8E68",
                "prompts": ["excavated site ground", "earthwork excavation site", "graded soil land"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of excavated ground", "a photo of earthwork site"]
            }
        ]
    }
}


def get_profile(site_type: str) -> dict:
    """Return the profile dictionary for a given site type, defaulting to building."""
    key = str(site_type or "").strip().lower()
    if key == "metro_rail":
        key = "metro"
    return SITE_PROFILES.get(key, SITE_PROFILES["building"])


def autofill_config(site_type: str) -> dict:
    """Return complete autofill configuration dictionary for a given site type."""
    prof = get_profile(site_type)
    res = {
        "site_type": prof["id"],
        "site_type_name": prof["name"],
        "tracking_mode": prof.get("tracking_mode", "floor"),
        "geo_clustering": dict(prof["geo_clustering"]),
        "taxonomy": list(prof["taxonomy"]),
    }
    if "stages" in prof:
        res["stages"] = list(prof["stages"])
    if "macro_milestones" in prof:
        res["macro_milestones"] = list(prof["macro_milestones"])
    return res
