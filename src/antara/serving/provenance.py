"""Where every frame of an interpolation came from, how the triplet was formed and what was checked."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_params, get_settings
from antara.serving import geo, places
from antara.serving.corpus import Frame, iso


def _calibration(path: Path) -> str | None:
    try:
        import h5py

        with h5py.File(path) as h:
            raw = h.attrs.get("calibration_json")
        cal = json.loads(raw) if raw is not None else {}
    except Exception:
        return None
    return cal.get("method")


def _relative(path: Path) -> str:
    try:
        return str(path.relative_to(get_settings().data_root))
    except ValueError:
        return path.name


def frame_entry(role: str, frame: Frame, sensor: str) -> dict[str, Any]:
    params = get_params().get("data", {})
    row = frame.row
    url = params.get("dataset_url")
    return {
        "role": role,
        "kind": "observed",
        "timestamp": iso(frame.t),
        "granule": row.get("granule") or frame.path.name,
        "file": frame.path.name,
        "path": _relative(frame.path),
        "dataset": url.format(sensor=sensor) if url else None,
        "sha256": row.get("source_sha256") or None,
        "shape": row.get("shape"),
        "band": (params.get("bands") or {}).get(sensor),
        "calibration": _calibration(frame.path),
        "disk_bt_mean_k": _float(row.get("bt_mean")),
        "disk_cloud_fraction_240k": _float(row.get("cloud_fraction_240k")),
    }


def _float(x: Any) -> float | None:
    try:
        return round(float(x), 4)
    except (TypeError, ValueError):
        return None


def _valid_share(a: np.ndarray) -> float:
    ok = np.isfinite(a) & (a >= BT_PHYSICAL_MIN_K) & (a <= BT_PHYSICAL_MAX_K)
    return float(ok.mean()) if a.size else 0.0


def build(
    sensor: str,
    f0: Frame,
    f2: Frame,
    f1: Frame | None,
    t1: datetime,
    gap_min: int,
    cadence_min: float,
    tolerance_min: float,
    crop: dict[str, Any],
    arrays: dict[str, np.ndarray | None],
) -> dict[str, Any]:
    frames = [frame_entry("T0", f0, sensor)]
    if f1 is not None:
        frames.append({**frame_entry("T1", f1, sensor), "kind": "observed (truth)"})
    frames.append(frame_entry("T2", f2, sensor))
    frames.insert(
        1,
        {
            "role": "T1 model",
            "kind": "synthesized",
            "timestamp": iso(t1),
            "granule": None,
            "file": None,
            "path": None,
        },
    )

    span = (f2.t - f0.t).total_seconds() / 60
    half = span / 2
    steps = [
        f"T0 is the local frame at {iso(f0.t)}.",
        f"T2 is the local frame {gap_min} min later, at {iso(f2.t)}.",
        f"T1 is the midpoint, {half:g} min after T0, at {iso(t1)}.",
        f"Truth exists because the {cadence_min:g}-min cadence has a scan at T1."
        if f1 is not None
        else f"No scan exists at T1 ({half:g} min is not a multiple of the {cadence_min:g}-min "
        "cadence, or the granule is missing), so the frame cannot be scored.",
        f"All frames are cut at the same {crop['size']} px window, origin row {crop['row']}, "
        f"column {crop['col']} of the {crop['frame_shape'][0]}x{crop['frame_shape'][1]} grid.",
    ]

    def check(name: str, ok: bool, detail: str) -> dict[str, Any]:
        return {"check": name, "ok": bool(ok), "detail": detail}

    checks = [
        check(
            "Gap",
            abs(span - gap_min) <= tolerance_min,
            f"T2 - T0 = {span:g} min, requested {gap_min} min (tolerance {tolerance_min:g} min)",
        ),
        check(
            "Cadence",
            abs(gap_min / cadence_min - round(gap_min / cadence_min)) < 1e-9,
            f"{gap_min} min is {gap_min / cadence_min:g} x the {cadence_min:g}-min cadence",
        ),
        check(
            "Same grid",
            f0.row.get("shape") == f2.row.get("shape"),
            f"T0 {f0.row.get('shape')}, T2 {f2.row.get('shape')}",
        ),
    ]
    for role, a in arrays.items():
        if a is None:
            continue
        share = _valid_share(a)
        checks.append(
            check(
                f"{role} BT range",
                share >= 0.99,
                f"{share:.1%} of crop pixels within {BT_PHYSICAL_MIN_K:g}-{BT_PHYSICAL_MAX_K:g} K",
            )
        )
    geos = (get_params().get("data", {}).get("geos") or {}).get(sensor)
    shape = tuple(crop["frame_shape"])
    g = geo.crop_geo(geos, shape, crop["row"], crop["col"], crop["size"])
    if g is not None:
        g["places"] = places.crop_places(geos, shape, crop["row"], crop["col"], crop["size"])
        on_disk = all(c is not None for c in g["corners"].values())
        checks.append(
            check(
                "On disk",
                on_disk,
                "all crop corners on the Earth's disk" if on_disk else "part of the crop is space",
            )
        )
    return {
        "sensor": sensor,
        "frames": frames,
        "triplet": {"rule": "T1 = T0 + (T2 - T0) / 2", "steps": steps, "truth": f1 is not None},
        "validation": checks,
        "geo": g,
    }


def build_upload(
    sensor: str | None,
    inputs: dict[str, dict[str, Any] | None],
    gap_min: int,
    crop: dict[str, Any],
    arrays: dict[str, np.ndarray | None],
) -> dict[str, Any]:
    """Uploads carry no index row: file names, formats and parsed timestamps stand in for one."""
    frames = []
    for role, meta in inputs.items():
        if meta is None:
            continue
        frames.append(
            {
                "role": role,
                "kind": "uploaded",
                "timestamp": meta.get("timestamp_guess"),
                "granule": meta.get("filename"),
                "file": meta.get("filename"),
                "path": None,
                "dataset": None,
                "format": meta.get("format"),
                "variable": meta.get("variable"),
                "shape": "x".join(str(x) for x in meta.get("shape", [])) or None,
            }
        )
    frames.insert(1, {"role": "T1 model", "kind": "synthesized", "timestamp": None})

    def check(name: str, ok: bool, detail: str) -> dict[str, Any]:
        return {"check": name, "ok": bool(ok), "detail": detail}

    checks = [
        check("Same grid", True, f"all frames {crop['frame_shape'][0]}x{crop['frame_shape'][1]}")
    ]
    t0, t2 = (inputs.get(k) or {} for k in ("T0", "T2"))
    if t0.get("timestamp_guess") and t2.get("timestamp_guess"):
        span = (
            datetime.fromisoformat(str(t2["timestamp_guess"]).replace("Z", "+00:00"))
            - datetime.fromisoformat(str(t0["timestamp_guess"]).replace("Z", "+00:00"))
        ).total_seconds() / 60
        checks.append(
            check(
                "Gap",
                abs(span - gap_min) <= 3,
                f"file times {span:g} min apart, gap set to {gap_min} min",
            )
        )
    else:
        checks.append(check("Gap", True, f"{gap_min} min as given; no timestamps in the files"))
    for role, a in arrays.items():
        if a is not None:
            share = _valid_share(a)
            checks.append(
                check(
                    f"{role} BT range",
                    share >= 0.99,
                    f"{share:.1%} of crop pixels within {BT_PHYSICAL_MIN_K:g}-{BT_PHYSICAL_MAX_K:g} K",
                )
            )
    geos = (get_params().get("data", {}).get("geos") or {}).get(sensor or "")
    full_disk = bool(geos) and any(
        crop["frame_shape"][0] * k == int(geos["native_px"]) for k in (1, 2, 4)
    )
    g = (
        geo.crop_geo(geos, tuple(crop["frame_shape"]), crop["row"], crop["col"], crop["size"])
        if full_disk
        else None
    )
    if g is not None:
        g["places"] = places.crop_places(
            geos, tuple(crop["frame_shape"]), crop["row"], crop["col"], crop["size"]
        )
    steps = [
        "T0 and T2 are the uploaded files; T1 model is synthesized at their midpoint.",
        "With a T1 upload the prediction is scored against it; without one it is not scored.",
        f"All frames are cut at the same {crop['size']} px window, origin row {crop['row']}, "
        f"column {crop['col']}.",
    ]
    if not full_disk:
        steps.append("No coordinates: the upload is not a full disk of a known sensor.")
    return {
        "sensor": sensor,
        "frames": frames,
        "triplet": {
            "rule": "T1 = T0 + (T2 - T0) / 2",
            "steps": steps,
            "truth": arrays.get("T1") is not None,
        },
        "validation": checks,
        "geo": g,
    }
