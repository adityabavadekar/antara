"""Read-only MLflow queries for the API: model registry, evaluation runs, last training run.

Fail-soft by design. Every query is wrapped, times out fast and is cached for `CACHE_TTL_S`, so
an unreachable tracking server costs one short failure per minute and the API still answers 200
with `available: false` and a reason. Nothing here ever writes to MLflow.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from antara.config import get_settings

log = logging.getLogger(__name__)

CACHE_TTL_S = 60.0
# A failure is cached for less time than a success, so recovery shows up quickly.
FAILURE_TTL_S = 15.0

BASELINE_RUN_NAME = "baseline-linear-blend"
BASELINE_MODEL_TAG = "linear-blend"
MAX_VERSIONS = 20
MAX_RUNS = 500

# Run bookkeeping tags that are not lineage (the rest of the non-`mlflow.` tags are).
_NON_LINEAGE_TAGS = {
    "model",
    "group",
    "best_epoch",
    "grad_check_nonfinite_terms",
    "early_stopped_at_epoch",
}

_PER_KEY = re.compile(
    r"^(?P<prefix>test|test_baseline)/(?P<metric>.+)_(?P<sensor>[a-z0-9]+)_gap(?P<gap>\d+)$"
)


class RegistryUnavailableError(Exception):
    """MLflow could not answer; the message is the human reason."""


def _configure_env() -> None:
    """Short timeouts, and credentials from `.env` exported where MLflow itself reads them."""
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "5")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    settings = get_settings()
    if settings.mlflow_tracking_username and settings.mlflow_tracking_password:
        os.environ.setdefault("MLFLOW_TRACKING_USERNAME", settings.mlflow_tracking_username)
        os.environ.setdefault("MLFLOW_TRACKING_PASSWORD", settings.mlflow_tracking_password)


def _client() -> Any:
    _configure_env()
    from mlflow import MlflowClient

    return MlflowClient(tracking_uri=get_settings().mlflow_tracking_uri)


# --------------------------------------------------------------------------- cache

_cache_lock = threading.Lock()
_cache: dict[tuple, tuple[float, Any]] = {}


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cached(key: tuple, fn: Callable[[], Any]) -> Any:
    """Return `fn()` cached per key. `RegistryUnavailableError` is cached too, as a failure."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] > now:
            value = hit[1]
            if isinstance(value, RegistryUnavailableError):
                raise value
            return value
    try:
        value = fn()
        ttl = CACHE_TTL_S
    except RegistryUnavailableError as exc:
        value, ttl = exc, FAILURE_TTL_S
    except Exception as exc:  # anything MLflow or the network throws
        log.warning("mlflow query %s failed: %s", key[0], exc)
        value, ttl = (
            RegistryUnavailableError(f"MLflow unreachable or failed: {_short(exc)}"),
            FAILURE_TTL_S,
        )
    with _cache_lock:
        _cache[key] = (time.monotonic() + ttl, value)
    if isinstance(value, RegistryUnavailableError):
        raise value
    return value


def _short(exc: BaseException, limit: int = 200) -> str:
    text = f"{type(exc).__name__}: {exc}".splitlines()[0]
    return text[:limit]


def _key(name: str) -> tuple:
    s = get_settings()
    return (name, s.mlflow_tracking_uri, s.mlflow_experiment, s.model_name, s.model_alias)


# --------------------------------------------------------------------------- helpers


def iso_ms(ms: int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC).isoformat()


def _is_not_found(exc: Exception) -> bool:
    code = getattr(exc, "error_code", "") or ""
    return "RESOURCE_DOES_NOT_EXIST" in str(code) or "RESOURCE_DOES_NOT_EXIST" in str(exc)


def _experiment_id(client: Any) -> str:
    name = get_settings().mlflow_experiment
    exp = client.get_experiment_by_name(name)
    if exp is None:
        raise RegistryUnavailableError(f"experiment '{name}' not found in MLflow")
    return exp.experiment_id


def _finished_runs(client: Any) -> list[Any]:
    return client.search_runs(
        [_experiment_id(client)],
        filter_string="attributes.status = 'FINISHED'",
        max_results=MAX_RUNS,
        order_by=["attributes.start_time DESC"],
    )


def _test_metrics(metrics: dict[str, float]) -> dict[str, float]:
    return {k: v for k, v in metrics.items() if k.startswith(("test/", "test_baseline/"))}


def _lineage(tags: dict[str, str]) -> dict[str, str]:
    return {
        k: v
        for k, v in sorted(tags.items())
        if not k.startswith("mlflow.") and k not in _NON_LINEAGE_TAGS
    }


def _per_key(metrics: dict[str, float]) -> list[dict[str, Any]]:
    rows: dict[tuple[str, int], dict[str, Any]] = {}
    for name, value in metrics.items():
        m = _PER_KEY.match(name)
        if m is None:
            continue
        sensor, gap = m["sensor"], int(m["gap"])
        row = rows.setdefault((sensor, gap), {"sensor": sensor, "gap_min": gap})
        metric = m["metric"] if m["prefix"] == "test" else f"blend_{m['metric']}"
        row[metric] = value
    return [rows[k] for k in sorted(rows)]


def _run_summary(run: Any) -> dict[str, Any]:
    tags, metrics = run.data.tags, run.data.metrics
    return {
        "run_id": run.info.run_id,
        "name": run.info.run_name,
        "group": tags.get("group"),
        "note": tags.get("mlflow.note.content"),
        "model": tags.get("model"),
        "start_time": iso_ms(run.info.start_time),
        "end_time": iso_ms(run.info.end_time),
        "train_sensors": tags.get("train_sensors"),
        "best_epoch": tags.get("best_epoch"),
        "test": {
            k[len("test/") :]: v
            for k, v in sorted(metrics.items())
            if k.startswith("test/") and k.endswith("_mean")
        },
        "per_key": _per_key(metrics),
    }


