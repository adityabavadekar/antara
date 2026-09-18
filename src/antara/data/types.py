"""Shared types for ingestion."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

STORE_DTYPE = np.float16
STORE_SUFFIX = ".h5"
MIN_FREE_BYTES = 2 * 1024**3


@dataclass(frozen=True)
class GranuleRef:
    sensor: str
    timestamp: datetime
    remote_id: str
    filename: str
    size_bytes: int | None = None
    parts: tuple[str, ...] = ()


@dataclass
class FrameMeta:
    """One index row, captured while the array is in memory.

    Unrecoverable once the granule is pruned. Also the surrogate features SHAP explains.
    """

    sensor: str
    timestamp: datetime
    path: Path
    shape: tuple[int, int]
    bt_min: float
    bt_max: float
    bt_mean: float
    bt_std: float
    nan_fraction: float
    cloud_fraction_240k: float
    cloud_fraction_260k: float
    source_bytes: int
    stored_bytes: int
    stored_dtype: str
    window: str | None = None
    geo_bounds: tuple[float, float, float, float] | None = None
    attrs: dict[str, object] = field(default_factory=dict)


@dataclass
class Progress:
    """Counters for one window. A fetch runs for hours; silence looks like a hang."""

    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    source_bytes: int = 0
    stored_bytes: int = 0
    started: float = 0.0

    @property
    def compression_ratio(self) -> float:
        return self.source_bytes / self.stored_bytes if self.stored_bytes else 0.0

    def eta_seconds(self) -> float | None:
        if not self.done or not self.started:
            return None
        remaining = self.total - self.done - self.skipped - self.failed
        if remaining <= 0:
            return 0.0
        import time

        return (time.monotonic() - self.started) / self.done * remaining

    def line(self, free_bytes: int | None = None) -> str:
        parts = [f"{self.done + self.skipped + self.failed}/{self.total}"]
        if self.skipped:
            parts.append(f"{self.skipped} skipped")
        if self.failed:
            parts.append(f"{self.failed} failed")
        if self.stored_bytes:
            parts.append(f"{self.stored_bytes / 1e6:.0f} MB stored")
            parts.append(f"x{self.compression_ratio:.1f}")
        if free_bytes is not None:
            parts.append(f"{free_bytes / 1e9:.1f} GB free")
        eta = self.eta_seconds()
        if eta:
            parts.append(f"eta {eta / 60:.0f}m" if eta > 90 else f"eta {eta:.0f}s")
        return " | ".join(parts)
