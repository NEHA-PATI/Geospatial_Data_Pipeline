from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from adapters.base import http_get_json, http_post_json, latlon_to_h3_int
from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow

STAC_COLLECTION_MAP: dict[str, dict[str, str]] = {
    "planetary_computer": {
        "sentinel_2_l2a": "sentinel-2-l2a",
        "sentinel_1_rtc": "sentinel-1-rtc",
        "landsat_c2_l2": "landsat-c2-l2",
        "cop_dem_glo30": "cop-dem-glo-30",
        "esa_worldcover": "esa-worldcover",
    },
    "earth_search": {
        "sentinel_2_l2a": "sentinel-2-l2a",
        "sentinel_1_rtc": "sentinel-1-grd",
        "landsat_c2_l2": "landsat-c2-l2",
        "cop_dem_glo30": "cop-dem-glo-30",
        "esa_worldcover": "esa-worldcover",
    },
    "copernicus": {
        "sentinel_2_l2a": "SENTINEL-2",
        "sentinel_1_rtc": "SENTINEL-1",
    },
    "nasa_cmr": {
        # CMR collection short names used by the NASA CMR STAC endpoint.
        "gpm_imerg": "GPM_3IMERGDF",
        "smap_l4_sm": "SPL4SMGP",
        "modis_et": "MOD16A2GF",
        "modis_lai_fpar": "MCD15A3H",
    },
}

STAC_COLLECTION_CANDIDATES = {
    "sentinel_2_l2a": ["sentinel-2-l2a"],
    "sentinel_1_rtc": ["sentinel-1-rtc", "sentinel-1-grd"],
    "landsat_c2_l2": ["landsat-c2-l2", "landsat-c2-l1"],
}

NASA_COLLECTION_CANDIDATES = {
    "gpm_imerg": ["GPM_3IMERGHH", "GPM_3IMERGHHE", "GPM_3IMERGHHL", "GPM_3IMERGDF", "GPM_3IMERGDL", "GPM_3IMERGDE", "GPM_3IMERGM"],
}


@dataclass
class STACItemCatalogRecord:
    item_id: str
    dataset_name: str
    collection: str
    obs_timestamp: str
    item_bbox: list[float] | None
    item_centroid_lat: float | None
    item_centroid_lon: float | None
    item_centroid_h3_12: int | None
    eo_cloud_cover_pct: float | None
    asset_hrefs: dict[str, str]
    source_uri: str


def _bbox_centroid(bbox: list[float] | None, fallback_lat: float, fallback_lon: float) -> tuple[float, float]:
    if bbox and len(bbox) >= 4:
        min_lon, min_lat, max_lon, max_lat = bbox[:4]
        return (min_lat + max_lat) / 2.0, (min_lon + max_lon) / 2.0
    return fallback_lat, fallback_lon


def _cmr_bbox(value: Any) -> list[float] | None:
    """Convert CMR box text (south west north east) to STAC bbox order."""
    if isinstance(value, str):
        nums = [float(x) for x in value.replace(",", " ").split()]
        if len(nums) >= 4:
            south, west, north, east = nums[:4]
            return [west, south, east, north]
    if isinstance(value, (list, tuple)) and len(value) >= 4:
        return [float(x) for x in value[:4]]
    return None


def _resolve_stac_url(dataset_name: str | None = None) -> tuple[str, str]:
    provider = os.getenv("DEFAULT_STAC_PROVIDER", "planetary_computer").strip().lower()
    if dataset_name in {"gpm_imerg", "smap_l4_sm", "modis_et", "modis_lai_fpar"}:
        provider = "nasa_cmr"
    env_map = {
        "planetary_computer": "PLANETARY_COMPUTER_STAC_URL",
        "earth_search": "EARTH_SEARCH_STAC_URL",
        "copernicus": "COPERNICUS_STAC_URL",
        "nasa_cmr": "NASA_CMR_STAC_URL",
    }
    url = os.getenv(env_map.get(provider, "PLANETARY_COMPUTER_STAC_URL"), "").rstrip("/")
    if url.endswith("/search"):
        url = url[:-len("/search")].rstrip("/")
    if not url:
        url = "https://planetarycomputer.microsoft.com/api/stac/v1"
    # CMR exposes search beneath a provider catalog; the root /stac catalog
    # itself is not a searchable endpoint.
    if provider == "nasa_cmr" and not url.endswith("/ALL"):
        url = f"{url}/ALL"
    return provider, f"{url}/search"


