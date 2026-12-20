from __future__ import annotations

import os
import time
import urllib.error
import urllib.parse
import urllib.request
import http.client
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import h3

from config.datasets import DatasetSpec
from config.location import AOIBoundary
from config.timeline import TimeWindow


def load_dotenv_if_present(env_path: Path = Path(".env")) -> None:
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def latlon_to_h3_int(lat: float, lon: float, res: int = 12) -> int:
    return int(h3.latlng_to_cell(lat, lon, res), 16)


def http_get_json(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> dict[str, Any]:
    timeout = float(os.getenv("HTTP_TIMEOUT_SECONDS", "30"))
    retries = int(os.getenv("HTTP_MAX_RETRIES", "3"))
    if params:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{url}?{qs}"
    req_headers = {"Accept": "application/json", "User-Agent": "maatitrace-ml/0.2"}
    if headers:
        req_headers.update(headers)

    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=req_headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                import json
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, http.client.IncompleteRead, ConnectionResetError, BrokenPipeError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"GET failed after {retries} attempts for {url}: {last_err}")


def http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    import json
    timeout = float(os.getenv("HTTP_TIMEOUT_SECONDS", "30"))
    retries = int(os.getenv("HTTP_MAX_RETRIES", "3"))
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "maatitrace-ml/0.2",
    }
    if headers:
        req_headers.update(headers)
    body = json.dumps(payload).encode("utf-8")

    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError, http.client.IncompleteRead, ConnectionResetError, BrokenPipeError) as exc:
            last_err = exc
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"POST failed after {retries} attempts for {url}: {last_err}")


@dataclass
class NormalizedObservation:
    observation_id: str
    dataset_name: str
    obs_timestamp: str
    latitude: float
    longitude: float
    h3_res_12: int
    metric_name: str
    metric_value: float | None
    source_uri: str


class DatasetFetchAdapter(Protocol):
    def fetch_slice(
        self,
        spec: DatasetSpec,
        aoi: AOIBoundary,
        window: TimeWindow,
        out_dir: Path,
        run_id: str,
    ) -> dict[str, Any]: ...
