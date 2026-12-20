from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


@dataclass
class CDSJobRecord:
    run_id: str
    dataset_name: str
    aoi_id: str
    start_date: str
    end_date: str
    area_nwse: list[float]
    cds_api_url: str
    job_state: str
    submitted_at_utc: str
    artifact_path: str | None = None
    note: str = ""


class CDSEra5AsyncAdapter:
    """
    Async/batch job descriptor for ERA5-Land via CDS.
    Intended for Airflow / Databricks Jobs / scheduled workers, not interactive CLI.
    """

    def submit_job_manifest(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]:
        api_url = os.getenv("CDS_API_URL", "https://cds.climate.copernicus.eu/api").rstrip("/")
        api_key = os.getenv("CDS_API_KEY", "").strip()
        if not api_key or api_key == "*":
            return {
                "status": "DEFERRED",
                "output_path": str(out_dir / f"{spec.name}_{window.label}_cds_job.json"),
                "record_count": 0,
                "error": "CDS_API_KEY missing or placeholder.",
            }

        min_lon, min_lat, max_lon, max_lat = aoi.bbox
        # CDS area order is [North, West, South, East]
        area_nwse = [max_lat, min_lon, min_lat, max_lon]

        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}_cds_job.json"
        record = CDSJobRecord(
            run_id=run_id,
            dataset_name=spec.name,
            aoi_id=aoi.area.normalized_id(),
            start_date=window.start_date.isoformat(),
            end_date=window.end_date.isoformat(),
            area_nwse=area_nwse,
            cds_api_url=api_url,
            job_state="READY_TO_SUBMIT",
            submitted_at_utc=datetime.now(timezone.utc).isoformat(),
            note="Wire cdsapi.Client(url=api_url, key=api_key).retrieve(...) inside worker/Airflow task.",
        )
        target.write_text(json.dumps(asdict(record), indent=2), encoding="utf-8")
        return {"status": "QUEUED_SPEC_WRITTEN", "output_path": str(target), "record_count": 0}