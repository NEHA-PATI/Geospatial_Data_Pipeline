from __future__ import annotations

import json
from typing import Any

import h3

from config.location import AOIBoundary


def _ring_to_latlng(ring: list[list[float]]) -> list[tuple[float, float]]:
    pts = [(float(lat), float(lon)) for lon, lat in ring]
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def aoi_to_h3_cells(aoi: AOIBoundary, res: int = 12, max_cells: int = 250_000) -> dict[str, Any]:
    """Compute H3 cells inside AOI with safe fallback so large districts never hang."""
    geom = aoi.geometry
    geom_type = geom.get("type")
    coords = geom.get("coordinates") or []
    cells_hex: set[str] = set()
    mode = "polygon_to_cells"

    try:
        polys: list[h3.LatLngPoly] = []
        if geom_type == "Polygon" and coords:
            outer = _ring_to_latlng(coords[0])
            holes = [_ring_to_latlng(r) for r in coords[1:] if len(_ring_to_latlng(r)) >= 3]
            if len(outer) >= 3:
                polys.append(h3.LatLngPoly(outer, *holes))
        elif geom_type == "MultiPolygon":
            for poly_coords in coords:
                if not poly_coords:
                    continue
                outer = _ring_to_latlng(poly_coords[0])
                holes = [_ring_to_latlng(r) for r in poly_coords[1:] if len(_ring_to_latlng(r)) >= 3]
                if len(outer) >= 3:
                    polys.append(h3.LatLngPoly(outer, *holes))

        for poly in polys:
            cells_hex.update(h3.polygon_to_cells(poly, res))
            if len(cells_hex) > max_cells:
                mode = "capped_bbox_parent_res8"
                cells_hex.clear()
                break
    except Exception:
        mode = "fallback_centroid"

    min_lon, min_lat, max_lon, max_lat = aoi.bbox
    centroid_hex = h3.latlng_to_cell((min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0, res)

    if mode == "capped_bbox_parent_res8":
        parent_res = min(res, 8)
        corners = [
            (min_lat, min_lon),
            (min_lat, max_lon),
            (max_lat, max_lon),
            (max_lat, min_lon),
            ((min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0),
        ]
        parent_cells = sorted({h3.latlng_to_cell(lat, lon, parent_res) for lat, lon in corners})
        return {
            "res": res,
            "mode": mode,
            "centroid_h3_int": int(centroid_hex, 16),
            "cell_count": 0,
            "parent_res": parent_res,
            "parent_cells_hex": parent_cells,
            "cells_int": [],
        }

    if not cells_hex:
        cells_hex.add(centroid_hex)

    cells_int = sorted(int(c, 16) for c in cells_hex)
    return {
        "res": res,
        "mode": mode,
        "centroid_h3_int": int(centroid_hex, 16),
        "cell_count": len(cells_int),
        "parent_res": None,
        "parent_cells_hex": [],
        "cells_int": cells_int,
    }


def main() -> None:
    from cli import prompt_location

    aoi = prompt_location()
    info = aoi_to_h3_cells(aoi, res=12)
    print(f"\nAOI: {aoi.area.normalized_id()} | bbox={aoi.bbox}")
    print(json.dumps({k: v for k, v in info.items() if k != "cells_int"}, indent=2))


if __name__ == "__main__":
    main()