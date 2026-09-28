"""Platform endpoints: public links, a Prometheus-backed health summary, and MLflow activity.

All fail soft: an unset or unreachable Prometheus or MLflow gives `available: false` and a
reason, never made-up numbers.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from fastapi import APIRouter, Query

from antara.config import get_settings, public_url
from antara.serving import registry

log = logging.getLogger(__name__)

router = APIRouter(tags=["platform"])

PROM_TIMEOUT_S = 5.0
HEALTH_TTL_S = 15.0
WINDOW = "5m"
# Scrape job of the API in prometheus.yml; /metrics scrapes are not user traffic.
JOB = "antara-api"
_SEL = f'job="{JOB}",handler!="/metrics"'

QUERIES: dict[str, str] = {
    "request_rate_rps": f"sum(rate(http_requests_total{{{_SEL}}}[{WINDOW}]))",
    # Instrumentator groups status codes as "5xx"; the regex also matches ungrouped codes.
    "error_rate": (
        f'sum(rate(http_requests_total{{{_SEL},status=~"5.."}}[{WINDOW}])) '
        f"/ sum(rate(http_requests_total{{{_SEL}}}[{WINDOW}]))"
    ),
    "latency_p50_ms": (
        "1000 * histogram_quantile(0.5, sum by (le) "
        f"(rate(http_request_duration_seconds_bucket{{{_SEL}}}[{WINDOW}])))"
    ),
    "latency_p99_ms": (
        "1000 * histogram_quantile(0.99, sum by (le) "
        f"(rate(http_request_duration_seconds_bucket{{{_SEL}}}[{WINDOW}])))"
    ),
    "inference_p95_ms": (
        "1000 * histogram_quantile(0.95, sum by (le) "
        f'(rate(inference_latency_seconds_bucket{{job="{JOB}"}}[{WINDOW}])))'
    ),
    "uptime_s": f'time() - max(process_start_time_seconds{{job="{JOB}"}})',
    # The version label of the inference series that served most recently.
    "served_model_version": (
        "topk(1, sum by (model_version) "
        f'(increase(inference_latency_seconds_count{{job="{JOB}"}}[1h])))'
    ),
}
_ROUND = {
    "request_rate_rps": 4,
    "error_rate": 4,
    "latency_p50_ms": 1,
    "latency_p99_ms": 1,
    "inference_p95_ms": 1,
    "uptime_s": 0,
}


class PrometheusUnavailableError(Exception):
    pass


def _query(base: str, promql: str) -> list[dict[str, Any]]:
    url = f"{base}/api/v1/query?{urllib.parse.urlencode({'query': promql})}"
    try:
        with urllib.request.urlopen(url, timeout=PROM_TIMEOUT_S) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise PrometheusUnavailableError(f"Prometheus at {base} unreachable: {exc}") from exc
    if body.get("status") != "success":
        raise PrometheusUnavailableError(f"Prometheus query failed: {body.get('error', body)}")
    return list(body.get("data", {}).get("result", []))


def _scalar(result: list[dict[str, Any]]) -> float | None:
    if not result:
        return None
    try:
        v = float(result[0]["value"][1])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


_health_lock = threading.Lock()
_health_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def clear_cache() -> None:
    with _health_lock:
        _health_cache.clear()


def _collect(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {"available": True, "window": WINDOW}
    for key, promql in QUERIES.items():
        # One unreachable answer aborts the rest, so a dead Prometheus costs one timeout.
        result = _query(base, promql)
        if key == "served_model_version":
            label = result[0].get("metric", {}).get("model_version") if result else None
            out[key] = label or None
            continue
        v = _scalar(result)
        if v is not None:
            v = round(v, _ROUND[key])
            if key == "uptime_s":
                v = int(v)
        out[key] = v
    return out


def _served_version_fallback() -> str | None:
    """This process's own served version, when Prometheus has no inference series yet."""
    try:
        from antara.serving.routes_corpus import model_version

        return model_version()
    except Exception:
        return None


@router.get("/v1/monitoring/health")
def monitoring_health() -> dict[str, Any]:
    settings = get_settings()
    grafana = public_url(settings.grafana_public_url)
    base = public_url(settings.prometheus_url)
    if base is None:
        return {
            "available": False,
            "reason": "ANTARA_PROMETHEUS_URL is not set",
            "window": WINDOW,
            "grafana_url": grafana,
        }
    now = time.monotonic()
    with _health_lock:
        hit = _health_cache.get(base)
        if hit is not None and hit[0] > now:
            return {**hit[1], "grafana_url": grafana}
    try:
        out = _collect(base)
        if out.get("served_model_version") is None:
            out["served_model_version"] = _served_version_fallback()
    except PrometheusUnavailableError as exc:
        log.warning("monitoring health: %s", exc)
        out = {"available": False, "reason": str(exc), "window": WINDOW}
    with _health_lock:
        _health_cache[base] = (time.monotonic() + HEALTH_TTL_S, out)
    return {**out, "grafana_url": grafana}


@router.get("/v1/activity")
def activity(limit: int = Query(20, ge=1, le=200)) -> dict[str, Any]:
    return registry.activity(limit)


@router.get("/v1/links")
def links() -> dict[str, Any]:
    s = get_settings()
    return {
        "mlflow": public_url(s.mlflow_public_url),
        "grafana": public_url(s.grafana_public_url),
        "repo": public_url(s.repo_url) or "https://github.com/adityabavadekar/antara",
        "api_docs": "/docs",
    }
