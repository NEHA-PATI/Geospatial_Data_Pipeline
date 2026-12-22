from __future__ import annotations

import json
import os
import urllib.request
import math
from pathlib import Path
from typing import Any

from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


class JRCSurfaceWaterAdapter:
    """Discovers a configured JRC GeoTIFF/COG source without downloading it."""

    def fetch_slice(self, spec: DatasetSpec, aoi: AOIBoundary, window: TimeWindow,
                    out_dir: Path, run_id: str) -> dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}.json"
        template = os.getenv("JRC_SURFACE_WATER_COG_URL_TEMPLATE", "").strip() or (
            "https://storage.googleapis.com/global-surface-water/occurrence/"
            "occurrence_{tile}_v1_5_2024.tif"
        )
        min_lon, min_lat, max_lon, max_lat = aoi.bbox
        lon0, lon1 = math.floor(min_lon / 10) * 10, math.floor(max_lon / 10) * 10
        lat0, lat1 = math.floor(min_lat / 10) * 10, math.floor(max_lat / 10) * 10
        urls = []
        for lon in range(lon0, lon1 + 1, 10):
            for lat in range(lat0, lat1 + 1, 10):
                tile = f"{abs(lon):02d}{'E' if lon >= 0 else 'W'}_{abs(lat):02d}{'N' if lat >= 0 else 'S'}"
                urls.append(template.format(tile=tile, start=window.start_date.isoformat(), end=window.end_date.isoformat(), min_lon=min_lon, min_lat=min_lat, max_lon=max_lon, max_lat=max_lat))
        try:
            target.write_text(json.dumps({"run_id": run_id, "dataset": spec.name, "window": [window.start_date.isoformat(), window.end_date.isoformat()],
                "status": "CATALOGED", "source_uris": urls, "source_type": "geotiff_or_cog",
                "inspect_only": True, "observations": []}, indent=2), encoding="utf-8")
            return {"status": "CATALOGED", "output_path": str(target), "record_count": 0}
        except Exception as exc:
            target.write_text(json.dumps({"run_id": run_id, "dataset": spec.name, "status": "FAILED", "source_uris": urls, "error": str(exc), "observations": []}, indent=2), encoding="utf-8")
            return {"status": "FAILED", "output_path": str(target), "record_count": 0, "error": str(exc)}
