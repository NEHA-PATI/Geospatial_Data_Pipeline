from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    domain: str
    cadence: str
    agg_method: str
    target_h3_res: int = 12


# Registry showing how we structure 13+ geospatial datasets cleanly for scale
DATASET_REGISTRY: dict[str, DatasetSpec] = {
    "cop_dem_glo30": DatasetSpec("cop_dem_glo30", "terrain", "static", "mean"),
    "gpm_imerg": DatasetSpec("gpm_imerg", "hydrology_weather", "daily", "sum"),
    "smap_l4_sm": DatasetSpec("smap_l4_sm", "soil_moisture", "daily", "mean"),
    "era5_land": DatasetSpec("era5_land", "hydrology_weather", "hourly_daily", "mean"),
    "weather_forecast": DatasetSpec("weather_forecast", "hydrology_weather", "forecast", "mean"),
    "soilgrids_v2": DatasetSpec("soilgrids_v2", "soil", "static", "mean"),
    "esa_worldcover": DatasetSpec("esa_worldcover", "land_cover", "annual", "mode"),
    "jrc_surface_water": DatasetSpec("jrc_surface_water", "water", "monthly_annual", "max"),
    "modis_et": DatasetSpec("modis_et", "vegetation_water", "8d", "mean"),
    "modis_lai_fpar": DatasetSpec("modis_lai_fpar", "vegetation_water", "4d_8d", "mean"),
    "sentinel_2_l2a": DatasetSpec("sentinel_2_l2a", "optical_imagery", "5d", "mean"),
    "sentinel_1_rtc": DatasetSpec("sentinel_1_rtc", "sar_imagery", "6d_12d", "mean"),
    "landsat_c2_l2": DatasetSpec("landsat_c2_l2", "optical_imagery", "8d_16d", "mean"),
}

# Small AOI bounding box: [min_lat, max_lat, min_lon, max_lon]
AOI_BBOX = {
    "name": "aoi_watershed_pilot",
    "min_lat": 20.15,
    "max_lat": 20.35,
    "min_lon": 85.75,
    "max_lon": 85.95,
}

WEATHER_SOIL_URL = "https://api.open-meteo.com/v1/forecast"
ELEVATION_URL = "https://api.open-elevation.com/api/v1/lookup"


def build_grid_points(min_lat: float, max_lat: float, min_lon: float, max_lon: float, steps: int = 3) -> list[tuple[float, float]]:
    """Build an evenly spaced grid of (lat, lon) points inside the AOI."""
    lats = [round(min_lat + (max_lat - min_lat) * i / max(steps - 1, 1), 4) for i in range(steps)]
    lons = [round(min_lon + (max_lon - min_lon) * j / max(steps - 1, 1), 4) for j in range(steps)]
    return [(lat, lon) for lat in lats for lon in lons]


def fetch_elevation_map(points: list[tuple[float, float]]) -> dict[tuple[float, float], float | None]:
    """Fetch elevation (m) per point; fall back gracefully to None if external elevation API times out."""
    locations = [{"latitude": lat, "longitude": lon} for lat, lon in points]
    elev_by_pt: dict[tuple[float, float], float | None] = {pt: None for pt in points}
    try:
        resp = requests.post(ELEVATION_URL, json={"locations": locations}, timeout=15)
        resp.raise_for_status()
        for row in resp.json().get("results", []):
            pt = (round(float(row["latitude"]), 4), round(float(row["longitude"]), 4))
            elev_by_pt[pt] = row.get("elevation")
    except requests.RequestException as exc:
        logger.warning("Elevation lookup skipped/fallback due to network error: %s", exc)
    return elev_by_pt


def extract_aoi_observations(points: list[tuple[float, float]]) -> list[dict]:
    """Extract hourly precipitation, soil moisture (0-1cm), and elevation for AOI grid points."""
    params = {
        "latitude": ",".join(str(p[0]) for p in points),
        "longitude": ",".join(str(p[1]) for p in points),
        "hourly": "precipitation,soil_moisture_0_to_1cm",
        "past_days": 1,
        "forecast_days": 1,
        "timezone": "UTC",
    }
    logger.info("Fetching AOI precipitation & soil moisture from Open-Meteo for %d points...", len(points))
    resp = requests.get(WEATHER_SOIL_URL, params=params, timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    locations = payload if isinstance(payload, list) else [payload]

    elev_map = fetch_elevation_map(points)
    extracted_at = datetime.now(timezone.utc).isoformat()
    records: list[dict] = []

    for loc_idx, loc in enumerate(locations):
        lat = round(float(loc["latitude"]), 4)
        lon = round(float(loc["longitude"]), 4)
        elev_m = loc.get("elevation") if loc.get("elevation") is not None else elev_map.get((lat, lon))

        hourly = loc.get("hourly", {})
        times = hourly.get("time", [])
        precips = hourly.get("precipitation", [])
        soil_moistures = hourly.get("soil_moisture_0_to_1cm", [])

        for t_idx, ts in enumerate(times):
            records.append(
                {
                    "observation_id": f"obs_{loc_idx}_{t_idx}_{ts}",
                    "aoi_name": AOI_BBOX["name"],
                    "latitude": lat,
                    "longitude": lon,
                    "obs_timestamp": ts,
                    "precipitation_mm": precips[t_idx] if t_idx < len(precips) else None,
                    "soil_moisture_0_1cm": soil_moistures[t_idx] if t_idx < len(soil_moistures) else None,
                    "elevation_m": elev_m,
                    "extracted_at_utc": extracted_at,
                }
            )

    return records


def save_raw_json(records: list[dict], raw_dir: Path = Path("data/raw")) -> Path:
    """Save raw records to a timestamped JSON file in data/raw/."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = raw_dir / f"geo_aoi_obs_{stamp}.json"

    bundle = {
        "extracted_at_utc": datetime.now(timezone.utc).isoformat(),
        "aoi_bbox": AOI_BBOX,
        "registry_datasets_planned": list(DATASET_REGISTRY.keys()),
        "record_count": len(records),
        "records": records,
    }
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2)
    return out_path


def run_extract() -> Path:
    grid = build_grid_points(
        AOI_BBOX["min_lat"],
        AOI_BBOX["max_lat"],
        AOI_BBOX["min_lon"],
        AOI_BBOX["max_lon"],
        steps=3,
    )
    records = extract_aoi_observations(grid)
    out_file = save_raw_json(records)
    logger.info("Extracted and saved %d raw AOI records to %s", len(records), out_file)
    return out_file


if __name__ == "__main__":
    run_extract()