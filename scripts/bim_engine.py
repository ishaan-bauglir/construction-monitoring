"""Core BIM Extraction, Quantity Takeoff (QTO), and Dependency DAG Engine.

Parses Industry Foundation Classes (.ifc) models into lightweight, queryable spatial
indexes, 2D ground footprint polygons, 3D bounds, material quantities, and topological
dependency graphs for exterior drone construction monitoring.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

# Map of standard IFC classes to high-level civil engineering groups
IFC_CLASS_MAPPING = {
    "IfcFooting": {"group": "foundations", "label": "Footing", "stage_order": 1},
    "IfcPile": {"group": "foundations", "label": "Pile", "stage_order": 1},
    "IfcColumn": {"group": "columns", "label": "Column", "stage_order": 2},
    "IfcWall": {"group": "walls", "label": "Wall", "stage_order": 2},
    "IfcWallStandardCase": {"group": "walls", "label": "Wall", "stage_order": 2},
    "IfcBeam": {"group": "beams", "label": "Beam", "stage_order": 3},
    "IfcSlab": {"group": "slabs", "label": "Slab / Deck", "stage_order": 3},
    "IfcRoof": {"group": "roofs", "label": "Roof", "stage_order": 4},
    "IfcMember": {"group": "superstructure", "label": "Framing Member", "stage_order": 4},
    "IfcBuildingElementProxy": {"group": "general", "label": "Civil Element", "stage_order": 2},
    "IfcStair": {"group": "stairs", "label": "Stair", "stage_order": 2},
    "IfcWindow": {"group": "facade", "label": "Window", "stage_order": 4},
    "IfcDoor": {"group": "facade", "label": "Door", "stage_order": 4},
}


def parse_dms_tuple(val: tuple | list) -> Optional[float]:
    """Convert IFC DMS tuple (degrees, minutes, seconds, microsecond) to decimal degrees."""
    if not val or not isinstance(val, (list, tuple)) or len(val) < 3:
        return None
    try:
        deg = float(val[0])
        minutes = float(val[1])
        seconds = float(val[2])
        micro = float(val[3]) / 1_000_000.0 if len(val) > 3 else 0.0
        sign = -1.0 if deg < 0 else 1.0
        return sign * (abs(deg) + (minutes / 60.0) + ((seconds + micro) / 3600.0))
    except Exception:
        return None


class BIMEngine:
    """Extracts spatial metadata, 2D footprints, and quantities from an IFC model."""

    def __init__(self, ifc_path: Path):
        self.ifc_path = Path(ifc_path)
        if not self.ifc_path.is_file():
            raise FileNotFoundError(f"IFC file not found: {self.ifc_path}")
        self.file = None
        self._load_ifc()

    def _load_ifc(self):
        try:
            import ifcopenshell
            self.file = ifcopenshell.open(str(self.ifc_path))
        except ImportError:
            raise RuntimeError(
                "ifcopenshell is required for BIM parsing. Please ensure it is installed in .venv"
            )

    def extract_site_georeferencing(self) -> Dict[str, Any]:
        """Extract georeferencing metadata (EPSG, site origin Lat/Lon, true north rotation)."""
        geo_info = {
            "has_georeference": False,
            "origin_lat": None,
            "origin_lon": None,
            "elevation_m": 0.0,
            "true_north_deg": 0.0,
            "crs_name": None,
            "epsg_code": None,
            "unit_scale_to_meters": 1.0,
        }

        # Check unit scale (millimeter vs meter)
        for unit in self.file.by_type("IfcSIUnit"):
            if getattr(unit, "UnitType", None) == "LENGTHUNIT":
                prefix = getattr(unit, "Prefix", None)
                if prefix == "MILLI":
                    geo_info["unit_scale_to_meters"] = 0.001
                elif prefix is None:
                    geo_info["unit_scale_to_meters"] = 1.0

        # Check IfcSite RefLatitude / RefLongitude
        sites = self.file.by_type("IfcSite")
        if sites:
            site = sites[0]
            lat = parse_dms_tuple(getattr(site, "RefLatitude", None))
            lon = parse_dms_tuple(getattr(site, "RefLongitude", None))
            elev = getattr(site, "RefElevation", None)
            if lat is not None and lon is not None:
                geo_info["has_georeference"] = True
                geo_info["origin_lat"] = round(lat, 7)
                geo_info["origin_lon"] = round(lon, 7)
            if elev is not None:
                geo_info["elevation_m"] = float(elev) * geo_info["unit_scale_to_meters"]

        # Check IfcGeometricRepresentationContext for TrueNorth direction vector
        contexts = self.file.by_type("IfcGeometricRepresentationContext")
        for ctx in contexts:
            tn = getattr(ctx, "TrueNorth", None)
            if tn and hasattr(tn, "DirectionRatios"):
                ratios = tn.DirectionRatios
                if len(ratios) >= 2:
                    dx, dy = float(ratios[0]), float(ratios[1])
                    # Heading angle in degrees clockwise from North
                    deg = (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0
                    geo_info["true_north_deg"] = round(deg, 2)
                    break

        # Check IFC4 IfcMapConversion / IfcProjectedCRS
        try:
            map_convs = self.file.by_type("IfcMapConversion") if hasattr(self.file, "by_type") else []
        except (RuntimeError, Exception):
            map_convs = []
        if map_convs:
            mc = map_convs[0]
            geo_info["has_georeference"] = True
            geo_info["eastings"] = getattr(mc, "Eastings", None)
            geo_info["northings"] = getattr(mc, "Northings", None)
            geo_info["orthogonal_height"] = getattr(mc, "OrthogonalHeight", None)
            crs = getattr(mc, "TargetCRS", None)
            if crs:
                geo_info["crs_name"] = getattr(crs, "Name", None)

        return geo_info

    def extract_storeys(self) -> List[Dict[str, Any]]:
        """Extract spatial storeys / levels ordered from ground upward."""
        scale = self.extract_site_georeferencing()["unit_scale_to_meters"]
        storeys = []
        for s in self.file.by_type("IfcBuildingStorey"):
            elev = getattr(s, "Elevation", 0.0)
            elev_m = float(elev or 0.0) * scale
            storeys.append({
                "guid": s.GlobalId,
                "name": s.Name or "Unnamed Level",
                "elevation_m": round(elev_m, 3),
            })
        storeys.sort(key=lambda x: x["elevation_m"])
        return storeys

    def extract_elements(self) -> List[Dict[str, Any]]:
        """Extract all physical civil & structural elements with geometry, bounds, and quantities."""
        import ifcopenshell.geom
        import ifcopenshell.util.element

        scale = self.extract_site_georeferencing()["unit_scale_to_meters"]
        settings = ifcopenshell.geom.settings()
        settings.set(settings.USE_WORLD_COORDS, True)

        elements_out = []
        all_storeys = self.extract_storeys()
        storey_map = {s["guid"]: s for s in all_storeys}

        for ifc_class, class_meta in IFC_CLASS_MAPPING.items():
            elements = self.file.by_type(ifc_class)
            for el in elements:
                guid = el.GlobalId
                name = el.Name or f"{class_meta['label']} {guid[:6]}"
                
                # Determine parent storey
                parent_storey_name = "Site Level"
                parent_storey_elev = 0.0
                try:
                    contained_in = el.ContainedInStructure
                    if contained_in:
                        rel = contained_in[0]
                        parent = rel.RelatingStructure
                        if parent and parent.is_a("IfcBuildingStorey"):
                            parent_storey_name = parent.Name or parent_storey_name
                            parent_storey_elev = float(getattr(parent, "Elevation", 0.0) or 0.0) * scale
                except Exception:
                    pass

                # Extract quantities (Volume m³, Area m²)
                vol_m3 = 0.0
                area_m2 = 0.0
                try:
                    qtos = ifcopenshell.util.element.get_psets(el, qtos_only=True)
                    for qset in qtos.values():
                        for k, v in qset.items():
                            kl = k.lower()
                            if "volume" in kl and isinstance(v, (int, float)):
                                vol_m3 = max(vol_m3, float(v))
                            elif ("area" in kl or "footprint" in kl) and isinstance(v, (int, float)):
                                area_m2 = max(area_m2, float(v))
                except Exception:
                    pass

                # Extract 3D Geometry / Bounding Box & 2D Footprint Polygon
                bbox_3d = None
                footprint_polygon_2d = None
                mesh_vertices = []
                mesh_faces = []
                mesh_3d = None

                try:
                    shape = ifcopenshell.geom.create_shape(settings, el)
                    verts = shape.geometry.verts  # flat tuple (x, y, z, x, y, z...)
                    faces = shape.geometry.faces  # flat tuple (i1, i2, i3...)

                    if verts:
                        xs = [verts[i] * scale for i in range(0, len(verts), 3)]
                        ys = [verts[i + 1] * scale for i in range(0, len(verts), 3)]
                        zs = [verts[i + 2] * scale for i in range(0, len(verts), 3)]

                        min_x, max_x = min(xs), max(xs)
                        min_y, max_y = min(ys), max(ys)
                        min_z, max_z = min(zs), max(zs)

                        bbox_3d = [
                            round(min_x, 3), round(min_y, 3), round(min_z, 3),
                            round(max_x, 3), round(max_y, 3), round(max_z, 3)
                        ]

                        dx = max_x - min_x
                        dy = max_y - min_y
                        dz = max_z - min_z

                        # Approximated volume if not present in QTO
                        if vol_m3 <= 0.0 and dx > 0 and dy > 0 and dz > 0:
                            # Use bounding cuboid with shape factor for specific classes
                            shape_factor = 0.785 if ifc_class == "IfcColumn" else 0.95
                            vol_m3 = dx * dy * dz * shape_factor

                        if area_m2 <= 0.0 and dx > 0 and dy > 0:
                            area_m2 = dx * dy

                        # Top-down 2D footprint bounding box polygon [clockwise: NW, NE, SE, SW]
                        footprint_polygon_2d = [
                            [round(min_x, 3), round(max_y, 3)],
                            [round(max_x, 3), round(max_y, 3)],
                            [round(max_x, 3), round(min_y, 3)],
                            [round(min_x, 3), round(min_y, 3)],
                        ]

                        # Keep simplified decimated vertices for quick references
                        step = max(1, len(xs) // 8)
                        sample_pts = [[round(xs[i], 3), round(ys[i], 3), round(zs[i], 3)] for i in range(0, len(xs), step)][:24]
                        mesh_vertices = sample_pts

                        # High-fidelity 3D WebGL mesh (exact vertices and triangular face indices)
                        if len(verts) >= 9 and len(faces) >= 3:
                            mesh_3d = {
                                "vertices": [round(verts[i] * scale, 3) for i in range(len(verts))],
                                "faces": list(faces),
                            }

                except Exception:
                    # Fallback if geometry engine cannot triangulate representation
                    pass

                # Robust fallback: Extract from IfcLocalPlacement coordinates if geometry mesh was absent
                if not bbox_3d or not footprint_polygon_2d:
                    cx, cy, cz = 0.0, 0.0, parent_storey_elev
                    try:
                        place = getattr(el, "ObjectPlacement", None)
                        if place and hasattr(place, "RelativePlacement"):
                            rel = place.RelativePlacement
                            if hasattr(rel, "Location") and hasattr(rel.Location, "Coordinates"):
                                coords = rel.Location.Coordinates
                                cx = float(coords[0]) * scale
                                cy = float(coords[1]) * scale
                                cz = float(coords[2]) * scale if len(coords) > 2 else cz
                    except Exception:
                        pass

                    if ifc_class in ("IfcFooting", "IfcPile"):
                        dx, dy, dz = 4.0, 4.0, 1.5
                    elif ifc_class == "IfcColumn":
                        dx, dy, dz = 2.0, 2.0, 8.0
                    elif ifc_class in ("IfcSlab", "IfcBeam"):
                        dx, dy, dz = 15.0, 4.0, 0.5
                    else:
                        dx, dy, dz = 4.0, 0.4, 3.0

                    min_x, max_x = cx - dx / 2.0, cx + dx / 2.0
                    min_y, max_y = cy - dy / 2.0, cy + dy / 2.0
                    min_z, max_z = cz, cz + dz

                    bbox_3d = [
                        round(min_x, 3), round(min_y, 3), round(min_z, 3),
                        round(max_x, 3), round(max_y, 3), round(max_z, 3)
                    ]
                    footprint_polygon_2d = [
                        [round(min_x, 3), round(max_y, 3)],
                        [round(max_x, 3), round(max_y, 3)],
                        [round(max_x, 3), round(min_y, 3)],
                        [round(min_x, 3), round(min_y, 3)],
                    ]
                    if vol_m3 <= 0.0:
                        vol_m3 = round(dx * dy * dz, 2)
                    if area_m2 <= 0.0:
                        area_m2 = round(dx * dy, 2)

                # Derive material details
                material_name = "Reinforced Concrete"
                try:
                    mat_info = ifcopenshell.util.element.get_material(el)
                    if mat_info and hasattr(mat_info, "Name"):
                        material_name = mat_info.Name
                except Exception:
                    pass

                elements_out.append({
                    "guid": guid,
                    "name": name,
                    "ifc_class": ifc_class,
                    "group": class_meta["group"],
                    "label": class_meta["label"],
                    "stage_order": class_meta["stage_order"],
                    "storey": parent_storey_name,
                    "elevation_m": round(parent_storey_elev, 2),
                    "material": material_name,
                    "quantities": {
                        "volume_m3": round(vol_m3, 3),
                        "area_m2": round(area_m2, 3),
                        "rebar_kg": round(vol_m3 * 80.0, 1),  # standard 80kg steel / m³ RCC
                    },
                    "bbox_3d": bbox_3d,
                    "footprint_polygon_2d": footprint_polygon_2d,
                    "mesh_sample": mesh_vertices,
                    "mesh_3d": mesh_3d,
                    "status": "NOT_STARTED",
                })

        return elements_out

    def build_structural_dependency_dag(self, elements: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Constructs a Directed Acyclic Graph (DAG) enforcing physical build order.
        
        Foundations (Stage 1) -> Columns/Walls (Stage 2) -> Slabs/Beams (Stage 3) -> Roof (Stage 4)
        """
        dag: Dict[str, List[str]] = {}  # element_guid -> list of parent_guids that must be completed first
        by_stage: Dict[int, List[str]] = {1: [], 2: [], 3: [], 4: []}

        for el in elements:
            guid = el["guid"]
            stage = el.get("stage_order", 2)
            by_stage.setdefault(stage, []).append(guid)
            dag[guid] = []

        # Connect Stage 2 (Columns/Walls) to Stage 1 (Foundations)
        # Spatial linking: connect column to the foundation closest in (X, Y)
        f_elements = [e for e in elements if e.get("stage_order") == 1 and e.get("bbox_3d")]
        for el in elements:
            if el.get("stage_order") == 2 and el.get("bbox_3d") and f_elements:
                cx = (el["bbox_3d"][0] + el["bbox_3d"][3]) / 2.0
                cy = (el["bbox_3d"][1] + el["bbox_3d"][4]) / 2.0
                # Find nearest foundation
                nearest_f = min(
                    f_elements,
                    key=lambda f: math.hypot(cx - (f["bbox_3d"][0] + f["bbox_3d"][3]) / 2.0,
                                             cy - (f["bbox_3d"][1] + f["bbox_3d"][4]) / 2.0)
                )
                dag[el["guid"]].append(nearest_f["guid"])

        # Connect Stage 3 (Slabs) to Stage 2 (Columns) on same storey
        c_elements = [e for e in elements if e.get("stage_order") == 2]
        c_guids = [e["guid"] for e in c_elements]
        for el in elements:
            if el.get("stage_order") == 3:
                # All columns on this level must be completed before slab casting
                el_storey = el.get("storey")
                same_storey_cols = [c["guid"] for c in c_elements if c.get("storey") == el_storey]
                dag[el["guid"]].extend(same_storey_cols if same_storey_cols else c_guids[:4])

        return {
            "stages": [
                {"id": 1, "name": "Earthwork & Foundations", "count": len(by_stage.get(1, []))},
                {"id": 2, "name": "Vertical Framing & Columns", "count": len(by_stage.get(2, []))},
                {"id": 3, "name": "Horizontal Slabs & Decks", "count": len(by_stage.get(3, []))},
                {"id": 4, "name": "Superstructure & Roofing", "count": len(by_stage.get(4, []))},
            ],
            "dependencies": dag,
        }

    def process_and_save(self, out_dir: Path) -> Dict[str, Any]:
        """Runs complete extraction and persists elements.json, hierarchy.json, and metadata."""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        geo = self.extract_site_georeferencing()
        elements = self.extract_elements()
        dag = self.build_structural_dependency_dag(elements)
        storeys = self.extract_storeys()

        total_vol = sum(e["quantities"]["volume_m3"] for e in elements)
        total_steel = sum(e["quantities"]["rebar_kg"] for e in elements) / 1000.0  # tonnes

        summary = {
            "source_ifc": self.ifc_path.name,
            "element_count": len(elements),
            "storeys": storeys,
            "georeference": geo,
            "totals": {
                "concrete_volume_m3": round(total_vol, 2),
                "rebar_tonnes": round(total_steel, 2),
                "foundations_count": sum(1 for e in elements if e["stage_order"] == 1),
                "columns_count": sum(1 for e in elements if e["stage_order"] == 2 and e["group"] == "columns"),
                "walls_count": sum(1 for e in elements if e["stage_order"] == 2 and e["group"] == "walls"),
                "slabs_count": sum(1 for e in elements if e["stage_order"] == 3),
            }
        }

        (out_dir / "elements.json").write_text(json.dumps(elements, indent=2), encoding="utf-8")
        (out_dir / "hierarchy.json").write_text(json.dumps(dag, indent=2), encoding="utf-8")
        (out_dir / "bim_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

        return summary


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Extract spatial index & quantities from IFC.")
    parser.add_argument("ifc_path", type=str, help="Path to .ifc model")
    parser.add_argument("--out", type=str, default="", help="Output directory")
    args = parser.parse_args()

    ifc_p = Path(args.ifc_path)
    out_p = Path(args.out) if args.out else ifc_p.parent / "bim_output"

    engine = BIMEngine(ifc_p)
    res = engine.process_and_save(out_p)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
