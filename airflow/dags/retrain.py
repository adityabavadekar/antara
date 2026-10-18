"""Conditionally retrain, register as challenger, and stop.

Retraining is automated, promotion is not. Every gate must pass, and the result is
registered as `challenger`; moving `champion` needs the evaluate / approve / deploy path.
"""

from __future__ import annotations

import json

import pendulum
from airflow.sdk import DAG, get_current_context, task
from common import CHALLENGER, DEFAULT_ARGS, TRIPLETS, antara, params

with DAG(
    dag_id="retrain",
    description="Drift- or metric-triggered retraining, gated on new data and a cooldown",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    schedule=[TRIPLETS],
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    tags=["model", "p7", "p8"],
) as dag:

    @task
    def check_triggers() -> dict:
        """Three gates, all required: a trigger, because something must have changed; new data,
        because the same corpus reproduces the same model; and a cooldown, so a persistent
        drift signal cannot loop.
        """
        cfg = params()["retrain"]
        conf = get_current_context()["dag_run"].conf or {}
        if conf.get("force"):
            return {"proceed": True, "reason": str(conf.get("reason") or "manual")}
        state = json.loads(antara("drift-report", "--json").strip().splitlines()[-1])

        fired = [t for t in cfg["trigger_on"] if state.get(t)]
        enough = state["new_frames"] >= cfg["min_new_frames"]
        cooled = state["days_since_last_run"] >= cfg["cooldown_days"]

        print(f"triggers={fired} new_frames={state['new_frames']} cooled={cooled}")
        if not (fired and enough and cooled):
            return {"proceed": False}
        return {"proceed": True, "reason": ",".join(fired)}

    @task.short_circuit
    def gate(decision: dict) -> bool:
        """Skip rather than fail: standing down is the correct outcome most of the time."""
        return bool(decision.get("proceed"))

    @task
    def train(decision: dict) -> str:
        """The trigger reason becomes an MLflow tag, so the registry records why."""
        return antara("train", "--trigger-reason", decision["reason"])

    @task(outlets=[CHALLENGER])
    def register() -> str:
        """Register under the `challenger` alias. Never `champion`."""
        return antara("register", "--alias", params()["promote"]["challenger_alias"])

    decision = check_triggers()
    gate(decision) >> train(decision) >> register()
