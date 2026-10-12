"""Every 30 minutes, after each INSAT scan: rapid cloud-top cooling alerts over each Indian region."""

from __future__ import annotations

import pendulum
from airflow.sdk import DAG, task
from common import DEFAULT_ARGS, antara

REGIONS = ["central-india", "bay-of-bengal", "arabian-sea", "northeast-india"]

with DAG(
    dag_id="nowcast_alerts",
    description="Densify the latest INSAT-3DS scans and flag rapidly cooling cloud tops",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule="5,35 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["nowcast", "serving"],
) as dag:

    @task
    def alerts(region: str) -> str:
        return antara("nowcast", "--sensor", "insat3ds", "--region", region)

    alerts.expand(region=REGIONS)
