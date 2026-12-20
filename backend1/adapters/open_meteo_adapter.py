from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from adapters.base import NormalizedObservation, http_get_json, latlon_to_h3_int
from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


class OpenMeteoForecastAdapter:
    def fetch_slice(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]:
        base_url = os.getenv("OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast")
        archive_url = os.getenv("OPEN_METEO_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")

        min_lon, min_lat, max_lon, max_lat = aoi.bbox
        lat = round((min_lat + max_lat) / 2.0, 5)
        lon = round((min_lon + max_lon) / 2.0, 5)
        h3_cell = latlon_to_h3_int(lat, lon, spec.target_h3_res)

        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}.json"

        is_historical = window.end_date < (date.today() - timedelta(days=2))
        request_url = archive_url if is_historical else base_url
        params: dict[str, Any] = {
            "latitude": lat,
            "longitude": lon,
            "hourly": "temperature_2m,precipitation,relative_humidity_2m",
            "timezone": "UTC",
        }
        if is_historical:
            params["start_date"] = window.start_date.isoformat()
            params["end_date"] = window.end_date.isoformat()
        else:
            params["forecast_days"] = 7

        try:
            data = http_get_json(request_url, params=params)
            hourly = data.get("hourly") or {}
            times = hourly.get("time") or []
            temps = hourly.get("temperature_2m") or []
            precips = hourly.get("precipitation") or []

            observations: list[dict[str, Any]] = []
            for idx, ts in enumerate(times):
                if idx < len(temps) and temps[idx] is not None:
                    observations.append(
                        asdict(
                            NormalizedObservation(
                                observation_id=f"{run_id}:{spec.name}:{ts}:temp",
                                dataset_name=spec.name,
                                obs_timestamp=ts,
                                latitude=lat,
                                longitude=lon,
                                h3_res_12=h3_cell,
                                metric_name="temperature_2m_c",
                                metric_value=float(temps[idx]),
                                source_uri=request_url,
                            )
                        )
                    )
                if idx < len(precips) and precips[idx] is not None:
                    observations.append(
                        asdict(
                            NormalizedObservation(
                                observation_id=f"{run_id}:{spec.name}:{ts}:precip",
                                dataset_name=spec.name,
                                obs_timestamp=ts,
                                latitude=lat,
                                longitude=lon,
                                h3_res_12=h3_cell,
                                metric_name="precipitation_mm",
                                metric_value=float(precips[idx]),
                                source_uri=request_url,
                            )
                        )
                    )

            doc = {
                "run_id": run_id,
                "provider": "open_meteo_archive" if is_historical else "open_meteo_forecast",
                "observations": observations,
            }
            target.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            return {"status": "FETCHED", "output_path": str(target), "record_count": len(observations)}
        except Exception as exc:
            err_doc = {"run_id": run_id, "error": str(exc), "observations": []}
            target.write_text(json.dumps(err_doc, indent=2), encoding="utf-8")
            return {"status": "FAILED", "output_path": str(target), "record_count": 0, "error": str(exc)}