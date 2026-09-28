"""Reading user-uploaded brightness-temperature files for the inspect and upload endpoints.

Accepted: `.h5`/`.hdf5` (Antara stored frames via `load_frame`, else the best 2-D dataset),
`.nc` (the first 2-D float variable, preferring one named like brightness_temperature/bt/tir*),
`.npz` (key `matrix`, else the first 2-D array) and `.npy`. Uploads are copied to a temp file
under a byte cap, parsed, and the temp file removed.

Masking follows the corpus: values outside the physical envelope become NaN, and for INSAT
the calibration LUT's exact 180 K floor (off-disk space) does too.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import numpy as np

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, SENSORS
from antara.serving.corpus import INSAT_SPACE_K

MAX_UPLOAD_BYTES = 64 * 1024 * 1024
# Same ceiling as /v1/drift/check: a GOES full disk is 5424 x 5424.
MAX_FRAME_PIXELS = 6000 * 6000
_CHUNK = 1 << 20

FORMATS = {".nc": "nc", ".nc4": "nc", ".h5": "h5", ".hdf5": "h5", ".npz": "npz", ".npy": "npy"}
_BT_NAME = re.compile(r"^(brightness_temperature|bt|tir.*|.*_bt|bt_.*|matrix)$", re.IGNORECASE)

# Native full-disk grids of the corpus sensors, for a sensor guess when names say nothing.
_SHAPES = {(2816, 2805): "insat3ds", (5424, 5424): "goes19", (5500, 5500): "himawari9"}


class UploadError(ValueError):
    """Bad upload; the message is shown to the client (HTTP 422)."""


class UploadTooLargeError(UploadError):
    """Over the byte cap (HTTP 413)."""


@dataclass
class ParsedFrame:
    filename: str
    format: str
    bt: np.ndarray  # float32 Kelvin, NaN where invalid
    dtype: str
    variable: str
    timestamp_guess: datetime | None
    sensor_guess: str | None
    valid_bt_range: bool

    def summary(self) -> dict[str, Any]:
        finite = self.bt[np.isfinite(self.bt)]

        def r(x: float) -> float:
            return round(float(x), 2)

        return {
            "filename": self.filename,
            "format": self.format,
            "shape": [int(self.bt.shape[0]), int(self.bt.shape[1])],
            "dtype": self.dtype,
            "variable": self.variable,
            "bt_min": r(finite.min()) if finite.size else None,
            "bt_max": r(finite.max()) if finite.size else None,
            "bt_mean": r(finite.mean()) if finite.size else None,
            "nan_fraction": round(float(1.0 - finite.size / self.bt.size), 4),
            "timestamp_guess": _iso(self.timestamp_guess),
            "sensor_guess": self.sensor_guess,
            "valid_bt_range": self.valid_bt_range,
        }


def _iso(t: datetime | None) -> str | None:
    if t is None:
        return None
    t = t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
    return t.isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- temp file


@contextmanager
def spooled_to_disk(
    stream: IO[bytes], filename: str, max_bytes: int | None = None
) -> Iterator[Path]:
    """Copy an upload stream to a temp file under the cap; the file is removed on exit."""
    max_bytes = MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
    suffix = Path(filename or "").suffix.lower()
    fd, name = tempfile.mkstemp(prefix="antara-upload-", suffix=suffix)
    path = Path(name)
    try:
        written = 0
        with os.fdopen(fd, "wb") as out:
            while chunk := stream.read(_CHUNK):
                written += len(chunk)
                if written > max_bytes:
                    raise UploadTooLargeError(
                        f"'{filename}' exceeds the {max_bytes // (1024 * 1024)} MB upload limit"
                    )
                out.write(chunk)
        if written == 0:
            raise UploadError(f"'{filename}' is empty")
        yield path
    finally:
        path.unlink(missing_ok=True)


# --------------------------------------------------------------------------- guesses


def detect_format(path: Path, filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in FORMATS:
        return FORMATS[ext]
    with path.open("rb") as f:
        head = f.read(8)
    if head.startswith(b"\x93NUMPY"):
        return "npy"
    if head.startswith(b"PK\x03\x04"):
        return "npz"
    if head.startswith(b"CDF"):
        return "nc"
    if head.startswith(b"\x89HDF\r\n\x1a\n"):
        return "h5"
    raise UploadError(
        f"'{filename}': unsupported format; expected one of {', '.join(sorted(set(FORMATS)))}"
    )


_INSAT_STAMP = re.compile(r"(\d{2})([A-Z]{3})(\d{4})_(\d{4})")
_GOES_STAMP = re.compile(r"_s(\d{13})")
_HIMA_STAMP = re.compile(r"_(\d{8})_(\d{4})_")
_COMPACT_STAMP = re.compile(r"(\d{8})T?(\d{4})(\d{2})?Z?")


def guess_timestamp(*names: str) -> datetime | None:
    """Scan time from sensor file-naming conventions (INSAT, GOES, Himawari) or a compact ISO."""
    for name in names:
        if not name:
            continue
        base = Path(name).name
        for pattern, fmt in (
            (_INSAT_STAMP, "%d%b%Y%H%M"),
            (_GOES_STAMP, "%Y%j%H%M%S"),
            (_HIMA_STAMP, "%Y%m%d%H%M"),
        ):
            m = pattern.search(base)
            if m:
                try:
                    return datetime.strptime("".join(m.groups()), fmt).replace(tzinfo=UTC)
                except ValueError:
                    pass
        m = _COMPACT_STAMP.search(base)
        if m:
            try:
                return datetime.strptime(m[1] + m[2] + (m[3] or "00"), "%Y%m%d%H%M%S").replace(
                    tzinfo=UTC
                )
            except ValueError:
                pass
    return None


def guess_sensor(names: list[str], shape: tuple[int, ...] | None = None) -> str | None:
    for name in names:
        base = Path(name or "").name.lower()
        if not base:
            continue
        for sensor in SENSORS:
            if sensor in base:
                return sensor
        if base.startswith("3simg") or "insat" in base:
            return "insat3ds"
        if "_g19_" in base or base.startswith("or_abi"):
            return "goes19"
        if base.startswith("hs_h09") or "himawari" in base:
            return "himawari9"
    if shape is not None:
        return _SHAPES.get((int(shape[0]), int(shape[1])))
    return None


# --------------------------------------------------------------------------- readers


def _check_shape(shape: tuple[int, ...], what: str) -> None:
    if len(shape) != 2:
        raise UploadError(f"{what} is not 2-D (shape {list(shape)})")
    if shape[0] < 1 or shape[1] < 1:
        raise UploadError(f"{what} is empty")
    if shape[0] * shape[1] > MAX_FRAME_PIXELS:
        raise UploadError(f"{what} is too large: {shape[0]}x{shape[1]}")


def _squeeze_shape(shape: tuple[int, ...]) -> tuple[int, ...]:
    """Leading singleton axes dropped, so a (1, H, W) single-time variable counts as 2-D."""
    s = tuple(int(x) for x in shape)
    while len(s) > 2 and s[0] == 1:
        s = s[1:]
    return s


def _is_numeric(dtype: np.dtype) -> bool:
    return np.issubdtype(dtype, np.floating) or np.issubdtype(dtype, np.integer)


def _read_npy(path: Path) -> tuple[np.ndarray, str, str]:
    try:
        arr = np.load(path, mmap_mode="r", allow_pickle=False)
    except Exception as exc:
        raise UploadError(f"not a readable .npy array: {exc}") from exc
    _check_shape(_squeeze_shape(arr.shape), "the array")
    if not _is_numeric(arr.dtype):
        raise UploadError(f"the array has non-numeric dtype {arr.dtype}")
    return np.asarray(arr).reshape(_squeeze_shape(arr.shape)), str(arr.dtype), "array"


def _npz_members(path: Path) -> list[tuple[str, tuple[int, ...], np.dtype]]:
    """(key, shape, dtype) of each member, from the .npy headers only, without decompressing."""
    out = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.endswith(".npy"):
                continue
            with z.open(info) as f:
                version = np.lib.format.read_magic(f)
                if version == (1, 0):
                    shape, _, dtype = np.lib.format.read_array_header_1_0(f)
                else:
                    shape, _, dtype = np.lib.format.read_array_header_2_0(f)
            out.append((info.filename[: -len(".npy")], tuple(shape), np.dtype(dtype)))
    return out


def _read_npz(path: Path) -> tuple[np.ndarray, str, str]:
    try:
        members = _npz_members(path)
    except Exception as exc:
        raise UploadError(f"not a readable .npz archive: {exc}") from exc
    candidates = [
        (k, s, d) for k, s, d in members if len(_squeeze_shape(s)) == 2 and _is_numeric(d)
    ]
    pick = next((m for m in candidates if m[0] == "matrix"), None) or (
        candidates[0] if candidates else None
    )
    if pick is None:
        raise UploadError(f"no 2-D numeric array in the .npz (keys: {[m[0] for m in members]})")
    key, shape, dtype = pick
    _check_shape(_squeeze_shape(shape), f"array '{key}'")
    with np.load(path, allow_pickle=False) as z:
        arr = z[key]
    return arr.reshape(_squeeze_shape(arr.shape)), str(dtype), key


def _read_h5(path: Path) -> tuple[np.ndarray, str, str, list[str]]:
    """BT array, source dtype, variable description, and names that may hold a timestamp."""
    import h5py

    from antara.data.ingest import load_frame

    try:
        f = h5py.File(path, "r")
    except Exception as exc:
        raise UploadError(f"not a readable HDF5 file: {exc}") from exc
    with f:
        keys = set(f.keys())
        names: list[str] = []
        if "source_json" in f.attrs:
            with contextlib.suppress(ValueError, AttributeError):
                names.append(str(json.loads(str(f.attrs["source_json"])).get("granule") or ""))
        stored = None
        if "matrix" in keys:
            stored = ("matrix", f["matrix"].shape, f["matrix"].dtype)
        elif {"raw_counts", "raw_lut"} <= keys:
            stored = ("raw_counts+raw_lut", f["raw_counts"].shape, np.dtype("float32"))
        elif "raw_packed" in keys:
            stored = ("raw_packed", f["raw_packed"].shape, np.dtype("float32"))
        if stored is None:
            datasets: list[tuple[str, Any]] = []
            f.visititems(
                lambda n, o: datasets.append((n, o)) if isinstance(o, h5py.Dataset) else None
            )
            usable = [
                (n, d)
                for n, d in datasets
                if len(_squeeze_shape(d.shape)) == 2 and _is_numeric(d.dtype)
            ]
            usable.sort(key=lambda nd: (not _BT_NAME.match(nd[0].rsplit("/", 1)[-1]), nd[0]))
            if not usable:
                raise UploadError("no 2-D numeric dataset in the HDF5 file")
            name, ds = usable[0]
            _check_shape(_squeeze_shape(ds.shape), f"dataset '{name}'")
            arr = ds[()]
            return arr.reshape(_squeeze_shape(arr.shape)), str(ds.dtype), name, names
    variable, shape, dtype = stored
    _check_shape(tuple(shape), f"'{variable}'")
    try:
        arr = load_frame(path)
    except Exception as exc:
        raise UploadError(f"stored frame could not be decoded: {exc}") from exc
    return arr, str(np.dtype(dtype)) if variable == "matrix" else "float32", variable, names


def _read_nc(path: Path) -> tuple[np.ndarray, str, str, datetime | None, str | None]:
    """BT, source dtype, variable name, the file's time if it holds one, and its sensor attr."""
    import netCDF4

    try:
        ds = netCDF4.Dataset(path, "r")
    except Exception as exc:
        raise UploadError(f"not a readable NetCDF file: {exc}") from exc
    with ds:
        ds.set_auto_maskandscale(True)
        usable = [
            (name, v)
            for name, v in ds.variables.items()
            if len(_squeeze_shape(v.shape)) == 2
            and (
                np.issubdtype(v.dtype, np.floating) or getattr(v, "scale_factor", None) is not None
            )
        ]
        if not usable:
            raise UploadError("no 2-D float variable in the NetCDF file")
        usable.sort(key=lambda nv: not _BT_NAME.match(nv[0]))
        name, var = usable[0]
        _check_shape(_squeeze_shape(var.shape), f"variable '{name}'")
        data = var[...]
        arr = np.ma.filled(np.ma.asarray(data, dtype=np.float32), np.nan)
        arr = arr.reshape(_squeeze_shape(arr.shape))
        when: datetime | None = None
        if "time" in ds.variables and ds.variables["time"].size >= 1:
            tv = ds.variables["time"]
            try:
                raw = netCDF4.num2date(
                    tv[0],
                    tv.units,
                    getattr(tv, "calendar", "standard"),
                    only_use_cftime_datetimes=False,
                    only_use_python_datetimes=True,
                )
                first = raw if isinstance(raw, datetime) else np.ravel(raw)[0]
                when = datetime(*first.timetuple()[:6], tzinfo=UTC)
            except Exception:
                when = None
        sensor = getattr(ds, "sensor", None)
        return arr, str(var.dtype), name, when, str(sensor) if sensor else None


