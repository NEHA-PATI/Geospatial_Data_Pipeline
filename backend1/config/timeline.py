from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterator

from config.datasets import DATASET_REGISTRY, DatasetSpec


@dataclass(frozen=True)
class TimeWindow:
    start_date: date
    end_date: date

    @property
    def label(self) -> str:
        return f"{self.start_date.isoformat()}_{self.end_date.isoformat()}"


def iter_daily_windows(start_date: date, end_date: date) -> Iterator[TimeWindow]:
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date.")
    cur = start_date
    while cur <= end_date:
        yield TimeWindow(cur, cur)
        cur += timedelta(days=1)


def iter_monthly_windows(start_date: date, end_date: date) -> Iterator[TimeWindow]:
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date.")
    year, month = start_date.year, start_date.month
    while True:
        last_day = calendar.monthrange(year, month)[1]
        m_start = date(year, month, 1)
        m_end = date(year, month, last_day)
        win_start = max(start_date, m_start)
        win_end = min(end_date, m_end)
        if win_start <= win_end:
            yield TimeWindow(win_start, win_end)
        if (year, month) == (end_date.year, end_date.month):
            break
        if month == 12:
            year += 1
            month = 1
        else:
            month += 1


def iter_step_windows(start_date: date, end_date: date, step_days: int) -> Iterator[TimeWindow]:
    if step_days < 1:
        raise ValueError("step_days must be >= 1.")
    if end_date < start_date:
        raise ValueError("end_date must be >= start_date.")
    cur = start_date
    while cur <= end_date:
        nxt = min(end_date, cur + timedelta(days=step_days - 1))
        yield TimeWindow(cur, nxt)
        cur = nxt + timedelta(days=1)


def windows_for_dataset(
    spec: DatasetSpec,
    start_date: date,
    end_date: date,
    *,
    default_step_days: int = 8,
) -> list[TimeWindow]:
    # Scheduling is controlled exclusively by the user's requested extraction
    # step. Registry cadence is descriptive metadata and never changes the
    # number of catalog requests or output slices.
    return list(iter_step_windows(start_date, end_date, default_step_days))


def build_schedule_plan(
    start_date: date,
    end_date: date,
    dataset_names: list[str] | None = None,
) -> dict[str, list[TimeWindow]]:
    names = dataset_names or [k for k, v in DATASET_REGISTRY.items() if v.enabled]
    return {
        name: windows_for_dataset(DATASET_REGISTRY[name], start_date, end_date)
        for name in names
    }
