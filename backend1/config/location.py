from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from shapely.geometry import Point, mapping, shape
    from shapely.ops import unary_union
    from shapely.prepared import prep

    HAS_SHAPELY = True
except ImportError:  # pragma: no cover
    HAS_SHAPELY = False


@dataclass(frozen=True)
class AdminArea:
    state: str
    district: str
    block: str | None = None
    aoi_id: str | None = None

    def normalized_id(self) -> str:
        if self.aoi_id:
            return self.aoi_id
        parts = [self.state, self.district] + ([self.block] if self.block else [])
        return "_".join(p.strip().lower().replace(" ", "_") for p in parts)


@dataclass
class AOIBoundary:
    area: AdminArea
    geometry: dict[str, Any]
    bbox: tuple[float, float, float, float]  # (min_lon, min_lat, max_lon, max_lat)

    def contains_point(self, lat: float, lon: float) -> bool:
        min_lon, min_lat, max_lon, max_lat = self.bbox
        if not (min_lon <= lon <= max_lon and min_lat <= lat <= max_lat):
            return False
        if HAS_SHAPELY:
            geom = prep(shape(self.geometry))
            return geom.contains(Point(lon, lat))
        return True


def _extract_coords(geom: dict[str, Any]) -> list[tuple[float, float]]:
    geom_type = geom.get("type")
    coords = geom.get("coordinates")
    points: list[tuple[float, float]] = []

    if geom_type == "Polygon":
        for ring in coords or []:
            for lon, lat in ring:
                points.append((float(lon), float(lat)))
    elif geom_type == "MultiPolygon":
        for poly in coords or []:
            for ring in poly:
                for lon, lat in ring:
                    points.append((float(lon), float(lat)))
    else:
        raise ValueError(f"Unsupported GeoJSON geometry type: {geom_type}")

    if not points:
        raise ValueError("GeoJSON geometry contains no coordinates.")
    return points


def compute_bbox(geometry: dict[str, Any]) -> tuple[float, float, float, float]:
    pts = _extract_coords(geometry)
    lons = [p[0] for p in pts]
    lats = [p[1] for p in pts]
    return (min(lons), min(lats), max(lons), max(lats))


def _geometry_from_geojson_obj(raw: dict[str, Any]) -> dict[str, Any]:
    obj_type = raw.get("type")
    if obj_type == "FeatureCollection":
        features = raw.get("features") or []
        geometries = [f["geometry"] for f in features if isinstance(f, dict) and f.get("geometry")]
        if not geometries:
            raise ValueError("GeoJSON FeatureCollection has no valid feature geometries.")
        if len(geometries) == 1:
            geometry = geometries[0]
        elif HAS_SHAPELY:
            shapes = [shape(g).buffer(0) for g in geometries]
            merged = unary_union(shapes)
            geometry = mapping(merged)
        else:
            raise ValueError("Multiple features in FeatureCollection require shapely to union.")
    elif obj_type == "Feature":
        geometry = raw["geometry"]
    else:
        geometry = raw

    if HAS_SHAPELY:
        geom_obj = shape(geometry)
        if not geom_obj.is_valid:
            raise ValueError("AOI GeoJSON geometry is invalid.")

    return geometry


def load_geojson_aoi(path: str | Path, area: AdminArea) -> AOIBoundary:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    geometry = _geometry_from_geojson_obj(raw)
    return AOIBoundary(area=area, geometry=geometry, bbox=compute_bbox(geometry))


def boundary_from_geojson_text(geojson_text: str, area: AdminArea) -> AOIBoundary:
    raw = json.loads(geojson_text)
    geometry = _geometry_from_geojson_obj(raw)
    return AOIBoundary(area=area, geometry=geometry, bbox=compute_bbox(geometry))


def boundary_from_coord_pairs(coords_text: str, area: AdminArea) -> AOIBoundary:
    """Parse lines or semicolons of 'lon,lat' pairs into a closed GeoJSON Polygon."""
    ring: list[list[float]] = []
    tokens = [t.strip() for t in coords_text.replace(";", "\n").splitlines() if t.strip()]
    for token in tokens:
        cleaned = token.strip("[]() ")
        parts = [p.strip() for p in cleaned.split(",")]
        if len(parts) != 2:
            raise ValueError(f"Invalid coordinate pair '{token}'. Expected 'lon,lat'.")
        lon, lat = float(parts[0]), float(parts[1])
        ring.append([lon, lat])

    if len(ring) < 3:
        raise ValueError("Provide at least 3 coordinate pairs to form a polygon.")
    if ring[0] != ring[-1]:
        ring.append(ring[0])

    geometry = {"type": "Polygon", "coordinates": [ring]}
    if HAS_SHAPELY:
        geom_obj = shape(geometry)
        if not geom_obj.is_valid:
            raise ValueError("Constructed polygon is invalid.")

    return AOIBoundary(area=area, geometry=geometry, bbox=compute_bbox(geometry))