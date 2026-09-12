"""Weekly corpus and model reporting.

Separate from `evaluate`: that one gates, this one communicates.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, antara

with DAG(
    dag_id="report",
    description="Refresh corpus analysis, plots and the model card",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule="43 5 * * 1",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["reporting", "p9"],
) as dag:

    @task
    def corpus() -> str:
        return antara("eda")

    @task
    def model_card() -> str:
        """Generated from the registry, so it cannot drift from the model served."""
        return antara("model-card")

    corpus() >> model_card()
