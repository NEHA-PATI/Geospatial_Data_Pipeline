from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from adapters.base import DatasetFetchAdapter, load_dotenv_if_present
from adapters.registry import get_adapter_for_dataset
from config.datasets import DATASET_REGISTRY
from config.location import AOIBoundary
from config.timeline import TimeWindow, windows_for_dataset


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def build_raw_slice_dir(
    base_raw_dir: Path,
    dataset_name: str,
    window: TimeWindow,
    aoi: AOIBoundary,
) -> Path:
    year = f"{window.start_date.year:04d}"
    month = f"{window.start_date.month:02d}"
    state = _slug(aoi.area.state)
    district = _slug(aoi.area.district)
    return (
        base_raw_dir
        / f"dataset={dataset_name}"
        / f"year={year}"
        / f"month={month}"
        / f"state={state}"
        / f"district={district}"
    )


@dataclass
class RawSliceRecord:
    run_id: str
    aoi_id: str
    dataset_name: str
    domain: str
    cadence_kind: str | None
    target_h3_res: int
    storage_parent_h3_res: int | None
    start_date: str
    end_date: str
    bbox: tuple[float, float, float, float]
    status: str
    record_count: int
    output_path: str
    fetched_at_utc: str


def run_raw_fetch(
    aoi: AOIBoundary,
    start_date: date,
    end_date: date,
    dataset_names: list[str],
    *,
    step_days: int = 8,
    base_raw_dir: Path = Path("data/raw"),
    adapter: DatasetFetchAdapter | None = None,
) -> list[RawSliceRecord]:
    load_dotenv_if_present()

    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    aoi_id = aoi.area.normalized_id()
    records: list[RawSliceRecord] = []

    meta_dir = (
        base_raw_dir
        / "_metadata"
        / f"state={_slug(aoi.area.state)}"
        / f"district={_slug(aoi.area.district)}"
    )
    meta_dir.mkdir(parents=True, exist_ok=True)
    (meta_dir / "aoi_boundary.geojson").write_text(
        json.dumps(
            {"type": "Feature", "properties": asdict(aoi.area), "geometry": aoi.geometry},
            indent=2,
        ),
        encoding="utf-8",
    )

    for name in dataset_names:
        spec = DATASET_REGISTRY[name]
        active_adapter = adapter or get_adapter_for_dataset(name)
        windows = windows_for_dataset(spec, start_date, end_date, default_step_days=step_days)

        for win in windows:
            ds_dir = build_raw_slice_dir(base_raw_dir, spec.name, win, aoi)
            res = active_adapter.fetch_slice(spec, aoi, win, ds_dir, run_id)
            records.append(
                RawSliceRecord(
                    run_id=run_id,
                    aoi_id=aoi_id,
                    dataset_name=spec.name,
                    domain=spec.domain,
                    cadence_kind=spec.cadence_kind,
                    target_h3_res=spec.target_h3_res,
                    storage_parent_h3_res=spec.storage_parent_h3_res,
                    start_date=win.start_date.isoformat(),
                    end_date=win.end_date.isoformat(),
                    bbox=aoi.bbox,
                    status=res["status"],
                    record_count=int(res.get("record_count", 0)),
                    output_path=res["output_path"],
                    fetched_at_utc=datetime.now(timezone.utc).isoformat(),
                )
            )

    manifest_path = meta_dir / f"manifest_{run_id}.json"
    manifest_path.write_text(json.dumps([asdict(r) for r in records], indent=2), encoding="utf-8")
    return records
