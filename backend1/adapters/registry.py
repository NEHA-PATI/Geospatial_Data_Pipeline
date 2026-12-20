# adapters/registry.py
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from adapters.base import DatasetFetchAdapter, load_dotenv_if_present
from adapters.open_meteo_adapter import OpenMeteoForecastAdapter
from adapters.jrc_surface_water_adapter import JRCSurfaceWaterAdapter
from adapters.soilgrids_adapter import SoilGridsWCSAdapter
from adapters.stac_adapter import STACSearchAdapter
from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


class DeferredAuthAdapter:
    """Writes a clear deferred manifest for credentialed/gated APIs until enabled."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def fetch_slice(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}.json"
        doc = {
            "run_id": run_id,
            "dataset": spec.name,
            "window": [window.start_date.isoformat(), window.end_date.isoformat()],
            "status": "DEFERRED",
            "reason": self.reason,
            "observations": [],
        }
        target.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        return {"status": "DEFERRED", "output_path": str(target), "record_count": 0}


def get_adapter_for_dataset(dataset_name: str) -> DatasetFetchAdapter:
    load_dotenv_if_present()
    cmr_enabled = os.getenv("NASA_CMR_ENABLED", "false").strip().lower() == "true"

    if dataset_name in {
        "sentinel_2_l2a", "sentinel_1_rtc", "landsat_c2_l2",
        "cop_dem_glo30", "esa_worldcover",
    }:
        return STACSearchAdapter()
    if dataset_name == "weather_forecast":
        return OpenMeteoForecastAdapter()
    if dataset_name == "soilgrids_v2":
        return SoilGridsWCSAdapter()
    if dataset_name == "jrc_surface_water":
        return JRCSurfaceWaterAdapter()
    if dataset_name == "era5_land":
        return DeferredAuthAdapter("CDS API async request/download workflow not yet enabled.")
    if dataset_name in {"gpm_imerg", "smap_l4_sm", "modis_et", "modis_lai_fpar"}:
        if not cmr_enabled:
            return DeferredAuthAdapter("NASA_CMR_ENABLED=false; enable Earthdata token + CMR client for granule fetch.")
        if not os.getenv("EARTHDATA_TOKEN", "").strip():
            return DeferredAuthAdapter("EARTHDATA_TOKEN is missing; configure an Earthdata bearer token.")
        return STACSearchAdapter()
    return DeferredAuthAdapter("Dedicated raster/COG adapter pending for Phase 2 extension.")
