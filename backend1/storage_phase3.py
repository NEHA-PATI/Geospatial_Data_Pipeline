from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DDL_SQL = """
CREATE TABLE IF NOT EXISTS raw_slice_audit (
    run_id TEXT NOT NULL,
    aoi_id TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    status TEXT NOT NULL,
    record_count INTEGER NOT NULL DEFAULT 0,
    output_path TEXT NOT NULL,
    logged_at_utc TEXT NOT NULL,
    PRIMARY KEY (run_id, dataset_name, start_date, end_date)
);

CREATE TABLE IF NOT EXISTS db_retry_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    slice_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    error_reason TEXT NOT NULL,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    next_retry_at_utc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING',
    UNIQUE (run_id, dataset_name, slice_key)
);

CREATE TABLE IF NOT EXISTS bronze_observations (
    observation_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    obs_timestamp TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    h3_res_12 BIGINT,
    metric_name TEXT,
    metric_value REAL,
    source_uri TEXT,
    ingested_at_utc TEXT NOT NULL
);
"""


def _connect_sqlite(db_path: Path = Path("data/audit/pipeline_audit.db")) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(DDL_SQL)
    return conn


def _try_connect_postgres():
    if not os.getenv("PGHOST"):
        return None
    try:
        import psycopg  # type: ignore

        return psycopg.connect(
            host=os.getenv("PGHOST", "localhost"),
            port=int(os.getenv("PGPORT", "5432")),
            dbname=os.getenv("PGDATABASE", "geo_warehouse"),
            user=os.getenv("PGUSER", "postgres"),
            password=os.getenv("PGPASSWORD", ""),
        )
    except Exception:
        return None


def ingest_manifest(manifest_path: Path) -> dict[str, int]:
    rows: list[dict[str, Any]] = json.loads(manifest_path.read_text(encoding="utf-8"))
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    pg_conn = _try_connect_postgres()
    sqlite_conn = _connect_sqlite()

    counts = {"audit_upserted": 0, "observations_upserted": 0, "retried_queued": 0}

    try:
        for r in rows:
            raw_status = r["status"]
            record_count = int(r.get("record_count", 0))
            status = "EMPTY" if (raw_status == "FETCHED" and record_count == 0) else raw_status

            slice_key = f"{r['start_date']}_{r['end_date']}"
            sqlite_conn.execute(
                """
                INSERT INTO raw_slice_audit
                (run_id, aoi_id, dataset_name, start_date, end_date, status, record_count, output_path, logged_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, dataset_name, start_date, end_date) DO UPDATE SET
                    status = excluded.status,
                    record_count = excluded.record_count,
                    output_path = excluded.output_path,
                    logged_at_utc = excluded.logged_at_utc
                """,
                (
                    r["run_id"],
                    r["aoi_id"],
                    r["dataset_name"],
                    r["start_date"],
                    r["end_date"],
                    status,
                    record_count,
                    r["output_path"],
                    now_iso,
                ),
            )
            counts["audit_upserted"] += 1

            out_file = Path(r["output_path"])
            if not out_file.exists():
                continue

            doc = json.loads(out_file.read_text(encoding="utf-8"))
            obs_list = doc.get("items") or doc.get("observations") or []

            for obs in obs_list:
                obs_id = obs.get("observation_id") or obs.get("item_id")
                if not obs_id:
                    continue
                sqlite_conn.execute(
                    """
                    INSERT INTO bronze_observations
                    (observation_id, run_id, dataset_name, obs_timestamp, latitude, longitude, h3_res_12, metric_name, metric_value, source_uri, ingested_at_utc)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(observation_id) DO UPDATE SET
                        metric_value = excluded.metric_value,
                        source_uri = excluded.source_uri,
                        ingested_at_utc = excluded.ingested_at_utc
                    """,
                    (
                        str(obs_id),
                        r["run_id"],
                        str(obs.get("dataset_name") or r["dataset_name"]),
                        str(obs.get("obs_timestamp") or r["start_date"]),
                        obs.get("latitude", obs.get("item_centroid_lat")),
                        obs.get("longitude", obs.get("item_centroid_lon")),
                        obs.get("h3_res_12", obs.get("item_centroid_h3_12")),
                        obs.get("metric_name", "eo_cloud_cover_pct"),
                        obs.get("metric_value", obs.get("eo_cloud_cover_pct")),
                        obs.get("source_uri"),
                        now_iso,
                    ),
                )
                counts["observations_upserted"] += 1

            if status == "FAILED" and doc.get("error"):
                next_retry = (now_dt + timedelta(minutes=5)).isoformat()
                sqlite_conn.execute(
                    """
                    INSERT INTO db_retry_queue
                    (run_id, dataset_name, slice_key, payload_json, error_reason, attempt_count, next_retry_at_utc, status)
                    VALUES (?, ?, ?, ?, ?, 1, ?, 'PENDING')
                    ON CONFLICT(run_id, dataset_name, slice_key) DO UPDATE SET
                        error_reason = excluded.error_reason,
                        attempt_count = db_retry_queue.attempt_count + 1,
                        next_retry_at_utc = excluded.next_retry_at_utc,
                        status = 'PENDING'
                    """,
                    (
                        r["run_id"],
                        r["dataset_name"],
                        slice_key,
                        json.dumps(r),
                        str(doc["error"]),
                        next_retry,
                    ),
                )
                counts["retried_queued"] += 1

        sqlite_conn.commit()

        if pg_conn is not None and rows:
            run_id = rows[0]["run_id"]
            with pg_conn:
                with pg_conn.cursor() as cur:
                    cur.execute(
                        """
                        CREATE TABLE IF NOT EXISTS bronze_observations (
                            observation_id TEXT PRIMARY KEY,
                            run_id TEXT NOT NULL,
                            dataset_name TEXT NOT NULL,
                            obs_timestamp TEXT NOT NULL,
                            latitude DOUBLE PRECISION,
                            longitude DOUBLE PRECISION,
                            h3_res_12 BIGINT,
                            metric_name TEXT,
                            metric_value DOUBLE PRECISION,
                            source_uri TEXT,
                            ingested_at_utc TEXT NOT NULL
                        )
                        """
                    )
                    obs_rows = sqlite_conn.execute(
                        """
                        SELECT observation_id, run_id, dataset_name, obs_timestamp,
                               latitude, longitude, h3_res_12, metric_name, metric_value,
                               source_uri, ingested_at_utc
                        FROM bronze_observations
                        WHERE run_id = ?
                        """,
                        (run_id,),
                    ).fetchall()
                    for obs_row in obs_rows:
                        cur.execute(
                            """
                            INSERT INTO bronze_observations VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                            ON CONFLICT (observation_id) DO UPDATE SET
                                metric_value = EXCLUDED.metric_value,
                                source_uri = EXCLUDED.source_uri,
                                ingested_at_utc = EXCLUDED.ingested_at_utc
                            """,
                            obs_row,
                        )
    finally:
        sqlite_conn.close()
        if pg_conn is not None:
            pg_conn.close()

    return counts


if __name__ == "__main__":
    manifests = sorted(Path("data/raw/_metadata").rglob("manifest_*.json"))
    if not manifests:
        raise SystemExit("No manifest_*.json found under data/raw/_metadata/")
    latest = manifests[-1]
    print(f"Ingesting {latest} ->", ingest_manifest(latest))