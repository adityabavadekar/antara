"""Domain metrics for Prometheus: storm watch, served model, data freshness and sign-ins."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from prometheus_client import REGISTRY, Counter, Gauge, Summary
from prometheus_client.core import GaugeMetricFamily

log = logging.getLogger(__name__)

LOGINS = Counter("antara_logins_total", "Sign-in attempts by result", ["result"])

NOWCAST_CELLS = Gauge(
    "antara_nowcast_cells",
    "Rapid-cooling cells in the latest nowcast window",
    ["sensor", "region", "severity"],
)
NOWCAST_ACTIVE = Gauge(
    "antara_nowcast_active_warnings",
    "Warning cells in the latest scan step",
    ["sensor", "region"],
)
NOWCAST_COLDEST = Gauge(
    "antara_nowcast_coldest_top_kelvin",
    "Coldest cloud top among the region's cells",
    ["sensor", "region"],
)
NOWCAST_SECONDS = Summary(
    "antara_nowcast_compute_seconds", "Time to densify and scan one region", ["sensor"]
)
NOWCAST_SCAN = Gauge(
    "antara_nowcast_scan_timestamp_seconds",
    "Time of the latest scan the nowcast used",
    ["sensor"],
)

MODEL_INFO = Gauge(
    "antara_model_info", "Served model version (value 1)", ["name", "alias", "version"]
)
MODEL_METRIC = Gauge(
    "antara_model_test_metric", "Served model's test score from MLflow", ["version", "metric"]
)
GATE_PASSED = Gauge(
    "antara_promotion_gate_passed",
    "1 when the challenger beats the champion under compare --gate",
    ["challenger", "champion"],
)


def record_nowcast(summary: dict[str, Any]) -> None:
    from antara.serving.corpus import parse_time

    sensor = summary["sensor"]
    for r in summary["regions"]:
        if "counts" not in r:
            continue
        for severity in ("warning", "watch"):
            NOWCAST_CELLS.labels(sensor, r["label"], severity).set(r["counts"][severity])
        NOWCAST_ACTIVE.labels(sensor, r["label"]).set(r["latest_counts"]["warning"])
        if r["coldest_top_k"] is not None:
            NOWCAST_COLDEST.labels(sensor, r["label"]).set(r["coldest_top_k"])
    if summary.get("latest"):
        NOWCAST_SCAN.labels(sensor).set(parse_time(summary["latest"]).timestamp())


def record_model(info: dict[str, Any]) -> None:
    rec = info.get("registry") or {}
    version = str(rec.get("version") or "")
    if not version:
        return
    MODEL_INFO.clear()
    MODEL_INFO.labels(info.get("name") or "", info.get("alias") or "", version).set(1)
    for key, value in (rec.get("metrics") or {}).items():
        if key.startswith("test/") and key.endswith("_mean") and isinstance(value, int | float):
            MODEL_METRIC.labels(version, key.removeprefix("test/")).set(value)
    gate = info.get("gate")
    if gate:
        GATE_PASSED.clear()
        GATE_PASSED.labels(str(gate["challenger_version"]), str(gate["champion_version"])).set(
            int(bool(gate["passed"]))
        )


class _CorpusCollector:
    """Scans indexed and the newest scan per sensor, read from the index at scrape time."""

    def collect(self):
        from antara.serving import corpus

        frames = GaugeMetricFamily("antara_frames_indexed", "Scans in the index", labels=["sensor"])
        newest = GaugeMetricFamily(
            "antara_latest_scan_timestamp_seconds", "Newest indexed scan", labels=["sensor"]
        )
        for sensor in corpus.sensors():
            try:
                rows = corpus.load_rows(sensor) or []
            except Exception as err:
                log.debug("corpus metrics for %s: %s", sensor, err)
                continue
            times = [
                t if isinstance(t, datetime) else corpus.parse_time(t)
                for r in rows
                if (t := r.get("timestamp"))
            ]
            frames.add_metric([sensor], len(rows))
            if times:
                newest.add_metric([sensor], max(times).timestamp())
        yield frames
        yield newest


class _DriftCollector:
    """Live drift of served predictions against the training reference, per sensor."""

    def collect(self):
        from antara.serving import routes_ops

        detected = GaugeMetricFamily(
            "antara_drift_detected",
            "1 when served predictions drift from training",
            labels=["sensor"],
        )
        stat = GaugeMetricFamily(
            "antara_drift_statistic", "Drift test statistic (|z|)", labels=["sensor", "test"]
        )
        threshold = GaugeMetricFamily(
            "antara_drift_threshold", "Drift test threshold", labels=["sensor", "test"]
        )
        served = GaugeMetricFamily(
            "antara_drift_window_predictions",
            "Served predictions in the drift window",
            labels=["sensor"],
        )
        for sensor in routes_ops._sensors():
            try:
                status, tests = routes_ops._sensor_status(sensor)
            except Exception as err:
                log.debug("drift metrics for %s: %s", sensor, err)
                continue
            served.add_metric([sensor], status["requests"])
            if not tests:
                continue
            detected.add_metric([sensor], int(any(t.drifted for t in tests)))
            for t in tests:
                stat.add_metric([sensor, t.name], abs(t.statistic))
                threshold.add_metric([sensor, t.name], t.threshold)
        yield from (detected, stat, threshold, served)


_registered = False


def register_collectors() -> None:
    global _registered
    if not _registered:
        REGISTRY.register(_CorpusCollector())
        REGISTRY.register(_DriftCollector())
        _registered = True
