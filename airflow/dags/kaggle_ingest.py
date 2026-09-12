"""Run the data loop on Kaggle, then confirm the dataset is ready."""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, FRAMES, antara

with DAG(
    dag_id="kaggle_ingest",
    description="Trigger the Kaggle data loop, wait for it, verify the published dataset",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule="23 4 * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["data", "kaggle", "p4"],
) as dag:

    @task(outlets=[FRAMES], execution_timeout=pendulum.duration(hours=3).as_timedelta())
    def run_on_kaggle() -> str:
        """Fails unless the dataset actually landed, not merely because the kernel exited."""
        return antara("kaggle-run", "--sensor", "goes19", "--timeout-min", "120")

    run_on_kaggle()
