"""Himawari-9 AHI full-disk band 13.

Anonymous S3. A scan is ten bz2 segments read together through Satpy, which handles
reassembly and calibration; the band already arrives in Kelvin.
"""

from __future__ import annotations

import bz2
import logging
import re
import shutil
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from antara.data import s3
from antara.data.types import GranuleRef

BUCKET = "noaa-himawari9"
PRODUCT = "AHI-L1b-FLDK"
BAND = "B13"
SEGMENTS = 10
CADENCE_MIN = 10

# Suffix is segment-of-total, e.g. S0110 is segment 1 of 10.
log = logging.getLogger(__name__)

SEGMENT_RE = re.compile(rf"HS_H09_(\d{{8}})_(\d{{4}})_{BAND}_FLDK_R20_S\d{{2}}10\.DAT\.bz2$")


def list_granules(start: datetime, end: datetime, workers: int = 8) -> Iterator[GranuleRef]:
    """Complete scans in `[start, end)`. A scan with fewer than ten segments is skipped.

    One listing per scan slot, 144 a day, so they run concurrently. Results stay in slot
    order because `gather` preserves input order.
    """
    slots = []
    t = start.replace(second=0, microsecond=0)
    t -= timedelta(minutes=t.minute % CADENCE_MIN)
    while t < end:
        slots.append(t)
        t += timedelta(minutes=CADENCE_MIN)

    def segments(slot: datetime) -> list[str]:
        prefix = f"{PRODUCT}/{slot:%Y/%m/%d/%H%M}/"
        return sorted(
            key for key, _ in s3.list_keys(BUCKET, prefix) if SEGMENT_RE.search(Path(key).name)
        )

    for slot, parts in zip(slots, s3.gather(segments, slots, workers), strict=True):
        if len(parts) == SEGMENTS:
            yield GranuleRef(
                sensor="himawari9",
                timestamp=slot,
                remote_id=f"{PRODUCT}/{slot:%Y/%m/%d/%H%M}/",
                filename=f"HS_H09_{slot:%Y%m%d_%H%M}_{BAND}.npz",
                parts=tuple(parts),
            )


def fetch(ref: GranuleRef, dst_dir: Path, token: str | None = None, workers: int = 10) -> Path:
    """Download and decompress all ten segments into a per-scan directory.

    Segments are independent objects of ~2.4 MB, so they transfer concurrently. Each `.bz2`
    is removed as soon as its `.DAT` is written, so peak footprint is one compressed plus
    one decompressed segment per worker rather than twenty whole files.
    """
    work = dst_dir / f"{ref.timestamp:%Y%m%d_%H%M}"
    work.mkdir(parents=True, exist_ok=True)

    def one(key: str) -> None:
        comp = work / Path(key).name
        s3.download(BUCKET, key, comp)
        try:
            with bz2.open(comp, "rb") as fin, open(work / comp.stem, "wb") as fout:
                shutil.copyfileobj(fin, fout)
        finally:
            comp.unlink(missing_ok=True)

    for _ in s3.gather(one, ref.parts, workers):
        pass
    return work


def read_bt(path: Path) -> tuple[np.ndarray, dict[str, object]]:
    """Reassemble the ten segments. Satpy returns brightness temperature directly.

    Geolocation comes from the reassembled `area_def`, and travels with the frame because the
    segments are deleted after extraction.
    """
    from satpy import Scene

    files = sorted(str(p) for p in path.glob("*.DAT"))
    if len(files) != SEGMENTS:
        raise ValueError(f"{path}: {len(files)} segments, expected {SEGMENTS}")
    scn = Scene(reader="ahi_hsd", filenames=files)
    scn.load([BAND], calibration="brightness_temperature")
    arr = np.asarray(scn[BAND].values, dtype="f4")

    attrs: dict[str, object] = {"band_id": 13, "wavelength_um": 10.4}
    area = scn[BAND].attrs.get("area")
    if area is not None:
        proj = dict(area.crs.to_dict()) if hasattr(area, "crs") else {}
        attrs["grid_mapping"] = str(proj.get("proj", "geos"))
        attrs["longitude_of_projection_origin"] = float(proj.get("lon_0", 140.7))
        if (h := proj.get("h")) is not None:
            attrs["perspective_point_height"] = float(h)
        if (a := proj.get("a")) is not None:
            attrs["semi_major_axis"] = float(a)
        attrs["extent_m"] = [float(v) for v in area.area_extent]
        # Not `area_extent_ll`: a full disk's corners project off-globe, so it returns inf.
        # The finite lon/lats are the actual coverage.
        try:
            lons, lats = area.get_lonlats()
            ok = np.isfinite(lons) & np.isfinite(lats)
            if ok.any():
                attrs["geo_bounds"] = [
                    float(lons[ok].min()),
                    float(lats[ok].min()),
                    float(lons[ok].max()),
                    float(lats[ok].max()),
                ]
        except Exception as exc:
            log.warning("no geolocation for %s: %s", path.name, exc)

    # satpy owns AHI calibration, so the table is not in the file; counts still allow a
    # later read to be compared against this one.
    try:
        cscn = Scene(reader="ahi_hsd", filenames=files)
        cscn.load([BAND], calibration="counts")
        attrs["raw"] = {"counts": np.asarray(cscn[BAND].values, dtype="f4")}
    except Exception as exc:
        log.warning("no raw counts for %s: %s", path.name, exc)
    attrs["calibration"] = {
        "method": "satpy ahi_hsd calibration='brightness_temperature'",
        "note": "HSD block-5 radiance coefficients then Planck, applied by satpy",
        "satpy_version": _satpy_version(),
        "reversible": False,
    }
    return arr, attrs


def _satpy_version() -> str:
    """satpy owns AHI calibration, so its version is part of the frame's lineage."""
    try:
        import satpy

        return str(satpy.__version__)
    except Exception:
        return "unknown"
