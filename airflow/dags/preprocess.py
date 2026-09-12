"""Contracts, then features: index rows to a triplet manifest.

Asset-triggered, so it runs when frames actually appear rather than at a clock time that hopes
ingest finished.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, FRAMES, TRIPLETS, antara, sensors

with DAG(
    dag_id="preprocess",
    description="Validate data contracts, then build normalized crops and triplets",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule=[FRAMES],
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["data", "p4"],
) as dag:

    @task
    def validate(sensor: str) -> str:
        """Fails rather than warns: a frame outside 150-350 K is a decode fault, and training
        on it teaches a sensor artefact.
        """
        return antara("validate", sensor)

    @task(outlets=[TRIPLETS])
    def features() -> str:
        """Corpus-wide, not per sensor: separate normalization scales would make the
        cross-sensor comparison meaningless.
        """
        return antara("features")

    [validate.override(task_id=f"validate_{s}")(s) for s in sensors()] >> features()
