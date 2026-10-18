"""Pull new frames for every sensor, then compact and analyse the corpus."""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, FRAMES, antara, params, sensors

# Archives backfill late, so each run re-covers yesterday. Indexed frames are skipped.
LOOKBACK_DAYS = 2

with DAG(
    dag_id="ingest_daily",
    description="Fetch new granules per sensor, compact the index, refresh the EDA report",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule="17 3 * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["data", "p4"],
) as dag:

    @task
    def ingest(sensor: str) -> str:
        """One task per sensor, so a MOSDAC outage cannot stop GOES and Himawari."""
        cfg = params().get("ingest") or {}
        args = ["sync", "--sensor", sensor, "--days", str(cfg.get("lookback_days", LOOKBACK_DAYS))]
        if cfg.get("limit_per_sensor"):
            args += ["--limit", str(cfg["limit_per_sensor"])]
        return antara(*args)

    @task
    def compact(sensor: str) -> str:
        return antara("compact", sensor)

    @task(trigger_rule="all_done")
    def publish(sensor: str) -> str:
        """`all_done`, so a sensor that halted on the storage ceiling still publishes what it
        got.
        """
        return antara("publish", "--sensor", sensor, "--quiet")

    @task(outlets=[FRAMES], trigger_rule="all_done")
    def analyse() -> str:
        """`all_done`, so a partial corpus is still reported: which sensor came up short is
        the point, and failing here would hide it.
        """
        return antara("eda")

    analyse_task = analyse()
    for name in sensors():
        (
            ingest.override(task_id=f"ingest_{name}")(name)
            >> compact.override(task_id=f"compact_{name}")(name)
            >> analyse_task
        )