class STACSearchAdapter:
    def fetch_slice(self, spec, aoi, window, out_dir, run_id):
        """Query the configured provider chain and merge successful catalogs."""
        if spec.name in {"gpm_imerg", "smap_l4_sm", "modis_et", "modis_lai_fpar"}:
            providers = ["nasa_cmr"]
        else:
            raw = os.getenv("STAC_PROVIDER_CHAIN", os.getenv("DEFAULT_STAC_PROVIDER", "planetary_computer"))
            providers = [p.strip().lower() for p in raw.split(",") if p.strip()]
        providers = list(dict.fromkeys(providers))
        original = os.environ.get("DEFAULT_STAC_PROVIDER")
        docs = []
        attempts = []
        try:
            for provider in providers:
                os.environ["DEFAULT_STAC_PROVIDER"] = provider
                try:
                    result = self._fetch_slice_provider(spec, aoi, window, out_dir, run_id)
                    path = Path(result["output_path"])
                    doc = json.loads(path.read_text(encoding="utf-8"))
                    count = len(doc.get("items") or [])
                    attempts.append({"provider": provider, "status": result.get("status"), "feature_count": count, "error": result.get("error")})
                    if count:
                        docs.append(doc)
                except Exception as exc:
                    count = 0
                    attempts.append({"provider": provider, "status": "FAILED", "feature_count": 0, "error": str(exc)})
                # A successful provider is sufficient by default. Continue
                # through the chain only when explicitly merging providers;
                # this avoids unnecessary STAC transactions and latency.
                merge_providers = os.getenv("STAC_MERGE_PROVIDERS", "false").lower() == "true"
                if count and not merge_providers:
                    break
        finally:
            if original is None:
                os.environ.pop("DEFAULT_STAC_PROVIDER", None)
            else:
                os.environ["DEFAULT_STAC_PROVIDER"] = original
        target = out_dir / f"{spec.name}_{window.label}.json"
        items = []
        seen_scenes: set[tuple[str, str]] = set()
        duplicate_count = 0
        for doc in docs:
            provider = doc.get("provider")
            for item in doc.get("items") or []:
                if spec.name == "sentinel_2_l2a":
                    item_id = str(item.get("item_id") or "")
                    tile_match = re.search(r"T\d{2}[A-Z]{3}", item_id)
                    tile = tile_match.group(0) if tile_match else item_id
                    scene_key = (str(item.get("obs_timestamp") or "")[:10], tile)
                else:
                    scene_key = (str(item.get("obs_timestamp") or "")[:10], str(item.get("item_id") or ""))
                if scene_key in seen_scenes:
                    duplicate_count += 1
                    continue
                seen_scenes.add(scene_key)
                item["provider"] = provider
                items.append(item)
        final = {
            "run_id": run_id, "record_type": "stac_item_catalog", "provider": "fallback_chain",
            "providers_attempted": attempts, "status": "COMPLETE" if docs else "FAILED",
            "feature_count": len(items), "duplicate_scene_count": duplicate_count,
            "items": items,
        }
        target.write_text(json.dumps(final, indent=2), encoding="utf-8")
        return {"status": "FETCHED" if docs else "FAILED", "output_path": str(target), "record_count": len(items), "error": None if docs else "All providers failed or returned no items"}

    def _fetch_slice_provider(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]:
        provider, search_url = _resolve_stac_url(spec.name)
        collection = STAC_COLLECTION_MAP.get(provider, {}).get(spec.name, spec.name.replace("_", "-"))
        min_lon, min_lat, max_lon, max_lat = aoi.bbox
        aoi_center_lat = (min_lat + max_lat) / 2.0
        aoi_center_lon = (min_lon + max_lon) / 2.0
        aoi_centroid_h3_12 = latlon_to_h3_int(aoi_center_lat, aoi_center_lon, spec.target_h3_res)

        collections = STAC_COLLECTION_CANDIDATES.get(spec.name, [collection])
        payload = {
            "collections": collections,
            "bbox": [min_lon, min_lat, max_lon, max_lat],
            # Smaller pages reduce truncated multi-megabyte JSON responses.
            "limit": int(os.getenv("STAC_PAGE_SIZE", "25")),
        }
        # Static products such as Copernicus DEM are not time-series data.
        # Applying the run window would incorrectly remove their catalog items.
        if spec.name not in {"cop_dem_glo30", "esa_worldcover", "soilgrids_v2"}:
            payload["datetime"] = f"{window.start_date.isoformat()}T00:00:00Z/{window.end_date.isoformat()}T23:59:59Z"

        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}.json"
        rejected_count = 0

        def valid_feature(feat: dict[str, Any]) -> bool:
            nonlocal rejected_count
            props = feat.get("properties") or {}
            item_id = str(feat.get("id") or "")
            if spec.name == "sentinel_2_l2a" and not item_id.startswith("S2"):
                rejected_count += 1
                return False
            dt = str(props.get("datetime") or "")
            if spec.name not in {"cop_dem_glo30", "esa_worldcover", "soilgrids_v2"}:
                if not (dt and window.start_date.isoformat() <= dt[:10] <= window.end_date.isoformat()):
                    rejected_count += 1
                    return False
            bbox = feat.get("bbox")
            if not (isinstance(bbox, list) and len(bbox) >= 4):
                rejected_count += 1
                return False
            if not (bbox[2] >= min_lon and bbox[0] <= max_lon and bbox[3] >= min_lat and bbox[1] <= max_lat):
                rejected_count += 1
                return False
            return True

        try:
            if provider == "nasa_cmr":
                # CMR's stable granule JSON search is used for NASA cataloging.
                # It returns metadata/links only; no science files are downloaded.
                cmr_url = os.getenv(
                    "NASA_CMR_GRANULES_URL",
                    "https://cmr.earthdata.nasa.gov/search/granules.json",
                )
                # CMR granule metadata search is public. Do not send an expired
                # bearer token here; authentication is only needed later when
                # opening protected asset URLs.
                features = []
                for candidate in NASA_COLLECTION_CANDIDATES.get(spec.name, [collection]):
                    cmr_params = {"short_name": candidate, "bounding_box": ",".join(str(x) for x in payload["bbox"]), "temporal": f"{window.start_date.isoformat()}T00:00:00Z,{window.end_date.isoformat()}T23:59:59Z", "page_size": 2000}
                    cmr = http_get_json(cmr_url, cmr_params)
                    for entry in (cmr.get("feed") or {}).get("entry") or []:
                        links = [x.get("href") for x in entry.get("links") or [] if x.get("href")]
                        boxes = entry.get("boxes")
                        features.append({"id": entry.get("id") or entry.get("producer_granule_id"), "bbox": _cmr_bbox(boxes[0] if isinstance(boxes, list) and boxes else boxes), "properties": {"datetime": entry.get("time_start") or entry.get("updated"), "collection": candidate}, "assets": {"data": {"href": links[0]}} if links else {}})
            else:
                # STAC `limit` is per page. Follow provider pagination so the
                # catalog is complete instead of silently stopping at 50.
                resp = http_post_json(search_url, payload)
                raw_features = list(resp.get("features") or [])
                features = [f for f in raw_features if valid_feature(f)]
                pages = 1
                def write_checkpoint(status: str) -> None:
                    checkpoint_items = []
                    for feat in features:
                        props = feat.get("properties") or {}
                        item_bbox = feat.get("bbox")
                        c_lat, c_lon = _bbox_centroid(item_bbox, aoi_center_lat, aoi_center_lon)
                        asset_hrefs = {k: v["href"] for k, v in (feat.get("assets") or {}).items() if isinstance(v, dict) and v.get("href")}
                        checkpoint_items.append({"item_id": str(feat.get("id", "unknown")), "dataset_name": spec.name, "collection": str(props.get("collection") or collection), "obs_timestamp": str(props.get("datetime") or f"{window.start_date.isoformat()}T00:00:00Z"), "item_bbox": item_bbox, "item_centroid_lat": c_lat, "item_centroid_lon": c_lon, "asset_hrefs": asset_hrefs, "source_uri": next(iter(asset_hrefs.values()), search_url)})
                    target.write_text(json.dumps({"run_id": run_id, "record_type": "stac_item_catalog", "provider": provider, "collection": collection, "aoi_bbox": list(aoi.bbox), "aoi_centroid_h3_12": aoi_centroid_h3_12, "status": status, "pages_fetched": pages, "feature_count": len(features), "items": checkpoint_items}, indent=2), encoding="utf-8")
                write_checkpoint("IN_PROGRESS")
                while pages < int(os.getenv("STAC_MAX_PAGES", "5")):
                    next_link = next(
                        (link for link in (resp.get("links") or [])
                         if link.get("rel") == "next" and link.get("href")),
                        None,
                    )
                    if not next_link:
                        break
                    resp = http_get_json(next_link["href"])
                    raw_features = list(resp.get("features") or [])
                    page_features = [f for f in raw_features if valid_feature(f)]
                    if raw_features and not page_features:
                        break
                    features.extend(page_features)
                    pages += 1
                    write_checkpoint("IN_PROGRESS")
            items: list[dict[str, Any]] = []

            for feat in features:
                props = feat.get("properties") or {}
                assets = feat.get("assets") or {}
                asset_hrefs = {
                    k: v["href"]
                    for k, v in assets.items()
                    if isinstance(v, dict) and v.get("href")
                }
                item_bbox = feat.get("bbox")
                c_lat, c_lon = _bbox_centroid(item_bbox, aoi_center_lat, aoi_center_lon)
                item_h3_12 = latlon_to_h3_int(c_lat, c_lon, spec.target_h3_res)
                primary_href = (
                    asset_hrefs.get("visual")
                    or asset_hrefs.get("rendered_preview")
                    or next(iter(asset_hrefs.values()), search_url)
                )
                cloud_cover = props.get("eo:cloud_cover")

                rec = STACItemCatalogRecord(
                    item_id=str(feat.get("id", "unknown")),
                    dataset_name=spec.name,
                    collection=str(props.get("collection") or collection),
                    obs_timestamp=str(props.get("datetime") or f"{window.start_date.isoformat()}T00:00:00Z"),
                    item_bbox=item_bbox,
                    item_centroid_lat=c_lat,
                    item_centroid_lon=c_lon,
                    item_centroid_h3_12=item_h3_12,
                    eo_cloud_cover_pct=float(cloud_cover) if cloud_cover is not None else None,
                    asset_hrefs=asset_hrefs,
                    source_uri=primary_href,
                )
                items.append(asdict(rec))

            doc = {
                "run_id": run_id,
                "record_type": "stac_item_catalog",
                "provider": provider,
                "status": "COMPLETE",
                "pages_fetched": pages if provider != "nasa_cmr" else 1,
                "collection": collections,
                "aoi_bbox": list(aoi.bbox),
                "aoi_centroid_h3_12": aoi_centroid_h3_12,
                "feature_count": len(features),
                "rejected_feature_count": rejected_count,
                "items": items,
            }
            target.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            return {"status": "FETCHED", "output_path": str(target), "record_count": len(items)}
        except Exception as exc:
            err_doc = {
                "run_id": run_id,
                "record_type": "stac_item_catalog",
                "provider": provider,
                "aoi_centroid_h3_12": aoi_centroid_h3_12,
                "error": str(exc),
                "items": [],
            }
            target.write_text(json.dumps(err_doc, indent=2), encoding="utf-8")
            return {"status": "FAILED", "output_path": str(target), "record_count": 0, "error": str(exc)}