# --------------------------------------------------------------------------- mask + parse


def mask_bt(arr: np.ndarray, sensor: str | None) -> tuple[np.ndarray, bool]:
    """float32 BT with invalid pixels NaN, and whether every finite input was in the envelope."""
    bt = np.array(arr, dtype=np.float32, copy=True)
    bt[~np.isfinite(bt)] = np.nan
    finite = np.isfinite(bt)
    outside = finite & ((bt < BT_PHYSICAL_MIN_K) | (bt > BT_PHYSICAL_MAX_K))
    valid = bool(finite.any()) and not bool(outside.any())
    bt[outside] = np.nan
    if sensor is not None and sensor.startswith("insat"):
        bt[bt <= INSAT_SPACE_K] = np.nan
    else:
        # The INSAT LUT floor is exactly 180.0 K; no real scene lands on that float.
        bt[bt == INSAT_SPACE_K] = np.nan
    return bt, valid


def parse_file(path: Path, filename: str, sensor: str | None = None) -> ParsedFrame:
    """Parse an uploaded file into a masked BT field. Raises `UploadError` on bad input."""
    fmt = detect_format(path, filename)
    names = [filename]
    when: datetime | None = None
    file_sensor: str | None = None
    if fmt == "npy":
        arr, dtype, variable = _read_npy(path)
    elif fmt == "npz":
        arr, dtype, variable = _read_npz(path)
    elif fmt == "h5":
        arr, dtype, variable, extra = _read_h5(path)
        names += extra
    else:
        arr, dtype, variable, when, file_sensor = _read_nc(path)
    guessed = guess_sensor([*names, file_sensor or ""], arr.shape)
    bt, valid = mask_bt(arr, sensor or guessed)
    return ParsedFrame(
        filename=filename,
        format=fmt,
        bt=bt,
        dtype=dtype,
        variable=variable,
        timestamp_guess=when or guess_timestamp(*names),
        sensor_guess=guessed,
        valid_bt_range=valid,
    )
