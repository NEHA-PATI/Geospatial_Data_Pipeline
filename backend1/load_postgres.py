from datetime import datetime
import glob
import json
import logging
import os
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
load_dotenv(Path(__file__).with_name(".env"))
import psycopg2

from backend1.extract_raw import AOI_BBOX
from validate import validate_and_clean_records

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger(__name__)

# Read DB settings from environment variables with sensible local defaults
DB_CONFIG = {
    "host": os.getenv("PGHOST", "localhost"),
    "port": int(os.getenv("PGPORT", "5432")),
    "dbname": os.getenv("PGDATABASE", "geo_warehouse"),
    "user": os.getenv("PGUSER", "postgres"),
    "password": os.getenv("PGPASSWORD", "postgres123"),
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS dim_h3_cell (
    h3_cell_id TEXT PRIMARY KEY,
    h3_cell_int BIGINT NOT NULL,
    h3_res INT NOT NULL,
    aoi_name TEXT NOT NULL,
    centroid_lat DOUBLE PRECISION NOT NULL,
    centroid_lon DOUBLE PRECISION NOT NULL,
    elevation_m DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key INT PRIMARY KEY,
    obs_date DATE NOT NULL UNIQUE,
    year INT NOT NULL,
    month INT NOT NULL,
    day_of_month INT NOT NULL,
    day_of_week TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_geo_observations (
    obs_id TEXT PRIMARY KEY,
    h3_cell_id TEXT NOT NULL REFERENCES dim_h3_cell(h3_cell_id),
    date_key INT NOT NULL REFERENCES dim_date(date_key),
    obs_timestamp TIMESTAMP NOT NULL,
    precipitation_mm DOUBLE PRECISION NOT NULL,
    soil_moisture_0_1cm DOUBLE PRECISION NOT NULL,
    quality_flag TEXT NOT NULL
);
"""


def find_latest_raw_file(raw_dir: Path = Path("data/raw")) -> Path:
    """Find the most recently extracted raw JSON file in data/raw/."""
    files = sorted(glob.glob(str(raw_dir / "geo_aoi_obs_*.json")))
    if not files:
        raise FileNotFoundError("No raw JSON files found in data/raw/. Run extract.py first.")
    return Path(files[-1])


def load_star_schema(records: list[dict[str, Any]], db_config: dict[str, Any] = DB_CONFIG) -> dict[str, int]:
    """Create star-schema tables (if needed) and upsert/load dimension & fact rows."""
    conn = psycopg2.connect(**db_config)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)

                dim_cells_seen: set[str] = set()
                dim_dates_seen: set[int] = set()
                fact_rows_inserted = 0

                for row in records:
                    h3_cell = row["h3_cell"]
                    dt = datetime.fromisoformat(str(row["obs_timestamp"]))
                    obs_date = dt.date()
                    date_key = int(obs_date.strftime("%Y%m%d"))

                    # 1. Upsert dim_h3_cell
                    if h3_cell not in dim_cells_seen:
                        cur.execute(
                            """
                            INSERT INTO dim_h3_cell (
                                h3_cell_id, h3_cell_int, h3_res, aoi_name,
                                centroid_lat, centroid_lon, elevation_m
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (h3_cell_id) DO UPDATE SET
                                elevation_m = COALESCE(EXCLUDED.elevation_m, dim_h3_cell.elevation_m);
                            """,
                            (
                                h3_cell,
                                row["h3_cell_int"],
                                row["h3_res"],
                                row.get("aoi_name", AOI_BBOX["name"]),
                                row["latitude"],
                                row["longitude"],
                                row.get("elevation_m"),
                            ),
                        )
                        dim_cells_seen.add(h3_cell)

                    # 2. Upsert dim_date
                    if date_key not in dim_dates_seen:
                        cur.execute(
                            """
                            INSERT INTO dim_date (
                                date_key, obs_date, year, month, day_of_month, day_of_week
                            )
                            VALUES (%s, %s, %s, %s, %s, %s)
                            ON CONFLICT (date_key) DO NOTHING;
                            """,
                            (
                                date_key,
                                obs_date,
                                obs_date.year,
                                obs_date.month,
                                obs_date.day,
                                obs_date.strftime("%A"),
                            ),
                        )
                        dim_dates_seen.add(date_key)

                    # 3. Upsert fact_geo_observations
                    cur.execute(
                        """
                        INSERT INTO fact_geo_observations (
                            obs_id, h3_cell_id, date_key, obs_timestamp,
                            precipitation_mm, soil_moisture_0_1cm, quality_flag
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (obs_id) DO UPDATE SET
                            precipitation_mm = EXCLUDED.precipitation_mm,
                            soil_moisture_0_1cm = EXCLUDED.soil_moisture_0_1cm,
                            quality_flag = EXCLUDED.quality_flag;
                        """,
                        (
                            row["observation_id"],
                            h3_cell,
                            date_key,
                            dt,
                            row["precipitation_mm"],
                            row["soil_moisture_0_1cm"],
                            row["quality_flag"],
                        ),
                    )
                    fact_rows_inserted += 1

        load_summary = {
            "cleaned_input_rows": len(records),
            "dim_h3_cell_rows": len(dim_cells_seen),
            "dim_date_rows": len(dim_dates_seen),
            "fact_geo_observations_upserted": fact_rows_inserted,
        }
        logger.info("PostgreSQL load reconciliation: %s", load_summary)
        return load_summary
    finally:
        conn.close()


def run_load() -> None:
    latest_file = find_latest_raw_file()
    logger.info("Reading raw file: %s", latest_file)
    with latest_file.open("r", encoding="utf-8") as f:
        bundle = json.load(f)

    raw_records = bundle.get("records", [])
    bbox = bundle.get("aoi_bbox", AOI_BBOX)
    cleaned_records, val_stats = validate_and_clean_records(raw_records, bbox, h3_res=9)
    load_star_schema(cleaned_records)
    logger.info("Validation stats: %s", val_stats)


if __name__ == "__main__":
    run_load()