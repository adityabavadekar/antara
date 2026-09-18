"""INSAT-3DS/3DR TIR1 from MOSDAC.

The catalog is public, so window availability is checkable before account approval; only
the bytes need a token. Calibration rides inside each granule as a lookup table.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import requests

from antara.data.types import GranuleRef

TOKEN_URL = "https://mosdac.gov.in/download_api/gettoken"
REFRESH_URL = "https://mosdac.gov.in/download_api/refresh-token"
SEARCH_URL = "https://mosdac.gov.in/apios/datasets.json"
DOWNLOAD_URL = "https://mosdac.gov.in/download_api/download"

DATASET_ID = {"insat3ds": "3SIMG_L1B_STD", "insat3dr": "3RIMG_L1B_STD"}
BAND = "IMG_TIR1"
LUT = "IMG_TIR1_TEMP"
GROUP = "L1B_Product"
PAGE_SIZE = 100
TIMEOUT = 120
DOWNLOAD_TIMEOUT = 900

STAMP_RE = re.compile(r"(\d{2})([A-Z]{3})(\d{4})_(\d{4})")


def token(username: str, password: str) -> tuple[str, str, int]:
    """Exchange credentials for `(access, refresh, expires_in)`.

    503 is scheduled maintenance, not bad credentials; retrying the password against a
    maintenance window looks like an auth failure.
    """
    r = requests.post(TOKEN_URL, json={"username": username, "password": password}, timeout=TIMEOUT)
    if r.status_code == 503:
        raise RuntimeError("MOSDAC is in scheduled maintenance")
    if r.status_code in (400, 401):
        raise PermissionError(f"MOSDAC rejected the credentials: {r.text[:200]}")
    r.raise_for_status()
    d = r.json()
    return d["access_token"], d["refresh_token"], int(d.get("expires_in", 0))


def refresh(refresh_token: str) -> tuple[str, int]:
    """Renew rather than re-authenticating per granule."""
    r = requests.post(REFRESH_URL, json={"refresh_token": refresh_token}, timeout=TIMEOUT)
    r.raise_for_status()
    d = r.json()
    return d["access_token"], int(d.get("expires_in", 0))


def _parse_stamp(name: str) -> datetime | None:
    m = STAMP_RE.search(name)
    if not m:
        return None
    day, mon, year, hhmm = m.groups()
    try:
        return datetime.strptime(f"{day}{mon}{year}{hhmm}", "%d%b%Y%H%M").replace(tzinfo=UTC)
    except ValueError:
        return None


def list_granules(
    start: datetime,
    end: datetime,
    sensor: str = "insat3ds",
    max_pages: int = 200,
    workers: int = 1,
) -> Iterator[GranuleRef]:
    """Granules in `[start, end)`. Needs no authentication.

    The API ignores a `date` parameter and returns newest-first, so filtering is
    client-side and paging stops once results predate the window. That makes paging
    sequential, since each page decides whether to continue, so `workers` is accepted for a
    uniform signature and ignored.
    """
    del workers
    for page in range(max_pages):
        r = requests.get(
            SEARCH_URL,
            params={"datasetId": DATASET_ID[sensor], "startIndex": page * PAGE_SIZE + 1},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        entries = r.json().get("entries", [])
        if not entries:
            return
        for e in entries:
            ts = _parse_stamp(e.get("identifier", ""))
            if ts is None:
                continue
            if ts < start:
                return
            if ts < end:
                yield GranuleRef(
                    sensor=sensor,
                    timestamp=ts,
                    remote_id=str(e["id"]),
                    filename=e["identifier"],
                )


def fetch(ref: GranuleRef, dst_dir: Path, token: str | None = None, workers: int = 1) -> Path:
    """Download one granule. A GET with `id` as a query param, since POST returns 405.

    One stream per granule, so `workers` is accepted for a uniform signature.
    """
    del workers
    if not token:
        raise PermissionError("MOSDAC download needs an access token")
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / ref.filename
    part = dst.with_suffix(dst.suffix + ".part")
    part.unlink(missing_ok=True)
    with requests.get(
        DOWNLOAD_URL,
        params={"id": ref.remote_id},
        headers={"Authorization": f"Bearer {token}"},
        timeout=DOWNLOAD_TIMEOUT,
        stream=True,
    ) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    part.rename(dst)
    return dst


def read_bt(path: Path) -> tuple[np.ndarray, dict[str, object]]:
    """Index the granule's own `IMG_TIR1_TEMP` table with the clipped counts.

    Datasets sit at the file root in V01R00 and under `L1B_Product` in older products.
    Geolocation is read from the granule's own attributes, since it is deleted afterwards.
    """
    import h5py

    attrs: dict[str, object] = {"band_id": 1, "wavelength_um": 10.8}
    with h5py.File(path, "r") as f:
        src = f[GROUP] if GROUP in f and BAND in f[GROUP] else f
        if BAND not in src:
            raise ValueError(f"{path}: no {BAND}")
        counts = src[BAND][0]
        if LUT not in src:
            raise ValueError(f"{path}: no {LUT}, cannot calibrate")
        lut = np.asarray(src[LUT][:], dtype="f4")
        attrs["lut_entries"] = len(lut)

        def attr(*names: str) -> float | None:
            for holder in (f, src):
                for n in names:
                    if n in holder.attrs:
                        v = np.asarray(holder.attrs[n]).ravel()
                        if v.size:
                            return float(v[0])
            return None

        for key, names in {
            "longitude_of_projection_origin": (
                "Nominal_Central_Point_Coordinates(degrees)_Latitude_Longitude",
                "Nominal_Sub_Satellite_Longitude",
            ),
            "perspective_point_height": ("Nominal_Altitude(km)", "Nominal_Satellite_Height"),
        }.items():
            if (v := attr(*names)) is not None:
                attrs[key] = v

        bounds = [
            attr("Westernmost_Longitude"),
            attr("Southernmost_Latitude"),
            attr("Easternmost_Longitude"),
            attr("Northernmost_Latitude"),
        ]
        if all(b is not None for b in bounds):
            attrs["geo_bounds"] = bounds

    bt = lut[np.clip(counts, 0, len(lut) - 1)]
    # Counts and table travel with the frame: BT alone cannot be recalibrated once the
    # granule is pruned.
    attrs["raw"] = {"counts": counts.astype("u2"), "lut": lut.astype("f4"), "lut_name": LUT}
    attrs["calibration"] = {
        "method": "granule LUT",
        "lut_dataset": LUT,
        "lut_entries": len(lut),
        "lut_min_k": float(lut.min()),
        "lut_max_k": float(lut.max()),
        "reversible": True,
    }
    return bt.astype("f4"), attrs
