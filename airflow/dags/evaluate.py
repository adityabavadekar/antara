"""Score champion and challenger, and compare them.

Asset-triggered when `retrain` registers a challenger. Re-scoring is what keeps the SSIM floor a
live gate rather than a claim made once at training time.
"""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import CHALLENGER, DEFAULT_ARGS, antara, params

with DAG(
    dag_id="evaluate",
    description="Score champion and challenger on the test split, log metrics to MLflow",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule=[CHALLENGER],
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["model", "p7"],
) as dag:

    @task
    def score(which: str) -> str:
        """Per sensor, regime and gap duration: an aggregate hides the 20-to-30-min shift."""
        alias = params()["promote"][f"{which}_alias"]
        return antara("evaluate", "--alias", alias, "--split", "test")

    @task
    def compare() -> str:
        """Reports only. A challenger that lifts the mean while dropping one sensor is not an
        improvement, and promotion needs a human tag either way.
        """
        cfg = params()["promote"]
        return antara(
            "compare", "--challenger", cfg["challenger_alias"], "--champion", cfg["champion_alias"]
        )

    [
        score.override(task_id="score_champion")("champion"),
        score.override(task_id="score_challenger")("challenger"),
    ] >> compare()
