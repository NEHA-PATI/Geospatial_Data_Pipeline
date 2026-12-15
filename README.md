# Geospatial_Data_Pipeline
Fuses 13+ satellite, climate, soil, terrain, and land cover datasets into an H3 resolution-12 spatio-temporal feature store on AWS using Python, PostGIS, PySpark, Airflow, Databricks, and Snowflake—powering hyper-local forecasts, predictions, and ranked suggestions for agriculture, hydrology, climate risk, and land planning.  


# Geospatial Data Engineering & Quality Pipeline (H3 + PostgreSQL + Databricks PySpark)

A modular batch geospatial data engineering pipeline built with **Python**, **H3 spatial indexing**, **PostgreSQL**, **pytest**, and **Databricks PySpark** (Bronze → Silver → Gold), designed with a pluggable multi-dataset registry for environmental, terrain, soil, and hydrology analytics.

## Architecture Flow

```text
AOI Source (Open-Meteo + Elevation Grid)
       │
       ▼
  extract.py  ──▶ Timestamped Raw JSON (data/raw/)
       │
       ▼
  validate.py + pytest (tests/test_quality.py)
   - Coordinate & AOI bounding-box checks
   - Null, duplicate & domain value checks
   - H3 cell indexing & row-count reconciliation
       │
       ├──▶ load_postgres.py + queries.sql
       │      PostgreSQL Star Schema (dim_h3_cell, dim_date, fact_geo_observations)
       │      Analytical SQL: JOIN, GROUP BY, LAG()
       │
       └──▶ Databricks PySpark Notebook (notebooks/medallion_h3_pipeline.py)
              Bronze (raw + metadata) ─▶ Silver (cleaned + H3) ─▶ Gold (daily H3 features + LAG)



Project Structure
extract.py — Extracts AOI grid observations and saves timestamped raw JSON with record counts.

validate.py — Validates spatial bounds, nulls, duplicates, and metric ranges; assigns H3 cells and logs row-count reconciliation.

tests/test_quality.py — pytest unit tests covering validation and deduplication rules.

load_postgres.py — Loads validated data into a PostgreSQL star schema (dim_h3_cell, dim_date, fact_geo_observations) using .env credentials.

queries.sql — Analytical SQL queries using JOIN, GROUP BY aggregations, and LAG().

notebooks/medallion_h3_pipeline.py — PySpark Bronze → Silver → Gold transformation notebook.

Setup & Run Steps
Create virtual environment & install dependencies

Bash
python -m venv .venv
# Windows: .venv\Scripts\activate | Mac/Linux: source .venv/bin/activate
pip install requests h3 pytest psycopg2-binary python-dotenv
Configure .env for PostgreSQL

Code snippet
PGHOST=localhost
PGPORT=5432
PGDATABASE=geo_warehouse
PGUSER=postgres
PGPASSWORD=your_password
Run tests, extract, and load to PostgreSQL

Bash
pytest -v
python extract.py
python load_postgres.py
psql -h localhost -U postgres -d geo_warehouse -f queries.sql


<img width="398" height="219" alt="Screenshot 2026-12-14 134422" src="https://github.com/user-attachments/assets/d74cdcdc-e4f9-46f6-8004-70aa001634f9" />

<img width="367" height="113" alt="Screenshot 2026-12-14 133715" src="https://github.com/user-attachments/assets/873e3bac-cbf8-43bd-92f1-3aa908bacd0a" />

<img width="305" height="109" alt="Screenshot 2026-12-14 131749" src="https://github.com/user-attachments/assets/eaa58f98-d9a1-4ce5-8dc6-7c9030bfca4e" />



