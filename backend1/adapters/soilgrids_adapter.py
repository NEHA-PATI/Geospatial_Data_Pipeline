from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import re
from pathlib import Path
from typing import Any

from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


class SoilGridsWCSAdapter:
    def fetch_slice(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]:
        base_url = os.getenv("SOILGRIDS_WCS_BASE_URL", "https://maps.isric.org/mapserv").rstrip("/")
        out_dir.mkdir(parents=True, exist_ok=True)
        target = out_dir / f"{spec.name}_{window.label}.json"

        try:
            qs = urllib.parse.urlencode(
                {
                    "service": "WCS",
                    "version": "2.0.1",
                    "request": "GetCapabilities",
                }
            )
            req = urllib.request.Request(
                f"{base_url}/phh2o?{qs}",
                headers={"User-Agent": "maatitrace-ml/0.2"},
            )
            timeout = float(os.getenv("HTTP_TIMEOUT_SECONDS", "30"))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                content_type = resp.headers.get("Content-Type", "")
                xml_text = resp.read().decode("utf-8", errors="replace")

            root = ET.fromstring(xml_text)
            if root.tag.lower().split("}")[-1] in {"html", "body"}:
                raise RuntimeError(
                    "SoilGrids WCS returned HTML instead of WCS capabilities XML; "
                    f"content_type={content_type!r}, body_prefix={xml_text[:200]!r}"
                )
            root_name = root.tag.split("}")[-1]
            if root_name.lower() not in {"wcs_capabilities", "capabilities"}:
                raise RuntimeError(
                    f"Unexpected SoilGrids WCS root tag {root.tag!r}; "
                    f"content_type={content_type!r}"
                )
            configured = [x.strip() for x in os.getenv("SOILGRIDS_COVERAGES", "").split(",") if x.strip()]
            if configured:
                coverages = configured
            else:
                # Catalog all standard 0-200 cm depth intervals for core soil properties.
                ids = [e.text.strip() for e in root.iter() if e.tag.split("}")[-1].lower() == "coverageid" and e.text]
                coverages = [x for x in ids if re.match(
                    r"^(phh2o|soc|clay|sand)_(0-5|5-15|15-30|30-60|60-100|100-200)cm_Q0\.5$", x
                )]
                if not coverages:
                    raise RuntimeError("No standard SoilGrids 0-200 cm coverages found in GetCapabilities")
            coverage_urls = []
            min_lon, min_lat, max_lon, max_lat = aoi.bbox
            for coverage_id in coverages:
                property_name = coverage_id.split("_", 1)[0]
                coverage_endpoint = f"{base_url}/{property_name}"
                coverage_url = coverage_endpoint + "?" + urllib.parse.urlencode([
                    ("service", "WCS"), ("version", "2.0.1"),
                    ("request", "GetCoverage"), ("coverageid", coverage_id),
                    ("format", "GEOTIFF_INT16"),
                    ("subset", f"Long({min_lon},{max_lon})"),
                    ("subset", f"Lat({min_lat},{max_lat})"),
                    ("subsettingcrs", "http://www.opengis.net/def/crs/EPSG/0/4326"),
                    ("outputcrs", "http://www.opengis.net/def/crs/EPSG/0/4326"),
                ])
                coverage_urls.append({"coverage_id": coverage_id, "source_uri": coverage_url})

            doc = {
                "run_id": run_id,
                "provider": "soilgrids_wcs",
                "bbox": list(aoi.bbox),
                "xml_root_tag": root.tag,
                "xml_bytes": len(xml_text),
                "content_type": content_type,
                "status": "CATALOGED",
                "inspect_only": True,
                "coverages": coverage_urls,
                "source_uris": [x["source_uri"] for x in coverage_urls],
                "observations": [],
            }
            target.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            return {"status": "CAPABILITIES_FETCHED", "output_path": str(target), "record_count": 0}
        except Exception as exc:
            err_doc = {"run_id": run_id, "provider": "soilgrids_wcs", "error": str(exc), "observations": []}
            target.write_text(json.dumps(err_doc, indent=2), encoding="utf-8")
            return {"status": "FAILED", "output_path": str(target), "record_count": 0, "error": str(exc)}
