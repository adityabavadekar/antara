"""Densify a day of INSAT frames with the champion model and write NetCDF.

The production output; real-time `POST /interpolate` is the demo path.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, FRAMES, antara, params

with DAG(
    dag_id="interpolate_batch",
    description="Densify 24 h of INSAT frames 30 to 15 min, write .nc",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule=[FRAMES],
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["serving", "p10"],
) as dag:

    @task
    def densify(data_interval_start=None) -> str:
        """By alias, not checkpoint path, so promotion swaps the model with no rebuild.
        Bounded to the run's interval so a backfill cannot fan out to the whole corpus.
        """
        cfg = params()
        alias = cfg["promote"]["champion_alias"]
        day = pendulum.instance(data_interval_start).to_date_string()
        return antara("interpolate-batch", "--alias", alias, "--date", day, "--format", "nc")

    densify()
