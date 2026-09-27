"""MLflow model lifecycle for the CLI: find training runs, register versions, load by alias.

`antara.serving.registry` is the API's read-only, fail-soft view; this module is what the
pipeline commands use, and it raises, because a DAG task must fail loudly when MLflow cannot
answer rather than act on a guess.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from antara.config import get_params, get_settings

# Tag written by `RunLogger.log_setup`; baseline ("linear-blend"), EDA ("none") and evaluation
# runs (no model tag) are excluded by requiring it.
TRAINING_MODEL_TAG = "GapUNet"
CHECKPOINT_ARTIFACT = "checkpoint/champion.pt"
EVALUATION_GROUP = "evaluation"


class RegistryError(Exception):
    """A lookup or registration the pipeline cannot proceed without."""


def client() -> Any:
    """An MlflowClient on the configured server, with `.env` credentials exported for MLflow."""
    import mlflow
    from mlflow import MlflowClient

    settings = get_settings()
    if settings.mlflow_tracking_username and settings.mlflow_tracking_password:
        os.environ.setdefault("MLFLOW_TRACKING_USERNAME", settings.mlflow_tracking_username)
        os.environ.setdefault("MLFLOW_TRACKING_PASSWORD", settings.mlflow_tracking_password)
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    return MlflowClient(tracking_uri=settings.mlflow_tracking_uri)


def experiment_id(c: Any) -> str:
    name = get_settings().mlflow_experiment
    exp = c.get_experiment_by_name(name)
    if exp is None:
        raise RegistryError(f"experiment '{name}' not found in MLflow")
    return exp.experiment_id


def training_runs(c: Any, exp_id: str, max_results: int = 100) -> list[Any]:
    """FINISHED GapUNet training runs, most recently ended first."""
    runs = c.search_runs(
        [exp_id],
        filter_string=f"attributes.status = 'FINISHED' and tags.model = '{TRAINING_MODEL_TAG}'",
        order_by=["attributes.end_time DESC"],
        max_results=max_results,
    )
    runs = [r for r in runs if r.info.end_time and r.data.tags.get("group") != "eda"]
    return sorted(runs, key=lambda r: r.info.end_time, reverse=True)


def last_training_run(c: Any, exp_id: str) -> Any | None:
    runs = training_runs(c, exp_id, max_results=5)
    return runs[0] if runs else None


def champion_alias() -> str:
    return str((get_params().get("promote") or {}).get("champion_alias", "champion"))


def logged_model_id(c: Any, run: Any) -> str:
    """The MLflow 3 logged model the run produced (`RunLogger.log_model`, name `model`)."""
    models = c.search_logged_models(
        experiment_ids=[run.info.experiment_id],
        filter_string=f"source_run_id = '{run.info.run_id}'",
    )
    if not models:
        raise RegistryError(f"run {run.info.run_id} has no logged model")
    named = [m for m in models if getattr(m, "name", None) == "model"] or list(models)
    newest = max(named, key=lambda m: getattr(m, "creation_timestamp", 0) or 0)
    return newest.model_id


def register(
    alias: str,
    run_id: str | None = None,
    allow_champion: bool = False,
) -> dict[str, Any]:
    """Register a training run's logged model and point `alias` at it.

    Re-registering a run that already has a version reuses that version, so an Airflow retry
    does not mint duplicates. `champion` is refused unless `allow_champion`: promotion needs a
    human (`promote.require_approval_tag`).
    """
    import mlflow

    champion = champion_alias()
    if alias == champion and not allow_champion:
        raise RegistryError(
            f"refusing to set '{champion}': promotion needs a human approval "
            "(promote.require_approval_tag); pass --allow-champion to do it by hand"
        )
    c = client()
    name = get_settings().model_name
    if run_id:
        run = c.get_run(run_id)
    else:
        run = last_training_run(c, experiment_id(c))
        if run is None:
            raise RegistryError(
                f"no FINISHED {TRAINING_MODEL_TAG} training run in experiment "
                f"'{get_settings().mlflow_experiment}'"
            )
    rid = run.info.run_id
    existing = []
    try:
        existing = c.search_model_versions(f"name='{name}' and run_id='{rid}'")
    except Exception:
        existing = []  # model not registered yet
    if existing:
        mv = max(existing, key=lambda v: int(v.version))
        reused = True
    else:
        mv = mlflow.register_model(f"models:/{logged_model_id(c, run)}", name)
        reused = False
    version = str(mv.version)
    c.set_registered_model_alias(name, alias, version)
    tags = {
        "source_run": rid,
        "trigger_reason": run.data.tags.get("trigger_reason", "manual"),
    }
    if (ssim := run.data.metrics.get("test/ssim_mean")) is not None:
        tags["test_ssim_mean"] = f"{ssim:.6f}"
    for key, value in tags.items():
        c.set_model_version_tag(name, version, key, value)
    return {
        "model": name,
        "version": version,
        "alias": alias,
        "run_id": rid,
        "run_name": run.info.run_name,
        "reused_version": reused,
        **{k: v for k, v in tags.items() if k != "source_run"},
    }


def version_for_alias(c: Any, alias: str) -> Any:
    name = get_settings().model_name
    try:
        return c.get_model_version_by_alias(name, alias)
    except Exception as exc:
        raise RegistryError(f"no version of '{name}' has alias '{alias}': {exc}") from exc


def source_run_id(mv: Any) -> str:
    rid = mv.run_id or (mv.tags or {}).get("source_run")
    if not rid:
        raise RegistryError(f"model version {mv.version} records no source run")
    return rid


def download_checkpoint(mv: Any) -> Path:
    """The version's TorchScript checkpoint, as `inference.py` fetches it for serving."""
    import mlflow

    settings = get_settings()
    dst = settings.outputs_root / "registry" / f"{settings.model_name}-v{mv.version}"
    return Path(
        mlflow.artifacts.download_artifacts(
            run_id=source_run_id(mv), artifact_path=CHECKPOINT_ARTIFACT, dst_path=str(dst)
        )
    )


def load_scripted(path: Path, device: Any) -> Any:
    import torch

    model = torch.jit.load(str(path), map_location=device)
    model.eval()
    return model
