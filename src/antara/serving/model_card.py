"""Model card from the registered run and `params.yaml`; anything not logged is reported unknown."""

from __future__ import annotations

from typing import Any

from antara.serving import registry


def _name(sensor: str) -> str:
    labels = _params().get("data", {}).get("sensor_labels") or {}
    return str(labels.get(sensor, sensor))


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
            f"Lowest score: {_name(worst['sensor'])}, {worst['gap_min']} min gap "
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
                f"Accuracy falls with gap: {_name(sensor)} SSIM {lo['ssim']:.3f} at "
                f"{lo['gap_min']} min, {hi['ssim']:.3f} at {hi['gap_min']} min."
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
                    f"Below linear blend: {_name(r['sensor'])}, {r['gap_min']} min gap "
                    f"({'; '.join(losses)})."
                )

    measured = {r["sensor"] for r in scored}
    for sensor in sensors:
        if sensor not in measured:
            out.append(f"No test metrics for {_name(sensor)}.")
    if train_sensors:
        for sensor in sorted(measured - set(train_sensors)):
            out.append(f"{_name(sensor)} not in training data; its scores show transfer.")
    return out


def build_card(reg: dict[str, Any]) -> dict[str, Any]:
    """The contract's `card` from `registry.model_registry()` output plus `params.yaml`."""
    params = _params()
    data = params.get("data", {}) or {}
    sensors = [str(s) for s in data.get("sensors", []) or []]
    bands = data.get("bands", {}) or {}
    gaps = [int(g) for g in (params.get("triplets", {}) or {}).get("gap_strides_min", []) or []]
    promote = params.get("promote", {}) or {}

    rec = reg.get("registry") or None
    tags: dict[str, str] = dict(rec.get("tags") or {}) if rec else {}
    metrics: dict[str, float] = dict(rec.get("metrics") or {}) if rec else {}
    lineage: dict[str, str] = dict(reg.get("lineage") or {})
    train_sensors = [s for s in (tags.get("train_sensors") or "").split(",") if s] or None

    band_text = ", ".join(f"{_name(s)} {bands[s]}" for s in sensors if s in bands) or "none set"
    intended = (
        "Generates the intermediate TIR brightness-temperature frame between two consecutive "
        f"frames of one geostationary imager ({band_text}). For research and visualisation of "
        "densified imagery."
    )
    if train_sensors:
        intended += f" Trained on {', '.join(_name(t) for t in train_sensors)}."

    out_of_scope = [
        "Forecasting beyond T2.",
        "Sensors or bands not listed above.",
        f"Gaps above {max(gaps)} min (not evaluated)." if gaps else "Gaps not evaluated.",
        "Quantitative retrieval or operational warnings. Generated frames are not observations.",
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
        failure_modes = [f"Unknown: {reason}."]
    elif not per_sensor:
        failure_modes = ["Unknown: the run has no per-sensor test metrics."]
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
