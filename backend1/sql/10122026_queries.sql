-- ============================================================================
-- 1. JOIN across Fact and Dimension tables:
--    Daily total precipitation & average soil moisture per H3 cell and date
-- ============================================================================
SELECT
    d.obs_date,
    c.h3_cell_id,
    c.aoi_name,
    c.elevation_m,
    ROUND(SUM(f.precipitation_mm)::numeric, 2) AS total_precip_mm,
    ROUND(AVG(f.soil_moisture_0_1cm)::numeric, 4) AS avg_soil_moisture
FROM fact_geo_observations AS f
JOIN dim_h3_cell AS c
    ON f.h3_cell_id = c.h3_cell_id
JOIN dim_date AS d
    ON f.date_key = d.date_key
GROUP BY
    d.obs_date,
    c.h3_cell_id,
    c.aoi_name,
    c.elevation_m
ORDER BY
    d.obs_date,
    c.h3_cell_id;


-- ============================================================================
-- 2. GROUP BY with aggregations (COUNT, AVG, MIN, MAX):
--    Summary of soil moisture and rainfall across each date in the AOI
-- ============================================================================
SELECT
    d.obs_date,
    d.day_of_week,
    COUNT(*) AS observation_count,
    COUNT(DISTINCT f.h3_cell_id) AS active_h3_cells,
    ROUND(MIN(f.soil_moisture_0_1cm)::numeric, 4) AS min_soil_moisture,
    ROUND(AVG(f.soil_moisture_0_1cm)::numeric, 4) AS avg_soil_moisture,
    ROUND(MAX(f.soil_moisture_0_1cm)::numeric, 4) AS max_soil_moisture,
    ROUND(SUM(f.precipitation_mm)::numeric, 2) AS total_precip_mm
FROM fact_geo_observations AS f
JOIN dim_date AS d
    ON f.date_key = d.date_key
GROUP BY
    d.obs_date,
    d.day_of_week
ORDER BY
    d.obs_date;


-- ============================================================================
-- 3. Window Function (LAG()):
--    Observation-to-observation change in soil moisture per H3 cell
-- ============================================================================
SELECT
    f.h3_cell_id,
    f.obs_timestamp,
    f.soil_moisture_0_1cm AS current_soil_moisture,
    LAG(f.soil_moisture_0_1cm) OVER (
        PARTITION BY f.h3_cell_id
        ORDER BY f.obs_timestamp
    ) AS prev_soil_moisture,
    ROUND(
        (
            f.soil_moisture_0_1cm - LAG(f.soil_moisture_0_1cm) OVER (
                PARTITION BY f.h3_cell_id
                ORDER BY f.obs_timestamp
            )
        )::numeric,
        4
    ) AS soil_moisture_delta
FROM fact_geo_observations AS f
ORDER BY
    f.h3_cell_id,
    f.obs_timestamp
LIMIT 30;