def _is_baseline(run: Any) -> bool:
    return (
        run.info.run_name == BASELINE_RUN_NAME or run.data.tags.get("model") == BASELINE_MODEL_TAG
    )


def _is_training_run(run: Any) -> bool:
    tags = run.data.tags
    return tags.get("model") != BASELINE_MODEL_TAG and tags.get("group") != "eda"


# --------------------------------------------------------------------------- queries


def evaluation_runs() -> dict[str, Any]:
    """Finished runs with test metrics, newest first, and the baseline run separately."""
    experiment = get_settings().mlflow_experiment

    def fetch() -> dict[str, Any]:
        runs = [
            r
            for r in _finished_runs(_client())
            if any(k.startswith("test/") for k in r.data.metrics)
        ]
        baseline = next((r for r in runs if _is_baseline(r)), None)
        return {
            "available": True,
            "experiment": experiment,
            "runs": [_run_summary(r) for r in runs if not _is_baseline(r)],
            "baseline": _run_summary(baseline) if baseline is not None else None,
        }

    try:
        return _cached(_key("evaluation_runs"), fetch)
    except RegistryUnavailableError as exc:
        return {
            "available": False,
            "reason": str(exc),
            "experiment": experiment,
            "runs": [],
            "baseline": None,
        }


def last_training_run() -> dict[str, Any] | None:
    """The most recently ended FINISHED training run (not baseline, not EDA), or None.

    Raises `RegistryUnavailableError` when MLflow cannot answer, so callers can tell "never trained"
    from "cannot know".
    """

    def fetch() -> dict[str, Any] | None:
        runs = [r for r in _finished_runs(_client()) if _is_training_run(r) and r.info.end_time]
        if not runs:
            return None
        run = max(runs, key=lambda r: r.info.end_time)
        return {
            "run_id": run.info.run_id,
            "name": run.info.run_name,
            "end_time": iso_ms(run.info.end_time),
        }

    return _cached(_key("last_training_run"), fetch)


def model_registry() -> dict[str, Any]:
    """Registered model detail for the alias, its versions and lineage.

    Always returns the keys `registry`, `versions`, `lineage`; when MLflow is unreachable or the
    model/alias is missing, `registry` is None and `registry_reason` says why.
    """
    settings = get_settings()
    name, alias = settings.model_name, settings.model_alias

    def fetch() -> dict[str, Any]:
        client = _client()
        try:
            model = client.get_registered_model(name)
        except Exception as exc:
            if _is_not_found(exc):
                return {
                    "registry": None,
                    "registry_reason": f"model '{name}' is not registered in MLflow",
                    "versions": [],
                    "lineage": None,
                }
            raise
        run_cache: dict[str, Any] = {}

        def run_of(run_id: str | None) -> Any:
            if not run_id:
                return None
            if run_id not in run_cache:
                try:
                    run_cache[run_id] = client.get_run(run_id)
                except Exception as exc:
                    log.warning("mlflow get_run %s failed: %s", run_id, exc)
                    run_cache[run_id] = None
            return run_cache[run_id]

        # Search results do not carry aliases; the registered model does, as {alias: version}.
        alias_map = dict(getattr(model, "aliases", None) or {})
        by_version: dict[str, list[str]] = {}
        for a, v in sorted(alias_map.items()):
            by_version.setdefault(str(v), []).append(a)
        mvs = client.search_model_versions(f"name='{name}'", max_results=MAX_VERSIONS)
        mvs = sorted(mvs, key=lambda v: int(v.version), reverse=True)
        versions = []
        for mv in mvs:
            run = run_of(mv.run_id)
            metrics = run.data.metrics if run is not None else {}
            versions.append(
                {
                    "version": str(mv.version),
                    "aliases": by_version.get(str(mv.version), []),
                    "run_id": mv.run_id,
                    "run_name": run.info.run_name if run is not None else None,
                    "created": iso_ms(mv.creation_timestamp),
                    "status": mv.status,
                    "test_ssim_mean": metrics.get("test/ssim_mean"),
                    "test_l1_k_mean": metrics.get("test/l1_k_mean"),
                }
            )

        if alias not in alias_map:
            return {
                "registry": None,
                "registry_reason": f"model '{name}' has no version with alias '{alias}'",
                "versions": versions,
                "lineage": None,
            }
        mv = client.get_model_version(name, str(alias_map[alias]))
        run = run_of(mv.run_id)
        tags = dict(run.data.tags) if run is not None else {}
        registry = {
            "version": str(mv.version),
            "run_id": mv.run_id,
            "run_name": run.info.run_name if run is not None else None,
            "created": iso_ms(mv.creation_timestamp),
            "tags": {**tags, **dict(mv.tags or {})},
            "params": dict(run.data.params) if run is not None else {},
            "metrics": _test_metrics(dict(run.data.metrics)) if run is not None else {},
        }
        return {
            "registry": registry,
            "registry_reason": None,
            "versions": versions,
            "lineage": _lineage(tags) if run is not None else None,
        }

    try:
        return _cached(_key("model_registry"), fetch)
    except RegistryUnavailableError as exc:
        return {"registry": None, "registry_reason": str(exc), "versions": [], "lineage": None}
