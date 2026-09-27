"""Recent served predictions per sensor, the live side of drift monitoring.

In memory and bounded: it answers "what has the model been seeing lately", not an audit log.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

MAX_RECORDS = 500


@dataclass(frozen=True)
class InferenceRecord:
    t: datetime
    bt_mean_k: float
    bt_std_k: float
    cloud_fraction_240k: float
    nan_fraction: float


_lock = threading.Lock()
_records: dict[str, deque[InferenceRecord]] = {}


def record_inference(sensor: str, pred_kelvin: np.ndarray) -> None:
    finite = pred_kelvin[np.isfinite(pred_kelvin)]
    if finite.size == 0:
        return
    rec = InferenceRecord(
        t=datetime.now(UTC),
        bt_mean_k=float(finite.mean()),
        bt_std_k=float(finite.std()),
        cloud_fraction_240k=float((finite < 240.0).mean()),
        nan_fraction=float(1.0 - finite.size / pred_kelvin.size),
    )
    with _lock:
        _records.setdefault(sensor, deque(maxlen=MAX_RECORDS)).append(rec)


def recent(sensor: str) -> list[InferenceRecord]:
    with _lock:
        return list(_records.get(sensor, ()))


def clear() -> None:
    """For tests."""
    with _lock:
        _records.clear()
