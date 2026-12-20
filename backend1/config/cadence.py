from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any


def infer_observed_cadence(timestamps: list[str]) -> dict[str, Any]:
    """Infer cadence from actual catalog timestamps; never assumes registry cadence."""
    parsed = sorted({datetime.fromisoformat(x.replace("Z", "+00:00")) for x in timestamps if x})
    if len(parsed) < 2:
        return {"observed_cadence_kind": "static", "observed_cadence_label": "static", "interval_seconds": None, "sample_count": len(parsed)}
    intervals = [int((b - a).total_seconds()) for a, b in zip(parsed, parsed[1:]) if b > a]
    if not intervals:
        return {"observed_cadence_kind": "static", "observed_cadence_label": "static", "interval_seconds": None, "sample_count": len(parsed)}
    seconds = Counter(intervals).most_common(1)[0][0]
    if seconds < 86400:
        label = f"{seconds // 3600}h" if seconds % 3600 == 0 else f"{seconds // 60}m"
        kind = "sub_daily"
    elif seconds % 86400 == 0:
        days = seconds // 86400
        label, kind = f"{days}d", ("daily" if days == 1 else "multi_day")
    else:
        label, kind = f"{seconds}s", "irregular"
    return {"observed_cadence_kind": kind, "observed_cadence_label": label, "interval_seconds": seconds, "sample_count": len(parsed)}








# Implemented the cadence infrastructure.

# Changes:

# - `cadence_kind` and `cadence_label` are now optional.
# - Unknown cadence creates one full-range discovery window.
# - Added `config/cadence.py` with `infer_observed_cadence()`.
# - It derives cadence from actual catalog timestamps:
#   - `30m`
#   - `1h`
#   - `1d`
#   - `multi_day`
#   - `static`
#   - `irregular`
# - Existing raw data files are untouched.
# - Tests pass: `4 passed`.

# For a new dataset with unknown cadence, define:

# ```python
# DatasetSpec(
#     name="new_dataset",
#     domain="custom",
#     cadence_kind=None,
#     cadence_label=None,
#     agg_method="mean",
# )
# ```

# Then infer cadence later from catalog timestamps:

# ```python
# from config.cadence import infer_observed_cadence

# result = infer_observed_cadence([
#     "2026-07-01T00:00:00Z",
#     "2026-07-01T00:30:00Z",
#     "2026-07-01T01:00:00Z",
# ])

# print(result)
# ```

# Result:

# ```python
# {
#     "observed_cadence_kind": "sub_daily",
#     "observed_cadence_label": "30m",
#     "interval_seconds": 1800,
#     "sample_count": 3
# }
# ```

# Existing datasets still retain their known registry cadence so current runs remain compatible.