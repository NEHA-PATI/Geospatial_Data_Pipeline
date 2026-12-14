import logging
from typing import Any
import h3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)


def validate_and_clean_records(
    records: list[dict[str, Any]],
    bbox: dict[str, float],
    h3_res: int = 9,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """
    Validate spatial coordinates, AOI bounding box, nulls, duplicates, and domain metrics.
    Computes H3 cell index and returns (cleaned_records, row_reconciliation_stats).
    """
    stats = {
        "input_rows": len(records),
        "dropped_null_or_missing": 0,
        "dropped_invalid_coords_or_aoi": 0,
        "dropped_invalid_metric_values": 0,
        "dropped_duplicate_rows": 0,
        "output_rows": 0,
    }

    seen_keys: set[tuple[str, str]] = set()
    cleaned_rows: list[dict[str, Any]] = []

    for row in records:
        obs_id = row.get("observation_id")
        obs_ts = row.get("obs_timestamp")
        lat = row.get("latitude")
        lon = row.get("longitude")
        precip = row.get("precipitation_mm")
        soil_moist = row.get("soil_moisture_0_1cm")

        # 1. Null / blank primary or required field check
        if (
            obs_id is None
            or str(obs_id).strip() == ""
            or obs_ts is None
            or str(obs_ts).strip() == ""
            or lat is None
            or lon is None
            or precip is None
            or soil_moist is None
        ):
            stats["dropped_null_or_missing"] += 1
            continue

        # Convert numeric values safely
        try:
            lat_f = float(lat)
            lon_f = float(lon)
            precip_f = float(precip)
            soil_f = float(soil_moist)
            elev_f = float(row["elevation_m"]) if row.get("elevation_m") is not None else None
        except (TypeError, ValueError):
            stats["dropped_invalid_metric_values"] += 1
            continue

        # 2. Coordinate bounds (-90..90, -180..180) and AOI bounding-box check
        valid_world = (-90.0 <= lat_f <= 90.0) and (-180.0 <= lon_f <= 180.0)
        inside_aoi = (
            bbox["min_lat"] <= lat_f <= bbox["max_lat"]
            and bbox["min_lon"] <= lon_f <= bbox["max_lon"]
        )
        if not (valid_world and inside_aoi):
            stats["dropped_invalid_coords_or_aoi"] += 1
            continue

        # 3. Domain/physical sanity checks:
        #    - precipitation cannot be negative or -9999 sentinel
        #    - volumetric soil moisture stays in [0.0, 1.0]
        #    - if elevation is present, reject sentinels like -9999 or > 9000m
        bad_precip = precip_f < 0.0 or precip_f >= 5000.0
        bad_soil = not (0.0 <= soil_f <= 1.0)
        bad_elev = elev_f is not None and (elev_f <= -500.0 or elev_f >= 9000.0)
        if bad_precip or bad_soil or bad_elev:
            stats["dropped_invalid_metric_values"] += 1
            continue

        # 4. Compute H3 cell index and deduplicate on (h3_cell, obs_timestamp)
        h3_cell = h3.latlng_to_cell(lat_f, lon_f, h3_res)
        dedup_key = (h3_cell, str(obs_ts))
        if dedup_key in seen_keys:
            stats["dropped_duplicate_rows"] += 1
            continue
        seen_keys.add(dedup_key)

        new_row = dict(row)
        new_row["latitude"] = lat_f
        new_row["longitude"] = lon_f
        new_row["precipitation_mm"] = precip_f
        new_row["soil_moisture_0_1cm"] = soil_f
        new_row["elevation_m"] = elev_f
        new_row["h3_cell"] = h3_cell
        new_row["h3_cell_int"] = int(h3_cell, 16)
        new_row["h3_res"] = h3_res
        new_row["quality_flag"] = "VALID"
        cleaned_rows.append(new_row)

    stats["output_rows"] = len(cleaned_rows)
    logger.info("Row-count reconciliation: %s", stats)
    return cleaned_rows, stats