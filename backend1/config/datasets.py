from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

CadenceKind = Literal["static", "annual", "monthly", "multi_day", "daily", "hourly", "forecast"]
AggMethod = Literal["mean", "max", "min", "sum", "mode"]
DomainKind = Literal["optical_sar", "terrain_land_water", "soil_veg", "weather_hydro", "custom"]


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    domain: DomainKind
    cadence_kind: CadenceKind | None = None
    cadence_label: str | None = None
    agg_method: AggMethod = "mean"
    target_h3_res: int = 12
    # Coarse grids (e.g., ERA5/GPM/SMAP/MODIS/forecasts) can keep a parent H3 key
    # for efficient storage before joining onto H3 res-12 feature tables.
    storage_parent_h3_res: int | None = None
    enabled: bool = True


DATASET_REGISTRY: dict[str, DatasetSpec] = {
    "sentinel_2_l2a": DatasetSpec("sentinel_2_l2a", "optical_sar", None, None, "mean", 12, 12),
    "sentinel_1_rtc": DatasetSpec("sentinel_1_rtc", "optical_sar", None, None, "mean", 12, 12),
    "landsat_c2_l2": DatasetSpec("landsat_c2_l2", "optical_sar", None, None, "mean", 12, 12),
    "gpm_imerg": DatasetSpec("gpm_imerg", "weather_hydro", None, None, "sum", 12, 8),
    "cop_dem_glo30": DatasetSpec("cop_dem_glo30", "terrain_land_water", None, None, "mean", 12, 12),
    "esa_worldcover": DatasetSpec("esa_worldcover", "terrain_land_water", None, None, "mode", 12, 12),
    "jrc_surface_water": DatasetSpec("jrc_surface_water", "terrain_land_water", None, None, "max", 12, 10),
    "era5_land": DatasetSpec("era5_land", "weather_hydro", None, None, "mean", 12, 8),
    "soilgrids_v2": DatasetSpec("soilgrids_v2", "soil_veg", None, None, "mean", 12, 12),
    "smap_l4_sm": DatasetSpec("smap_l4_sm", "soil_veg", None, None, "mean", 12, 8),
    "modis_et": DatasetSpec("modis_et", "soil_veg", None, None, "mean", 12, 9),
    "modis_lai_fpar": DatasetSpec("modis_lai_fpar", "soil_veg", None, None, "mean", 12, 9),
    "weather_forecast": DatasetSpec("weather_forecast", "weather_hydro", None, None, "mean", 12, 8),
}


def get_dataset_spec(name: str) -> DatasetSpec:
    if name not in DATASET_REGISTRY:
        raise KeyError(f"Unknown dataset '{name}'. Registered: {sorted(DATASET_REGISTRY)}")
    return DATASET_REGISTRY[name]


def register_dataset(spec: DatasetSpec, *, overwrite: bool = False) -> DatasetSpec:
    if spec.name in DATASET_REGISTRY and not overwrite:
        raise ValueError(f"Dataset '{spec.name}' already exists; pass overwrite=True to replace.")
    DATASET_REGISTRY[spec.name] = spec
    return spec


def list_datasets(*, enabled_only: bool = True) -> list[DatasetSpec]:
    specs = DATASET_REGISTRY.values()
    return [s for s in specs if s.enabled] if enabled_only else list(specs)
