"""Findings stated in words, derived from the served model's test metrics and the corpus index.

Every sentence is computed from data at request time; nothing here is a fixed claim.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter

from antara.config import get_params
from antara.serving import cache, registry

INSIGHTS_TTL_S = 120.0


def _label(sensor: str) -> str:
    return str((get_params().get("data", {}).get("sensor_labels") or {}).get(sensor, sensor))


def _item(id_: str, title: str, text: str, tone: str = "info", **evidence: Any) -> dict[str, Any]:
    return {"id": id_, "title": title, "text": text, "tone": tone, "evidence": evidence}


def model_findings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """From per sensor x gap rows with ssim, l1_k, blend_ssim, blend_l1_k."""
    scored = [r for r in rows if r.get("ssim") is not None and r.get("blend_ssim") is not None]
    if not scored:
        return []
    out = []
    wins = [r for r in scored if r["ssim"] > r["blend_ssim"]]
    mean_gain = sum(r["ssim"] - r["blend_ssim"] for r in scored) / len(scored)
    out.append(
        _item(
            "beats-blend",
            "Against the linear blend",
            f"The model beats (T0 + T2) / 2 on {len(wins)} of {len(scored)} sensor-gap cases, "
            f"by {mean_gain:+.3f} SSIM on average.",
            "good" if len(wins) == len(scored) else "warn",
            wins=len(wins),
            cases=len(scored),
            mean_ssim_gain=round(mean_gain, 4),
        )
    )
    best = max(scored, key=lambda r: r["ssim"] - r["blend_ssim"])
    out.append(
        _item(
            "largest-gain",
            "Where motion modelling pays most",
            f"{_label(best['sensor'])} at {best['gap_min']} min: SSIM {best['ssim']:.3f} against "
            f"{best['blend_ssim']:.3f} for the blend ({best['ssim'] - best['blend_ssim']:+.3f}). "
            "Longer gaps move clouds further, which a blend smears and the model partly recovers.",
            "good",
            sensor=best["sensor"],
            gap_min=best["gap_min"],
        )
    )
    worst = min(scored, key=lambda r: r["ssim"])
    out.append(
        _item(
            "hardest-case",
            "Hardest case",
            f"{_label(worst['sensor'])} at {worst['gap_min']} min has the lowest SSIM "
            f"({worst['ssim']:.3f}, error {worst['l1_k']:.2f} K). Treat frames from this setting "
            "with most caution.",
            "warn",
            sensor=worst["sensor"],
            gap_min=worst["gap_min"],
        )
    )
    by_sensor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in scored:
        by_sensor[r["sensor"]].append(r)
    for sensor, rs in sorted(by_sensor.items()):
        rs = sorted(rs, key=lambda r: r["gap_min"])
        if len(rs) < 2 or rs[0].get("l1_k") is None or rs[-1].get("l1_k") is None:
            continue
        lo, hi = rs[0], rs[-1]
        per20 = (hi["l1_k"] - lo["l1_k"]) / ((hi["gap_min"] - lo["gap_min"]) / 20)
        out.append(
            _item(
                f"degradation-{sensor}",
                f"{_label(sensor)}: error against gap",
                f"Mean error rises from {lo['l1_k']:.2f} K at {lo['gap_min']} min to "
                f"{hi['l1_k']:.2f} K at {hi['gap_min']} min, about {per20:+.2f} K per extra "
                "20 min of gap.",
                "info",
                sensor=sensor,
                k_per_20_min=round(per20, 3),
            )
        )
    single = [s for s, rs in by_sensor.items() if len(rs) == 1]
    for sensor in single:
        r = by_sensor[sensor][0]
        out.append(
            _item(
                f"single-gap-{sensor}",
                f"{_label(sensor)}: one testable gap",
                f"Only the {r['gap_min']} min gap can be scored: a truth frame must exist at the "
                f"midpoint, which the sensor's cadence allows only there. Error {r['l1_k']:.2f} K "
                f"against {r['blend_l1_k']:.2f} K for the blend.",
                "info",
                sensor=sensor,
            )
        )
    return out


def corpus_findings(sensors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    live = [s for s in sensors if s.get("available") and s.get("frames")]
    if not live:
        return []
    out = []
    total = sum(int(s["frames"]) for s in live)
    span = max(float(s.get("span_hours") or 0) for s in live)
    out.append(
        _item(
            "corpus-size",
            "Corpus",
            f"{total:,} frames from {len(live)} sensors, spanning up to {span / 24:.1f} days. "
            "One season only, so performance on other regimes is untested.",
            "info",
            frames=total,
        )
    )
    worst = min(live, key=lambda s: float(s.get("completeness") or 0))
    if float(worst.get("completeness") or 1) < 0.98:
        gaps = worst.get("gaps") or []
        longest = max((g.get("minutes", 0) for g in gaps), default=0) if gaps else 0
        out.append(
            _item(
                "completeness",
                "Missing scans",
                f"{_label(worst['sensor'])} is {float(worst['completeness']):.1%} complete "
                f"({worst.get('missing_frames', 0)} scans missing"
                + (f", longest gap {longest / 60:.1f} h" if longest else "")
                + "). Each missing scan removes up to three triplets.",
                "warn",
                sensor=worst["sensor"],
            )
        )
    cloud = sorted(
        (s for s in live if s.get("cloud_fraction_240k") is not None),
        key=lambda s: s["cloud_fraction_240k"],
    )
    if len(cloud) >= 2:
        lo, hi = cloud[0], cloud[-1]
        out.append(
            _item(
                "cloudiness",
                "Scene contrast between sensors",
                f"{_label(hi['sensor'])} scenes are the cloudiest ({hi['cloud_fraction_240k']:.0%} of "
                f"pixels colder than 240 K) and {_label(lo['sensor'])} the clearest "
                f"({lo['cloud_fraction_240k']:.0%}). Cloudier scenes have more moving structure "
                "and are harder to interpolate.",
                "info",
            )
        )
    return out


def build() -> dict[str, Any]:
    from antara.serving.routes_corpus import _coverage

    reg = registry.model_registry()
    rec = reg.get("registry") or {}
    rows = registry._per_key(dict(rec.get("metrics") or {}))
    try:
        sensors = _coverage().get("sensors") or []
    except Exception:
        sensors = []
    return {
        "model": model_findings(rows),
        "corpus": corpus_findings(sensors),
        "model_version": rec.get("version"),
        "run_name": rec.get("run_name"),
    }


router = APIRouter(tags=["insights"])


@router.get("/v1/insights", response_model=None)
def insights():
    return cache.json_response(None, "insights", {"v": 1}, INSIGHTS_TTL_S, build)
