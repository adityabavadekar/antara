"""Model card for /v1/model/info, derived only from the registered run and `params.yaml`.

Nothing here is written by hand about performance: per-sensor numbers are the run's logged test
metrics, failure modes are statements computed from those numbers, and anything the run did not
log is reported as unknown rather than filled in.
"""

from __future__ import annotations

from typing import Any

from antara.serving import registry


def _params() -> dict[str, Any]:
    from antara.config import get_params

    try:
        return get_params()
    except Exception:
        return {}


def _int(x: Any) -> int | None:
    try:
        return int(str(x))
    except (TypeError, ValueError):
        return None


def _per_sensor(metrics: dict[str, float]) -> list[dict[str, Any]]:
    keys = ("ssim", "l1_k", "blend_ssim", "blend_l1_k")
    return [
        {"sensor": row["sensor"], "gap_min": row["gap_min"], **{k: row.get(k) for k in keys}}
        for row in registry._per_key(metrics)
    ]


def _failure_modes(
    per_sensor: list[dict[str, Any]], sensors: list[str], train_sensors: list[str] | None
) -> list[str]:
    out: list[str] = []
    scored = [r for r in per_sensor if r["ssim"] is not None]
    if scored:
        worst = min(scored, key=lambda r: r["ssim"])
        l1 = f", L1 {worst['l1_k']:.2f} K" if worst["l1_k"] is not None else ""
        out.append(
            f"Weakest sensor x gap on the test split: {worst['sensor']} at {worst['gap_min']} min "
            f"(SSIM {worst['ssim']:.3f}{l1})."
        )

        # Largest SSIM loss from the shortest to the longest evaluated gap of a sensor.
        drops = []
        for sensor in sorted({r["sensor"] for r in scored}):
            rows = sorted((r for r in scored if r["sensor"] == sensor), key=lambda r: r["gap_min"])
            if len(rows) >= 2 and rows[0]["ssim"] > rows[-1]["ssim"]:
                drops.append((rows[0]["ssim"] - rows[-1]["ssim"], sensor, rows[0], rows[-1]))
        if drops:
            _, sensor, lo, hi = max(drops)
            out.append(
                f"Quality degrades with gap length: {sensor} SSIM falls from {lo['ssim']:.3f} at "
                f"{lo['gap_min']} min to {hi['ssim']:.3f} at {hi['gap_min']} min."
            )

        for r in scored:
            losses = []
            if r["blend_ssim"] is not None and r["ssim"] <= r["blend_ssim"]:
                losses.append(f"SSIM {r['ssim']:.3f} vs blend {r['blend_ssim']:.3f}")
            if (
                r["l1_k"] is not None
                and r["blend_l1_k"] is not None
                and r["l1_k"] >= r["blend_l1_k"]
            ):
                losses.append(f"L1 {r['l1_k']:.2f} K vs blend {r['blend_l1_k']:.2f} K")
            if losses:
                out.append(
                    f"Does not beat the linear blend on {r['sensor']} at {r['gap_min']} min "
                    f"({'; '.join(losses)})."
                )

    measured = {r["sensor"] for r in scored}
    for sensor in sensors:
        if sensor not in measured:
            out.append(f"No test metrics logged for {sensor}; performance there is unmeasured.")
    if train_sensors:
        for sensor in sorted(measured - set(train_sensors)):
            out.append(
                f"{sensor} was not in the training sensors ({', '.join(train_sensors)}); its "
                "scores measure transfer, not fit."
            )
    return out


def build_card(reg: dict[str, Any]) -> dict[str, Any]:
    """The contract's `card` from `registry.model_registry()` output plus `params.yaml`."""
    params = _params()
    data = params.get("data", {}) or {}
    sensors = [str(s) for s in data.get("sensors", []) or []]
    bands = data.get("bands", {}) or {}
    cadence = data.get("cadence_min", {}) or {}
    gaps = [int(g) for g in (params.get("triplets", {}) or {}).get("gap_strides_min", []) or []]
    promote = params.get("promote", {}) or {}

    rec = reg.get("registry") or None
    tags: dict[str, str] = dict(rec.get("tags") or {}) if rec else {}
    metrics: dict[str, float] = dict(rec.get("metrics") or {}) if rec else {}
    lineage: dict[str, str] = dict(reg.get("lineage") or {})
    train_sensors = [s for s in (tags.get("train_sensors") or "").split(",") if s] or None

    band_text = ", ".join(f"{s} {bands[s]}" for s in sensors if s in bands) or "unknown bands"
    cadence_text = ", ".join(f"{s} {cadence[s]} min" for s in sensors if s in cadence)
    intended = (
        "Synthesizing the thermal-infrared brightness-temperature frame midway between two "
        f"frames of the same geostationary sensor ({band_text}), to densify the native cadence "
        f"({cadence_text or 'unknown'}) for research and visualization."
    )
    if train_sensors:
        intended += f" Trained on: {', '.join(train_sensors)}."

    out_of_scope = [
        "Forecasting or extrapolation beyond T2: the model only interpolates between two "
        "observed frames.",
        f"Sensors or bands other than those listed ({', '.join(sensors) or 'none configured'}).",
        f"Gaps other than the evaluated strides ({', '.join(f'{g} min' for g in gaps) or 'none'}); "
        "longer gaps are not evaluated.",
        "Quantitative retrievals or operational warnings: synthesized frames are not "
        "observations and carry no calibration guarantee.",
    ]

    composition = []
    for sensor in sensors:
        composition.append(
            {
                "sensor": sensor,
                "frames": _int(lineage.get(f"{sensor}.frames")),
                "train_window": lineage.get(f"{sensor}.train_window"),
                "test_window": lineage.get(f"{sensor}.test_window"),
            }
        )

    per_sensor = _per_sensor(metrics)
    if rec is None:
        reason = reg.get("registry_reason") or "no registered model"
        failure_modes = [f"Unknown: {reason}, so no test metrics are available to derive them."]
    elif not per_sensor:
        failure_modes = [
            "Unknown: the registered run logged no per-sensor test metrics "
            "(test/<metric>_<sensor>_gap<g>)."
        ]
    else:
        failure_modes = _failure_modes(per_sensor, sensors, train_sensors)

    return {
        "intended_use": intended,
        "out_of_scope": out_of_scope,
        "data_composition": composition,
        "known_failure_modes": failure_modes,
        "promotion_floor": {
            "metric": promote.get("metric"),
            "min_value": promote.get("min_value"),
            "require_no_sensor_regression": bool(promote.get("require_no_sensor_regression")),
            "require_approval_tag": bool(promote.get("require_approval_tag")),
        },
        "per_sensor": per_sensor,
    }
