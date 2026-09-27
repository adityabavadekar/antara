"""CF NetCDF output for densified brightness-temperature sequences.

Written one frame at a time along an unlimited `time` axis, so a day of full-disk frames never
has to sit in memory at once. Shared by `POST /batch/densify` and `antara interpolate-batch`, so
both produce the same file layout.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

import numpy as np

TIME_UNITS = "seconds since 1970-01-01 00:00:00"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# 0.01 K is well under the sensors' NEdT; quantizing to it lets zlib actually compress.
LEAST_SIGNIFICANT_DIGIT = 2


class DensifiedNetCDF:
    """Append-only writer: `append(timestamp, frame, synthesized)` per output frame.

    `synthesized` is recorded per time step (flag 0 observed, 1 interpolated), so a consumer can
    tell model output from the observations it was made from.
    """

    def __init__(
        self,
        path: Path,
        shape: tuple[int, int],
        sensor: str,
        title: str = "Antara brightness-temperature temporal densification",
        attrs: dict[str, Any] | None = None,
        compress: bool = True,
    ) -> None:
        import netCDF4

        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.shape = (int(shape[0]), int(shape[1]))
        self._tmp = self.path.with_suffix(self.path.suffix + ".part")
        self._ds = netCDF4.Dataset(self._tmp, "w", format="NETCDF4")
        ds = self._ds
        ds.createDimension("time", None)
        ds.createDimension("y", self.shape[0])
        ds.createDimension("x", self.shape[1])

        t = ds.createVariable("time", "f8", ("time",))
        t.units, t.calendar, t.standard_name, t.axis = TIME_UNITS, "standard", "time", "T"
        y = ds.createVariable("y", "i4", ("y",))
        y.axis, y.units, y.long_name = "Y", "1", "fixed-grid row index"
        y[:] = np.arange(self.shape[0], dtype=np.int32)
        x = ds.createVariable("x", "i4", ("x",))
        x.axis, x.units, x.long_name = "X", "1", "fixed-grid column index"
        x[:] = np.arange(self.shape[1], dtype=np.int32)

        bt = ds.createVariable(
            "brightness_temperature",
            "f4",
            ("time", "y", "x"),
            zlib=compress,
            complevel=4,
            least_significant_digit=LEAST_SIGNIFICANT_DIGIT if compress else None,
            chunksizes=(1, *self.shape),
            fill_value=np.float32(np.nan),
        )
        bt.standard_name, bt.units = "brightness_temperature", "K"
        bt.long_name = f"{sensor} thermal-infrared brightness temperature"

        flag = ds.createVariable("synthesized", "i1", ("time",))
        flag.long_name = "frame origin"
        flag.flag_values = np.array([0, 1], dtype=np.int8)
        flag.flag_meanings = "observed interpolated"

        ds.Conventions = "CF-1.10"
        ds.featureType = "timeSeries"
        ds.title = title
        ds.sensor = sensor
        ds.history = f"{datetime.now(UTC).isoformat(timespec='seconds')} written by antara"
        for key, value in (attrs or {}).items():
            if value is not None:
                ds.setncattr(key, value if isinstance(value, (int, float)) else str(value))
        self.count = 0

    def append(self, timestamp: datetime, frame: np.ndarray, synthesized: bool = False) -> None:
        if frame.shape != self.shape:
            raise ValueError(f"frame shape {frame.shape} does not match {self.shape}")
        ts = timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=UTC)
        i = self.count
        self._ds["time"][i] = (ts - EPOCH).total_seconds()
        self._ds["brightness_temperature"][i] = np.asarray(frame, dtype=np.float32)
        self._ds["synthesized"][i] = int(synthesized)
        self.count += 1

    def close(self, keep: bool = True) -> Path:
        """Finish the file; the final path only appears once it is complete."""
        if self._ds.isopen():
            self._ds.close()
        if keep:
            self._tmp.replace(self.path)
        else:
            self._tmp.unlink(missing_ok=True)
        return self.path

    def __enter__(self) -> DensifiedNetCDF:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close(keep=exc_type is None)
