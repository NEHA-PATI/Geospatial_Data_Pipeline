from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from config.datasets import DATASET_REGISTRY, list_datasets
from config.location import (
    AdminArea,
    AOIBoundary,
    boundary_from_coord_pairs,
    boundary_from_geojson_text,
    compute_bbox,
    load_geojson_aoi,
)
from config.timeline import windows_for_dataset
from extract_raw import run_raw_fetch


def _prompt_choice(title: str, options: list[str], default_idx: int = 0) -> int:
    print(f"\n{title}")
    for i, opt in enumerate(options, start=1):
        marker = " (default)" if i - 1 == default_idx else ""
        print(f"  {i}. {opt}{marker}")
    raw = input("Select option number: ").strip()
    if not raw:
        return default_idx
    idx = int(raw) - 1
    if idx < 0 or idx >= len(options):
        raise ValueError("Invalid option number.")
    return idx


def _select_datasets() -> list[str]:
    all_specs = list_datasets(enabled_only=False)
    mode = _prompt_choice(
        "Dataset selection:",
        [
            f"All enabled datasets ({sum(1 for s in all_specs if s.enabled)})",
            "Pilot core set (sentinel_2_l2a, gpm_imerg, soilgrids_v2)",
            "Pick specific datasets by number (comma-separated)",
        ],
        default_idx=1,
    )
    if mode == 0:
        return [s.name for s in all_specs if s.enabled]
    if mode == 1:
        return ["sentinel_2_l2a", "gpm_imerg", "soilgrids_v2"]

    print("\nAvailable datasets:")
    for i, spec in enumerate(all_specs, start=1):
        print(f"  {i:2d}. {spec.name} [{spec.domain}, {spec.cadence_kind}]")
    raw = input("Enter numbers (e.g. 1,4,9): ").strip()
    indices = [int(x.strip()) - 1 for x in raw.split(",") if x.strip()]
    selected = [all_specs[i].name for i in indices if 0 <= i < len(all_specs)]
    if not selected:
        raise ValueError("No valid datasets selected.")
    return selected


def _read_multiline(prompt_msg: str) -> str:
    print(prompt_msg)
    print("(Paste text, then enter a blank line and press Enter to finish)")
    lines: list[str] = []
    while True:
        line = input()
        if line == "" and lines:
            break
        if line != "":
            lines.append(line)
    return "\n".join(lines)


def prompt_location() -> AOIBoundary:
    print("\n--- Manual Location Entry ---")
    state = input("State [Odisha]: ").strip() or "Odisha"
    district = input("District [Ganjam]: ").strip() or "Ganjam"
    block = input("Block / Taluk (optional, press Enter to skip): ").strip() or None
    aoi_id = input("Custom AOI ID (optional, press Enter for auto): ").strip() or None
    area = AdminArea(state=state, district=district, block=block, aoi_id=aoi_id)

    geom_mode = _prompt_choice(
        "AOI polygon / boundary source:",
        [
            "Paste full GeoJSON (Feature, FeatureCollection, or Polygon)",
            "Paste coordinate pairs (lon,lat per line)",
            "Load from a local .geojson file path",
            "Quick manual bounding box (min_lon,min_lat,max_lon,max_lat)",
        ],
        default_idx=0,
    )

    if geom_mode == 0:
        text = _read_multiline("Paste GeoJSON:")
        return boundary_from_geojson_text(text, area)
    if geom_mode == 1:
        text = _read_multiline("Paste lon,lat pairs:")
        return boundary_from_coord_pairs(text, area)
    if geom_mode == 2:
        path_str = input("Path to .geojson file: ").strip()
        return load_geojson_aoi(Path(path_str), area)

    bbox_raw = input("Enter min_lon,min_lat,max_lon,max_lat: ").strip()
    min_lon, min_lat, max_lon, max_lat = [float(x.strip()) for x in bbox_raw.split(",")]
    poly = {
        "type": "Polygon",
        "coordinates": [[
            [min_lon, min_lat],
            [max_lon, min_lat],
            [max_lon, max_lat],
            [min_lon, max_lat],
            [min_lon, min_lat],
        ]],
    }
    return AOIBoundary(area=area, geometry=poly, bbox=compute_bbox(poly))


def _prompt_timeline() -> tuple[date, date, int]:
    preset = _prompt_choice(
        "Time window preset:",
        [
            "Winter 2026 pilot (2026-10-10 to 2026-12-10)",
            "Last 30 days from today",
            "Custom YYYY-MM-DD start and end date",
        ],
        default_idx=0,
    )
    if preset == 0:
        start_d, end_d = date(2026, 10, 10), date(2026, 12, 10)
    elif preset == 1:
        end_d = date.today()
        start_d = end_d - timedelta(days=30)
    else:
        start_d = date.fromisoformat(input("Start date (YYYY-MM-DD): ").strip())
        end_d = date.fromisoformat(input("End date (YYYY-MM-DD): ").strip())

    step_idx = _prompt_choice(
        "Multi-day satellite step window:",
        ["1 day", "5 days (default)", "10 days"],
        default_idx=1,
    )
    step_days = [1, 5, 10][step_idx]
    return start_d, end_d, step_days


def main() -> None:
    print("=== Geospatial Pipeline CLI (Phase 1 & Raw Runner) ===")
    aoi = prompt_location()
    dataset_names = _select_datasets()
    start_d, end_d, step_days = _prompt_timeline()

    plan = {
        name: windows_for_dataset(DATASET_REGISTRY[name], start_d, end_d, default_step_days=step_days)
        for name in dataset_names
    }
    print(f"\nAOI: {aoi.area.normalized_id()} | bbox={aoi.bbox}")
    print("Planned slices:", {k: len(v) for k, v in plan.items()})

    action = _prompt_choice(
        "Next step:",
        [
            "Preview schedule only (no files written)",
            "Run raw fetcher & write partitioned slice files (data/raw/)",
        ],
        default_idx=1,
    )
    if action == 0:
        return

    records = run_raw_fetch(
        aoi,
        start_d,
        end_d,
        dataset_names,
        step_days=step_days,
    )
    status_counts: dict[str, int] = {}
    for r in records:
        status_counts[r.status] = status_counts.get(r.status, 0) + 1
    print(f"Done. Wrote {len(records)} slices under data/raw/dataset=.../ | statuses={status_counts}")

if __name__ == "__main__":
    main()
