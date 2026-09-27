"""Score a model on a fixed split, and compare two registered versions per sensor and gap.

Evaluation reuses the training code path (`FrameCache`, `TripletIndex`, `fixed_eval_set`,
`metrics.evaluate`) with the seeds `fit()` uses, so an `eval-*` run scores the same crops a
training run's `test/` metrics were computed on, as long as the cache has not changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from antara.models import registry as reg

# Seeds `antara.training.loop.fit` uses for its fixed evaluation crops.
SPLIT_SEEDS = {"val": 1, "test": 2}
# Metrics where lower is better; everything else (ssim, psnr, dice) is higher-is-better.
LOWER_IS_BETTER = {"l1_k", "rmse_k", "residual_k"}
# Differences smaller than this are ties, so float noise is never a regression.
TIE_EPS = 1e-6


def score_split(model: Any, cfg: Any, split: str, device: Any) -> dict[str, Any]:
    """Model and linear-blend metrics on `split`, per sensor and gap and as means."""
    from antara.training.data import FrameCache, TripletIndex, fixed_eval_set
    from antara.training.losses import LossComputer
    from antara.training.metrics import evaluate

    if split not in SPLIT_SEEDS:
        raise ValueError(f"split must be one of {sorted(SPLIT_SEEDS)}")
    manifest = cfg.cache_dir / "manifest.json"
    if not manifest.is_file():
        raise FileNotFoundError(f"no frame cache at {cfg.cache_dir}; run `antara features` first")
    cache = FrameCache(cfg.cache_dir)
    index = TripletIndex(cache, cfg)
    per_key = cfg.test_crops_per_key if split == "test" else cfg.val_crops_per_key
    sets = fixed_eval_set(cache, index, cfg, split, per_key, seed=SPLIT_SEEDS[split])
    if not sets:
        raise ValueError(f"no {split} triplets in the cache at {cfg.cache_dir}")
    losses = LossComputer(cfg.loss_weights)
    return {
        "model": evaluate(model, sets, device, cfg, losses),
        "baseline": evaluate(None, sets, device, cfg, losses),
        "crops": {f"{s}_gap{g}": len(c) for (s, g), c in sets.items()},
    }


# --------------------------------------------------------------------------- compare


@dataclass
class Side:
    alias: str
    version: str
    source: str
    run_id: str
    per_key: dict[tuple[str, int], float] = field(default_factory=dict)

    @property
    def mean(self) -> float | None:
        return float(np.mean(list(self.per_key.values()))) if self.per_key else None


def _per_key(metrics: dict[str, float], split: str, metric: str) -> dict[tuple[str, int], float]:
    pattern = re.compile(
        rf"^{re.escape(split)}/{re.escape(metric)}_(?P<s>[a-z0-9]+)_gap(?P<g>\d+)$"
    )
    out = {}
    for name, value in metrics.items():
        if (m := pattern.match(name)) and np.isfinite(value):
            out[(m["s"], int(m["g"]))] = float(value)
    return out


def side_for_alias(c: Any, exp_id: str, alias: str, metric: str, split: str = "test") -> Side:
    """The version's newest `eval-*` run on `split`, else its source run's test metrics."""
    from antara.config import get_settings

    name = get_settings().model_name
    mv = reg.version_for_alias(c, alias)
    version = str(mv.version)
    runs = c.search_runs(
        [exp_id],
        filter_string=(
            f"attributes.status = 'FINISHED' and tags.group = '{reg.EVALUATION_GROUP}' "
            f"and tags.model_name = '{name}' and tags.model_version = '{version}' "
            f"and tags.split = '{split}'"
        ),
        order_by=["attributes.end_time DESC"],
        max_results=1,
    )
    if runs:
        run = runs[0]
        return Side(
            alias,
            version,
            f"eval run {run.info.run_name}",
            run.info.run_id,
            _per_key(run.data.metrics, split, metric),
        )
    rid = reg.source_run_id(mv)
    run = c.get_run(rid)
    # A training run only logs `test/`, so a val comparison has nothing to fall back on.
    return Side(
        alias,
        version,
        f"training run {run.info.run_name} (no eval run yet)",
        rid,
        _per_key(run.data.metrics, split, metric),
    )


def compare_sides(
    challenger: Side,
    champion: Side,
    metric: str,
    require_no_sensor_regression: bool = True,
    min_value: float | None = None,
) -> dict[str, Any]:
    """Per key, per sensor and mean deltas (challenger - champion, sign-adjusted so > 0 is
    better), the regressions, and whether the challenger is better overall.
    """
    sign = -1.0 if metric in LOWER_IS_BETTER else 1.0
    keys = sorted(set(challenger.per_key) | set(champion.per_key))
    rows = []
    regressions: list[dict[str, Any]] = []
    for key in keys:
        a, b = challenger.per_key.get(key), champion.per_key.get(key)
        gain = None if a is None or b is None else sign * (a - b)
        rows.append(
            {"sensor": key[0], "gap_min": key[1], "challenger": a, "champion": b, "gain": gain}
        )
        if a is None and b is not None:
            regressions.append({"sensor": key[0], "gap_min": key[1], "reason": "missing"})

    sensors = sorted({k[0] for k in keys})
    per_sensor = []
    for sensor in sensors:
        shared = [
            k for k in keys if k[0] == sensor and k in challenger.per_key and k in champion.per_key
        ]
        if not shared:
            continue
        a = float(np.mean([challenger.per_key[k] for k in shared]))
        b = float(np.mean([champion.per_key[k] for k in shared]))
        gain = sign * (a - b)
        per_sensor.append({"sensor": sensor, "challenger": a, "champion": b, "gain": gain})
        if gain < -TIE_EPS:
            regressions.append({"sensor": sensor, "gap_min": None, "gain": gain, "reason": "worse"})

    shared = [k for k in keys if k in challenger.per_key and k in champion.per_key]
    mean_a = float(np.mean([challenger.per_key[k] for k in shared])) if shared else None
    mean_b = float(np.mean([champion.per_key[k] for k in shared])) if shared else None
    mean_gain = None if mean_a is None or mean_b is None else sign * (mean_a - mean_b)

    no_sensor_regression = not regressions
    better = mean_gain is not None and mean_gain > TIE_EPS
    if require_no_sensor_regression:
        better = better and no_sensor_regression
    if min_value is not None and mean_a is not None:
        better = better and sign * (mean_a - float(min_value)) >= 0
    return {
        "metric": metric,
        "challenger": {
            "alias": challenger.alias,
            "version": challenger.version,
            "source": challenger.source,
            "run_id": challenger.run_id,
        },
        "champion": {
            "alias": champion.alias,
            "version": champion.version,
            "source": champion.source,
            "run_id": champion.run_id,
        },
        "same_version": challenger.version == champion.version,
        "per_key": rows,
        "per_sensor": per_sensor,
        "mean": {"challenger": mean_a, "champion": mean_b, "gain": mean_gain},
        "no_sensor_regression": no_sensor_regression,
        "require_no_sensor_regression": require_no_sensor_regression,
        "regressions": regressions,
        "challenger_better": bool(better),
    }


def _fmt(v: float | None, digits: int = 4) -> str:
    return "-" if v is None else f"{v:.{digits}f}"


def comparison_table(result: dict[str, Any]) -> str:
    ch, cp = result["challenger"], result["champion"]
    lines = [
        f"metric: {result['metric']}  (gain > 0 means the challenger is better)",
        f"challenger {ch['alias']} v{ch['version']}: {ch['source']}",
        f"champion   {cp['alias']} v{cp['version']}: {cp['source']}",
        "",
        f"{'sensor':<10} {'gap':>4} {'challenger':>11} {'champion':>11} {'gain':>9}",
    ]
    for r in result["per_key"]:
        lines.append(
            f"{r['sensor']:<10} {r['gap_min']:>4} {_fmt(r['challenger']):>11} "
            f"{_fmt(r['champion']):>11} {_fmt(r['gain']):>9}"
        )
    for r in result["per_sensor"]:
        lines.append(
            f"{r['sensor']:<10} {'all':>4} {_fmt(r['challenger']):>11} "
            f"{_fmt(r['champion']):>11} {_fmt(r['gain']):>9}"
        )
    m = result["mean"]
    lines.append(
        f"{'mean':<10} {'':>4} {_fmt(m['challenger']):>11} {_fmt(m['champion']):>11} "
        f"{_fmt(m['gain']):>9}"
    )
    lines.append("")
    lines.append(f"no_sensor_regression: {result['no_sensor_regression']}")
    lines.append(
        f"challenger_better: {result['challenger_better']} (reported only; never promotes)"
    )
    return "\n".join(lines)
