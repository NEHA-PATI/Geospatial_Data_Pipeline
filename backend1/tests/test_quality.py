from validate import validate_and_clean_records

TEST_BBOX = {
    "min_lat": 20.15,
    "max_lat": 20.35,
    "min_lon": 85.75,
    "max_lon": 85.95,
}


def make_valid_row(**overrides):
    base = {
        "observation_id": "obs_0_0_2026-12-14T00:00",
        "aoi_name": "aoi_watershed_pilot",
        "latitude": 20.25,
        "longitude": 85.85,
        "obs_timestamp": "2026-12-14T00:00",
        "precipitation_mm": 1.2,
        "soil_moisture_0_1cm": 0.28,
        "elevation_m": 45.0,
    }
    base.update(overrides)
    return base


def test_valid_row_enriches_h3_and_reconciles():
    cleaned, stats = validate_and_clean_records([make_valid_row()], TEST_BBOX, h3_res=9)
    assert stats["input_rows"] == 1
    assert stats["output_rows"] == 1
    assert len(cleaned[0]["h3_cell"]) > 0
    assert isinstance(cleaned[0]["h3_cell_int"], int)
    assert cleaned[0]["quality_flag"] == "VALID"


def test_rejects_outside_aoi_and_invalid_coordinates():
    rows = [
        make_valid_row(observation_id="ok_1"),
        make_valid_row(observation_id="outside_1", latitude=28.61, longitude=77.20),
        make_valid_row(observation_id="bad_lat", latitude=135.0, longitude=85.85),
    ]
    cleaned, stats = validate_and_clean_records(rows, TEST_BBOX, h3_res=9)
    assert stats["input_rows"] == 3
    assert stats["output_rows"] == 1
    assert stats["dropped_invalid_coords_or_aoi"] == 2


def test_rejects_nulls_and_invalid_physical_metrics():
    rows = [
        make_valid_row(observation_id="null_precip", precipitation_mm=None),
        make_valid_row(observation_id="neg_precip", precipitation_mm=-5.0),
        make_valid_row(observation_id="bad_soil", soil_moisture_0_1cm=1.75),
        make_valid_row(observation_id="good_row", obs_timestamp="2026-12-14T01:00"),
    ]
    cleaned, stats = validate_and_clean_records(rows, TEST_BBOX, h3_res=9)
    assert stats["output_rows"] == 1
    assert stats["dropped_null_or_missing"] == 1
    assert stats["dropped_invalid_metric_values"] == 2


def test_deduplicates_same_h3_cell_and_timestamp():
    row_a = make_valid_row(observation_id="id_1")
    row_b = make_valid_row(observation_id="id_2")  # Same lat/lon -> same H3 cell & same timestamp
    cleaned, stats = validate_and_clean_records([row_a, row_b], TEST_BBOX, h3_res=9)
    assert stats["input_rows"] == 2
    assert stats["output_rows"] == 1
    assert stats["dropped_duplicate_rows"] == 1