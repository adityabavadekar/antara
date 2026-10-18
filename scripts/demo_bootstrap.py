"""Copy the production champion into the demo registry as its champion."""

from __future__ import annotations

import os

from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

SOURCE = os.environ.get("ANTARA_DEMO_SOURCE_MODEL", "antara-interpolator")
DEMO = os.environ.get("ANTARA_MODEL_NAME", "antara-interpolator-demo")
EXPERIMENT = os.environ.get("ANTARA_MLFLOW_EXPERIMENT", "antara-demo")

if DEMO == SOURCE:
    raise SystemExit("ANTARA_MODEL_NAME must differ from the production model")

c = MlflowClient()
if c.get_experiment_by_name(EXPERIMENT) is None:
    c.create_experiment(EXPERIMENT, tags={"purpose": "demo"})
    print(f"created experiment {EXPERIMENT}")

try:
    mv = c.get_model_version_by_alias(DEMO, "champion")
    print(f"{DEMO}@champion already v{mv.version}")
except MlflowException:
    src = c.get_model_version_by_alias(SOURCE, "champion")
    copy = c.copy_model_version(f"models:/{SOURCE}/{src.version}", DEMO)
    c.set_registered_model_alias(DEMO, "champion", copy.version)
    c.update_registered_model(
        DEMO, description=f"Demo registry. v1 is a copy of {SOURCE} v{src.version}."
    )
    print(f"{DEMO}@champion = v{copy.version} (copy of {SOURCE} v{src.version})")
