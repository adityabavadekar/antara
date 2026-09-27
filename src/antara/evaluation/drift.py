"""Data drift of the newest indexed frames against the training reference, and the retrain gate.

Computed from `index.csv` statistics only, so it costs no frame decode beyond the one INSAT frame
`routes_ops` reads to measure the off-disk share. The reference is every frame indexed up to the
end of the last FINISHED training run (what that model could have trained on); "recent" is every
frame after it. With no training run, the newest 24 h are compared with everything before.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from antara import monitoring
from antara.config import get_params

# `days_since_last_run` when no model was ever trained, so the cooldown gate passes.
NEVER_TRAINED_DAYS = 9999.0
RECENT_FALLBACK = timedelta(hours=24)
# A KS test on fewer per-frame values than this says nothing.
KS_MIN_SAMPLES = 5
SHADOW_REASON = "shadow SSIM is not measured yet (monitoring.shadow_ssim is not implemented)"


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)


def sensor_drift(sensor: str, since: datetime | None, mon: dict[str, Any]) -> dict[str, Any]:
    """Z-tests (and KS on per-frame mean BT) of recent index rows against the reference rows."""
    from antara.data.eda import read_index
    from antara.serving import routes_ops

    path = routes_ops._index_path(sensor)
    rows = read_index(path)
    out: dict[str, Any] = {"sensor": sensor, "frames": len(rows), "tests": [], "drifted": False}
    if not rows:
        out["reason"] = f"no index at {path}"
        return out
    cut = since if since is not None else _aware(rows[-1]["timestamp"]) - RECENT_FALLBACK
    ref_rows = [r for r in rows if _aware(r["timestamp"]) <= cut]
    cur_rows = [r for r in rows if _aware(r["timestamp"]) > cut]
    out.update({"reference_frames": len(ref_rows), "recent_frames": len(cur_rows)})
    if not ref_rows or not cur_rows:
        out["reason"] = "no reference frames" if not ref_rows else "no recent frames"
        return out

    insat = routes_ops._is_insat(sensor)
    f0 = routes_ops._offdisk_fraction(sensor, rows) if insat else 0.0

    def stats(rs: list[dict]) -> np.ndarray:
        a = np.array(
            [
                routes_ops._space_corrected(r, f0)
                if insat
                else (r["bt_mean"], r["bt_std"], r["cloud_fraction_240k"])
                for r in rs
            ],
            dtype=np.float64,
        )
        return a[np.isfinite(a).all(axis=1)]

    ref, cur = stats(ref_rows), stats(cur_rows)
    if not len(ref) or not len(cur):
        out["reason"] = "no finite index statistics"
        return out
    reference = {
        "bt_mean": (float(ref[:, 0].mean()), float(ref[:, 0].std())),
        "cloud_fraction": (float(ref[:, 2].mean()), float(ref[:, 2].std())),
    }
    current = {"bt_mean": float(cur[:, 0].mean()), "cloud_fraction": float(cur[:, 2].mean())}
    tests = monitoring.prediction_drift(current, reference)
    if str(mon.get("drift_test", "ks")) == "ks":
        if len(ref) >= KS_MIN_SAMPLES and len(cur) >= KS_MIN_SAMPLES:
            ks = monitoring.ks_drift(
                ref[:, 0],
                cur[:, 0],
                float(mon.get("drift_p_threshold", 0.01)),
                int(mon.get("ks_sample_size", 20_000)),
            )
            tests.append(
                monitoring.DriftResult(
                    "ks_frame_bt_mean",
                    ks.statistic,
                    ks.threshold,
                    ks.drifted,
                    ks.p_value,
                    ks.n_reference,
                    ks.n_current,
                )
            )
        else:
            out["ks_reason"] = f"KS needs >= {KS_MIN_SAMPLES} frames on each side"
    out["reference"] = {k: {"mean": m, "spread": s} for k, (m, s) in reference.items()}
    out["current"] = current
    out["tests"] = tests
    out["drifted"] = any(t.drifted for t in tests)
    return out


def _test_json(t: monitoring.DriftResult) -> dict[str, Any]:
    def num(x: float | None) -> float | None:
        return None if x is None or not math.isfinite(x) else round(float(x), 6)

    out: dict[str, Any] = {
        "name": t.name,
        "statistic": num(t.statistic),
        "threshold": t.threshold,
        "drifted": bool(t.drifted),
    }
    if t.p_value is not None:
        out["p_value"] = num(t.p_value)
    return out


def drift_report(now: datetime | None = None) -> dict[str, Any]:
    """Everything the `retrain` DAG gates on, plus the per-sensor evidence."""
    from antara.models import registry as reg
    from antara.serving import routes_ops

    params = get_params()
    retrain = params.get("retrain") or {}
    mon = params.get("monitor") or {}
    sensors = list((params.get("data") or {}).get("sensors") or [])
    now = now or datetime.now(UTC)

    last: dict[str, Any] | None = None
    mlflow_error = None
    try:
        c = reg.client()
        run = reg.last_training_run(c, reg.experiment_id(c))
        if run is not None:
            last = {
                "run_id": run.info.run_id,
                "name": run.info.run_name,
                "end_time": datetime.fromtimestamp(run.info.end_time / 1000, tz=UTC).isoformat(),
            }
    except Exception as exc:
        mlflow_error = f"{type(exc).__name__}: {exc}".splitlines()[0][:300]

    since = datetime.fromisoformat(last["end_time"]) if last else None
    per_sensor = [sensor_drift(s, since, mon) for s in sensors]
    drift_tests = [
        monitoring.DriftResult(f"{p['sensor']}/{t.name}", t.statistic, t.threshold, t.drifted)
        for p in per_sensor
        for t in p["tests"]
    ]
    new_frames = routes_ops._count_new_frames(sensors, since)
    if mlflow_error:
        # Unknown is not "never": hold the cooldown shut rather than retrain on a guess.
        days = 0.0
    elif since is None:
        days = NEVER_TRAINED_DAYS
    else:
        days = round((now - since).total_seconds() / 86400.0, 3)

    min_new = int(retrain.get("min_new_frames", 2000))
    cooldown = float(retrain.get("cooldown_days", 7))
    ssim_floor = float(
        retrain.get("ssim_floor", (params.get("promote") or {}).get("min_value") or 0.0)
    )
    trigger, reason = monitoring.retrain_decision(
        drift_tests, None, ssim_floor, min_new, new_frames
    )
    cooled = days >= cooldown
    if trigger and not cooled:
        reason = f"{reason}; but only {days:g} days since the last run (< {cooldown:g})"
    if mlflow_error:
        reason = f"{reason} (MLflow unavailable: {mlflow_error})"

    signals = {"drift": any(t.drifted for t in drift_tests), "ssim_floor_breach": False}
    report: dict[str, Any] = {
        "new_frames": new_frames,
        "days_since_last_run": days,
        **{t: bool(signals.get(t, False)) for t in retrain.get("trigger_on") or []},
        "drift": signals["drift"],
        "ssim_floor_breach": False,
        "ssim_floor_breach_reason": SHADOW_REASON,
        "decision": {"retrain": bool(trigger and cooled), "reason": reason},
        "min_new_frames": min_new,
        "cooldown_days": cooldown,
        "last_training_run": last,
        "recent_window": "since the last training run" if since else "newest 24 h per sensor",
        "mlflow_error": mlflow_error,
        "sensors": [
            {
                **{k: v for k, v in p.items() if k != "tests"},
                "tests": [_test_json(t) for t in p["tests"]],
            }
            for p in per_sensor
        ],
    }
    return report


def report_text(r: dict[str, Any]) -> str:
    last = r["last_training_run"]
    lines = [
        "last training run: "
        + (f"{last['name']} ({last['run_id']}) ended {last['end_time']}" if last else "none"),
        f"recent window: {r['recent_window']}",
    ]
    if r.get("mlflow_error"):
        lines.append(f"MLflow unavailable: {r['mlflow_error']}")
    for s in r["sensors"]:
        head = (
            f"{s['sensor']}: {s.get('reference_frames', 0)} reference / "
            f"{s.get('recent_frames', 0)} recent frames"
        )
        lines.append(head + ("  DRIFT" if s["drifted"] else ""))
        if s.get("reason"):
            lines.append(f"  {s['reason']}")
        for t in s["tests"]:
            p = f" p={t['p_value']:.3g}" if t.get("p_value") is not None else ""
            stat = "nan" if t["statistic"] is None else f"{t['statistic']:.3f}"
            lines.append(
                f"  {t['name']:<18} {stat:>8} (threshold {t['threshold']:g}){p}"
                + ("  drifted" if t["drifted"] else "")
            )
    lines += [
        f"drift: {r['drift']}",
        f"ssim_floor_breach: False ({r['ssim_floor_breach_reason']})",
        f"new frames since last run: {r['new_frames']} (min {r['min_new_frames']})",
        f"days since last run: {r['days_since_last_run']:g} (cooldown {r['cooldown_days']:g})",
        f"retrain: {r['decision']['retrain']} ({r['decision']['reason']})",
    ]
    return "\n".join(lines)
