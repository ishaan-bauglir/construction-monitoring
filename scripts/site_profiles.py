"""Site Profiles & Configuration Registry (autofill defaults & taxonomy rules).

Defines configuration defaults, EXIF radius parameters (100m standard),
Grounding DINO natural language prompt taxonomy, and metrics for each
infrastructure domain (Building, Metro, Rail, Road, Bridge, General).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
CUSTOM_PROFILES_FILE = CONFIG_DIR / "custom_profiles.json"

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
    },
    "airport": {
        "id": "airport",
        "name": "Airport Runway & Airfield",
        "description": "Airfield earthworks, runway subgrade, asphalt/concrete tarmac, runway markings, and lighting systems.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "subgrade", "name": "Earthwork & Subgrade", "classes": ["airfield_subgrade"], "required_for_complete": ["airfield_subgrade"]},
            {"stage": 2, "id": "pavement", "name": "Runway Pavement & Tarmac", "classes": ["runway_pavement"], "required_for_complete": ["runway_pavement"]},
            {"stage": 3, "id": "markings", "name": "Threshold & Runway Markings", "classes": ["runway_markings"], "required_for_complete": ["runway_markings"]},
            {"stage": 4, "id": "lighting", "name": "Airfield Lighting & NAVAIDs", "classes": ["airfield_lighting"], "required_for_complete": ["airfield_lighting"]},
        ],
        "macro_milestones": [
            {
                "order": 1, "id": "subgrade", "name": "Earthwork & Subgrade",
                "subtitle": "Airfield Clearing & Compacted Subgrade", "closing_label": "Subgrade Prepped", "weight": 25,
                "micro_milestones": [
                    {"id": "airfield_clearing", "name": "Groundwork & Clearing Active", "type": "inception"},
                    {"id": "subgrade_finished", "name": "Compacted Airfield Subgrade Finished", "type": "finish_gate"}
                ]
            },
            {
                "order": 2, "id": "pavement", "name": "Runway Pavement",
                "subtitle": "Concrete / Asphalt Tarmac Course", "closing_label": "Runway Paved", "weight": 35,
                "micro_milestones": [
                    {"id": "paving_started", "name": "Runway Paving Commenced", "type": "inception"},
                    {"id": "paving_completed", "name": "Continuous Runway Tarmac Finished", "type": "finish_gate"}
                ]
            },
            {
                "order": 3, "id": "markings", "name": "Threshold & Markings",
                "subtitle": "Centerline, Threshold & Touchdown Markings", "closing_label": "Markings Painted", "weight": 20,
                "micro_milestones": [
                    {"id": "markings_started", "name": "Runway Striping Commenced", "type": "inception"},
                    {"id": "markings_finished", "name": "Airfield Markings & Threshold Painted", "type": "finish_gate"}
                ]
            },
            {
                "order": 4, "id": "lighting", "name": "Airfield Lighting",
                "subtitle": "Runway Edge Lights & Navigation Aids", "closing_label": "Airfield Operational", "weight": 20,
                "micro_milestones": [
                    {"id": "lighting_mounted", "name": "Edge Lighting Installed", "type": "inception"},
                    {"id": "airfield_ready", "name": "Airfield Commissioned", "type": "macro_gate"}
                ]
            }
        ],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 150,
            "naming_prefix": "Runway Ch."
        },
        "taxonomy": [
            {
                "name": "airfield_subgrade", "group": "subgrade", "ifc": "IfcEarthworkCut", "metric": "area",
                "color": "#AC8E68",
                "prompts": ["runway earthwork subgrade", "compacted airport airfield soil", "excavated runway ground", "airfield dirt leveling"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.95,
                "verify": ["a photo of compacted runway subgrade", "a photo of airport earthwork excavation"]
            },
            {
                "name": "runway_pavement", "group": "pavement", "ifc": "IfcCourse", "metric": "area",
                "color": "#8E8E93",
                "prompts": ["concrete runway pavement", "asphalt airfield taxiway", "airport tarmac surface", "paved runway strip"],
                "box_threshold": 0.13, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.95,
                "verify": ["a photo of airport runway pavement", "a photo of paved airport tarmac"]
            },
            {
                "name": "runway_markings", "group": "markings", "ifc": "IfcAnnotation", "metric": "count",
                "color": "#FFCC00",
                "prompts": ["runway centerline markings", "yellow taxiway guide lines", "runway threshold markings", "airfield pavement stripes"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.0005, "max_area_frac": 0.40,
                "verify": ["a photo of runway centerline markings", "a photo of airport runway threshold stripes"]
            },
            {
                "name": "airfield_lighting", "group": "lighting", "ifc": "IfcLightFixture", "metric": "count",
                "color": "#34C759",
                "prompts": ["runway edge lights", "taxiway edge lighting", "airfield navigation light mast", "pavement embedded runway light"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.0002, "max_area_frac": 0.25,
                "verify": ["a photo of runway edge lights", "a photo of airport airfield lighting"]
            }
        ]
    },
    "car": {
        "id": "car",
        "name": "Automotive Assembly Line",
        "description": "Discrete manufacturing assembly: chassis frame, engine & powertrain, body panels & doors, wheels & final inspection.",
        "tracking_mode": "stage",
        "stages": [
            {"stage": 1, "id": "chassis", "name": "Frame & Chassis", "classes": ["chassis_frame"], "required_for_complete": ["chassis_frame"]},
            {"stage": 2, "id": "powertrain", "name": "Engine & Powertrain", "classes": ["engine_motor"], "required_for_complete": ["engine_motor"]},
            {"stage": 3, "id": "body", "name": "Body Panels & Doors", "classes": ["body_panel"], "required_for_complete": ["body_panel"]},
            {"stage": 4, "id": "wheels", "name": "Wheels & Final Assembly", "classes": ["wheel_tire"], "required_for_complete": ["wheel_tire"]},
        ],
        "macro_milestones": [
            {
                "order": 1, "id": "chassis", "name": "Chassis & Frame",
                "subtitle": "Bare Vehicle Frame & Structural Subframe", "closing_label": "Chassis Positioned", "weight": 25,
                "micro_milestones": [
                    {"id": "chassis_placed", "name": "Chassis Frame Mounted", "type": "inception"},
                    {"id": "chassis_completed", "name": "Structural Subframe Prepped", "type": "finish_gate"}
                ]
            },
            {
                "order": 2, "id": "powertrain", "name": "Engine & Powertrain",
                "subtitle": "Engine Block, Transmission & Drivetrain", "closing_label": "Powertrain Installed", "weight": 25,
                "micro_milestones": [
                    {"id": "engine_docked", "name": "Engine & Motor Placed", "type": "inception"},
                    {"id": "drivetrain_mounted", "name": "Powertrain Fully Secured", "type": "finish_gate"}
                ]
            },
            {
                "order": 3, "id": "body", "name": "Body Panels & Doors",
                "subtitle": "Doors, Hood & Trunk Panels", "closing_label": "Body Assembly Complete", "weight": 25,
                "micro_milestones": [
                    {"id": "doors_fitted", "name": "Doors & Body Panels Fitted", "type": "inception"},
                    {"id": "body_enclosed", "name": "Cabin & Body Shell Sealed", "type": "finish_gate"}
                ]
            },
            {
                "order": 4, "id": "wheels", "name": "Wheels & Final Assembly",
                "subtitle": "Wheels & Tires Installation", "closing_label": "Final Assembly Finished", "weight": 25,
                "micro_milestones": [
                    {"id": "wheels_mounted", "name": "Wheels & Tires Mounted", "type": "inception"},
                    {"id": "assembly_complete", "name": "Final Assembly Ready", "type": "macro_gate"}
                ]
            }
        ],
        "geo_clustering": {
            "enabled": False,
            "radius_meters": 100,
            "naming_prefix": "Assembly Bay"
        },
        "taxonomy": [
            {
                "name": "chassis_frame", "group": "chassis", "ifc": "IfcMember", "metric": "count",
                "color": "#FF3B30",
                "prompts": ["car chassis frame", "bare vehicle chassis", "car body frame on assembly line", "automotive structural frame", "bare chassis skeleton"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.005, "max_area_frac": 0.90,
                "verify": ["a photo of a car chassis frame", "a photo of a bare car body frame"]
            },
            {
                "name": "engine_motor", "group": "powertrain", "ifc": "IfcEnergyConversionDevice", "metric": "count",
                "color": "#FF9500",
                "prompts": ["car engine", "vehicle engine block", "engine bay motor", "car transmission", "powertrain motor"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.002, "max_area_frac": 0.60,
                "verify": ["a photo of a car engine", "a photo of an automotive motor block"]
            },
            {
                "name": "body_panel", "group": "body", "ifc": "IfcCovering", "metric": "count",
                "color": "#34C759",
                "prompts": ["car door panel", "vehicle hood", "car trunk lid", "painted car body shell", "car quarter panel", "car fender"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.002, "max_area_frac": 0.85,
                "verify": ["a photo of car doors and body panels", "a photo of a car body shell"]
            },
            {
                "name": "wheel_tire", "group": "wheels", "ifc": "IfcDiscreteAccessory", "metric": "count",
                "color": "#0A84FF",
                "prompts": ["car wheel and tire", "vehicle wheel rim", "automotive tire on wheel hub", "car wheel"],
                "box_threshold": 0.12, "text_threshold": 0.10,
                "min_area_frac": 0.001, "max_area_frac": 0.40,
                "verify": ["a photo of a car wheel and tire", "a photo of an automotive wheel rim"]
            }
        ]
    },
    "custom": {
        "id": "custom",
        "name": "Custom Configurable Site",
        "description": "User-defined custom milestones and stage visual indicators.",
        "tracking_mode": "stage",
        "stages": [],
        "macro_milestones": [],
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Sector"
        },
        "taxonomy": []
    }
}


def build_config_from_user_stages(stages_list: list[dict], site_name: str = "Custom Site") -> dict:
    """Build complete taxonomy, stages, and macro milestones from user-defined stage inputs.
    
    Each item in stages_list can have:
      name: Stage label (e.g. 'Chassis & Frame')
      prompts: List of natural language detection prompts or comma-separated string
      color: Hex color string (optional)
      weight: Milestone weight percentage (optional)
    """
    import re
    PALETTE = ["#FF3B30", "#FF9500", "#FFCC00", "#34C759", "#0A84FF", "#BF5AF2", "#AC8E68", "#64D2FF"]
    tax_list = []
    stages_def = []
    macro_defs = []
    
    n_stages = max(1, len(stages_list))
    default_weight = round(100.0 / n_stages, 1)

    for idx, stg in enumerate(stages_list, 1):
        s_name = str(stg.get("name") or f"Stage {idx}").strip()
        slug = re.sub(r"[^a-z0-9]+", "_", s_name.lower()).strip("_") or f"stage_{idx}"
        
        # Parse prompts
        raw_prompts = stg.get("prompts") or []
        if isinstance(raw_prompts, str):
            prompts = [p.strip() for p in re.split(r"[,;]+", raw_prompts) if p.strip()]
        else:
            prompts = [str(p).strip() for p in raw_prompts if str(p).strip()]
        if not prompts:
            prompts = [s_name.lower()]

        color = stg.get("color") or PALETTE[(idx - 1) % len(PALETTE)]
        weight = float(stg.get("weight") or default_weight)

        tax_item = {
            "name": slug,
            "group": slug,
            "ifc": "IfcBuildingElement",
            "metric": "count",
            "color": color,
            "prompts": prompts,
            "box_threshold": 0.28,
            "text_threshold": 0.25,
            "min_area_frac": 0.0005,
            "max_area_frac": 0.90,
            "verify": [f"a photo of {prompts[0]}", f"a photo of {s_name.lower()}"]
        }
        tax_list.append(tax_item)

        stages_def.append({
            "stage": idx,
            "id": slug,
            "name": s_name,
            "classes": [slug],
            "required_for_complete": [slug]
        })

        macro_defs.append({
            "order": idx,
            "id": slug,
            "name": s_name,
            "subtitle": f"{s_name} Assembly & Construction",
            "closing_label": f"{s_name} Completed",
            "weight": weight,
            "micro_milestones": [
                {"id": f"{slug}_start", "name": f"{s_name} Active", "type": "inception"},
                {"id": f"{slug}_done", "name": f"{s_name} Finished", "type": "finish_gate" if idx < n_stages else "macro_gate"}
            ]
        })

    return {
        "id": "custom",
        "name": site_name,
        "tracking_mode": "stage",
        "stages": stages_def,
        "macro_milestones": macro_defs,
        "taxonomy": tax_list,
        "geo_clustering": {
            "enabled": True,
            "radius_meters": 100,
            "naming_prefix": "Sector"
        }
    }


def load_custom_profiles() -> dict:
    """Load user-defined project profiles saved to config/custom_profiles.json."""
    if not CUSTOM_PROFILES_FILE.is_file():
        return {}
    try:
        with open(CUSTOM_PROFILES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_custom_profile(profile_data: dict) -> dict:
    """Save a user-defined project type with custom milestones and detection prompts."""
    import re
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    custom = load_custom_profiles()

    name = str(profile_data.get("name") or "Custom Project Type").strip()
    p_id = str(profile_data.get("id") or "").strip().lower()
    if not p_id or p_id == "custom":
        p_id = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or f"custom_{int(time.time())}"

    stages_input = profile_data.get("stages_input")
    if stages_input and isinstance(stages_input, list) and len(stages_input) > 0:
        built = build_config_from_user_stages(stages_input, site_name=name)
        built["id"] = p_id
        built["name"] = name
        built["description"] = profile_data.get("description") or f"Custom profile for {name}"
        if profile_data.get("geo_clustering"):
            built["geo_clustering"] = profile_data["geo_clustering"]
        custom_entry = built
    else:
        custom_entry = {
            "id": p_id,
            "name": name,
            "description": profile_data.get("description") or f"Custom profile for {name}",
            "tracking_mode": profile_data.get("tracking_mode", "stage"),
            "geo_clustering": profile_data.get("geo_clustering") or {"enabled": True, "radius_meters": 100, "naming_prefix": "Sector"},
            "stages": profile_data.get("stages") or [],
            "macro_milestones": profile_data.get("macro_milestones") or [],
            "taxonomy": profile_data.get("taxonomy") or [],
        }

    custom[p_id] = custom_entry
    with open(CUSTOM_PROFILES_FILE, "w", encoding="utf-8") as f:
        json.dump(custom, f, indent=2, ensure_ascii=False)

    SITE_PROFILES[p_id] = custom_entry
    return custom_entry


def get_all_profiles() -> dict:
    """Return dictionary of all registered built-in and user-saved custom profiles."""
    profiles = dict(SITE_PROFILES)
    custom = load_custom_profiles()
    profiles.update(custom)
    return profiles


def get_profile(site_type: str, project_meta: dict | None = None) -> dict:
    """Return profile dictionary, respecting custom stages/milestones in project_meta if present."""
    if project_meta and isinstance(project_meta, dict):
        if project_meta.get("stages") or project_meta.get("macro_milestones") or project_meta.get("taxonomy"):
            base = dict(SITE_PROFILES.get("custom", {}))
            base["id"] = project_meta.get("site_type") or "custom"
            base["name"] = project_meta.get("site_type_name") or project_meta.get("name") or "Custom Project"
            base["tracking_mode"] = project_meta.get("tracking_mode") or "stage"
            if project_meta.get("stages"):
                base["stages"] = list(project_meta["stages"])
            if project_meta.get("macro_milestones"):
                base["macro_milestones"] = list(project_meta["macro_milestones"])
            if project_meta.get("taxonomy"):
                base["taxonomy"] = list(project_meta["taxonomy"])
            if project_meta.get("geo_clustering"):
                base["geo_clustering"] = dict(project_meta["geo_clustering"])
            return base

    all_prof = get_all_profiles()
    key = str(site_type or "").strip().lower()
    raw_key = str(site_type or "").strip()

    # User-defined custom profiles ALWAYS take absolute precedence!
    if raw_key in all_prof:
        return all_prof[raw_key]
    if key in all_prof:
        return all_prof[key]

    # Only fall back to standard built-in template aliases if not found in custom profiles
    if key in ("metro_rail", "metro_viaduct"):
        key = "metro"
    elif key in ("airport_runway", "airfield", "runway"):
        key = "airport"

    if key in all_prof:
        return all_prof[key]
    return all_prof.get("building", SITE_PROFILES["building"])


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
