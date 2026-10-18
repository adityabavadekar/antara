"""Read-only, fail-soft MLflow queries: short timeouts, cached, `available: false` on failure."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from antara.config import get_settings, public_url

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


_cache_lock = threading.Lock()
_cache: dict[tuple, tuple[float, Any]] = {}


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _cached(key: tuple, fn: Callable[[], Any]) -> Any:
    """`fn()` cached per key: process dict, then Redis (successes only); failures are cached too."""
    from antara.serving import cache

    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] > now:
            value = hit[1]
            if isinstance(value, RegistryUnavailableError):
                raise value
            return value
    redis_key = cache.make_key("mlflow", {"query": list(key)})
    found, stored = cache.get_json("mlflow", redis_key)
    if found and isinstance(stored, dict) and "v" in stored:
        with _cache_lock:
            _cache[key] = (time.monotonic() + CACHE_TTL_S, stored["v"])
        return stored["v"]
    try:
        value = fn()
        ttl = CACHE_TTL_S
        cache.set_json("mlflow", redis_key, {"v": value}, CACHE_TTL_S)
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


def cached(name: str, fn: Callable[[], Any]) -> Any:
    return _cached(_key(name), fn)


def _short(exc: BaseException, limit: int = 200) -> str:
    text = f"{type(exc).__name__}: {exc}".splitlines()[0]
    return text[:limit]


def _key(name: str) -> tuple:
    s = get_settings()
    return (name, s.mlflow_tracking_uri, s.mlflow_experiment, s.model_name, s.model_alias)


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


# Runs that score or describe data and models rather than train one.
NON_TRAINING_GROUPS = {"eda", "evaluation", "explainability"}


def _is_training_run(run: Any) -> bool:
    tags = run.data.tags
    return tags.get("model") != BASELINE_MODEL_TAG and tags.get("group") not in NON_TRAINING_GROUPS


def explanation() -> dict[str, Any]:
    """The newest `explainability` run's SHAP importance and LIME cases, from its artifact."""

    def fetch() -> dict[str, Any]:
        import json
        import tempfile

        client = _client()
        runs = client.search_runs(
            [_experiment_id(client)],
            filter_string="attributes.status = 'FINISHED' and tags.group = 'explainability'",
            max_results=50,
            order_by=["attributes.start_time DESC"],
        )
        if not runs:
            return {"available": False, "reason": "no explainability run yet: `antara explain`"}
        # Prefer the run that explains the version being served.
        s = get_settings()
        served = None
        try:
            mv = client.get_model_version_by_alias(s.model_name, s.model_alias)
            served = f"{s.model_name}:v{mv.version}"
        except Exception:
            pass
        run = next(
            (r for r in runs if served and r.data.tags.get("model_version") == served), runs[0]
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = client.download_artifacts(run.info.run_id, "explain/attribution.json", tmp)
            body = json.loads(Path(path).read_text())
        return {
            "available": True,
            **body,
            "run_id": run.info.run_id,
            "run_name": run.info.run_name,
            "model_version": run.data.tags.get("model_version"),
            "split": run.data.tags.get("split"),
            "logged_at": iso_ms(run.info.end_time),
            "mlflow_run_url": run_url(run.info.experiment_id, run.info.run_id),
        }

    try:
        return _cached(_key("explanation"), fetch)
    except RegistryUnavailableError as exc:
        return {"available": False, "reason": str(exc)}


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
    """Newest FINISHED training run or None; raises `RegistryUnavailableError` if MLflow can't say."""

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
    """Alias detail, versions and lineage; on failure `registry` is None with `registry_reason`."""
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
            "experiment_id": run.info.experiment_id if run is not None else None,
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


ACTIVITY_MAX_RUNS = 200
_RUN_STATUS = {"FINISHED": "ok", "FAILED": "failed", "RUNNING": "running", "KILLED": "failed"}
_RUN_VERB = {
    "FINISHED": "finished",
    "FAILED": "failed",
    "RUNNING": "running",
    "KILLED": "killed",
    "SCHEDULED": "scheduled",
}


def _iso_z(ms: int | None) -> str | None:
    t = iso_ms(ms)
    return t.replace("+00:00", "Z") if t else None


def run_url(experiment_id: str | None, run_id: str | None) -> str | None:
    base = public_url(get_settings().mlflow_public_url)
    if base is None or not experiment_id or not run_id:
        return None
    return f"{base}/#/experiments/{experiment_id}/runs/{run_id}"


def model_version_url(name: str, version: str | None) -> str | None:
    base = public_url(get_settings().mlflow_public_url)
    if base is None or not version:
        return None
    return f"{base}/#/models/{name}/versions/{version}"


def _fmt(x: float | None, nd: int = 3) -> str | None:
    return None if x is None else f"{x:.{nd}f}"


def _activity_items() -> list[dict[str, Any]]:
    """Runs, model versions and current aliases, newest first (uncached)."""
    settings = get_settings()
    client = _client()
    exp_id = _experiment_id(client)
    runs = client.search_runs(
        [exp_id], max_results=ACTIVITY_MAX_RUNS, order_by=["attributes.start_time DESC"]
    )
    names: dict[str, str] = {}
    items: list[dict[str, Any]] = []
    for run in runs:
        info, tags, metrics = run.info, run.data.tags, run.data.metrics
        names[info.run_id] = info.run_name
        status = str(info.status)
        ended = status in ("FINISHED", "FAILED", "KILLED") and info.end_time
        t = info.end_time if ended else info.start_time
        detail = []
        if (ssim := metrics.get("test/ssim_mean")) is not None:
            detail.append(f"test SSIM {_fmt(ssim)}")
        if tags.get("group"):
            detail.append(f"group {tags['group']}")
        if status == "RUNNING" and (ep := tags.get("best_epoch")):
            detail.append(f"best epoch so far {ep}")
        items.append(
            {
                "t": _iso_z(t),
                "kind": "run",
                "title": f"{info.run_name or info.run_id[:8]} {_RUN_VERB.get(status, status.lower())}",
                "detail": " · ".join(detail) or None,
                "status": _RUN_STATUS.get(status, "info"),
                "link": run_url(exp_id, info.run_id),
            }
        )

    name = settings.model_name
    try:
        model = client.get_registered_model(name)
    except Exception as exc:
        if _is_not_found(exc):
            return _sorted(items)
        raise
    mvs = client.search_model_versions(f"name='{name}'", max_results=MAX_VERSIONS)
    by_version = {str(mv.version): mv for mv in mvs}
    for mv in mvs:
        run_name = names.get(mv.run_id)
        items.append(
            {
                "t": _iso_z(mv.creation_timestamp),
                "kind": "model_version",
                "title": f"{name} v{mv.version} registered",
                "detail": f"from run {run_name or (mv.run_id or '')[:8] or 'unknown'}",
                "status": "info",
                "link": model_version_url(name, str(mv.version)),
            }
        )
    for alias, version in sorted((getattr(model, "aliases", None) or {}).items()):
        mv = by_version.get(str(version))
        # MLflow records no alias-move time; the version's last update is the closest moment.
        stamp = getattr(mv, "last_updated_timestamp", None) if mv is not None else None
        items.append(
            {
                "t": _iso_z(stamp),
                "kind": "alias",
                "title": f"@{alias} → v{version}",
                "detail": "current alias (MLflow does not record when it moved; time is the "
                "version's last update)",
                "status": "info",
                "link": model_version_url(name, str(version)),
            }
        )
    return _sorted(items)


def _sorted(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda i: i["t"] or "", reverse=True)


def activity(limit: int = 20) -> dict[str, Any]:
    """Newest-first feed of MLflow runs, registered versions and current aliases."""
    try:
        items = _cached((*_key("activity"), get_settings().mlflow_public_url), _activity_items)
    except RegistryUnavailableError as exc:
        return {"available": False, "reason": str(exc), "items": []}
    return {"available": True, "items": items[:limit]}
