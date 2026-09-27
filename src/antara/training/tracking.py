"""MLflow logging for training runs, behind one class so the loop never imports mlflow.

Per-step and per-epoch logging retries and then gives up with a warning: a flaky tunnel to the
tracking server must not kill a multi-hour GPU run. Setup, test and model logging raise, since a
run missing its lineage or its model is not worth finishing silently.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import TracebackType
from typing import Any

import mlflow
import mlflow.pytorch
import pandas as pd
import torch
from mlflow.data.pandas_dataset import from_pandas
from torch import nn

from antara.training.config import TrainConfig

log = logging.getLogger(__name__)

BASELINE_RUN_NAME = "baseline-linear-blend"
BASELINE_NOTE = "T1 = (T0 + T2) / 2. The reference every model must beat, per sensor and gap."

# MLflow rejects batches over 100 params/tags and param values over 6000 chars.
_MAX_BATCH = 100
_MAX_VALUE_LEN = 6000

RETRY_ATTEMPTS = 3
RETRY_BASE_DELAY_S = 1.0


def _retry(what: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Call `fn` with exponential backoff; on final failure log a warning instead of raising."""
    for attempt in range(1, RETRY_ATTEMPTS + 1):
        try:
            fn(*args, **kwargs)
            return
        except Exception as exc:
            if attempt == RETRY_ATTEMPTS:
                log.warning("mlflow %s failed after %d attempts: %s", what, attempt, exc)
                return
            time.sleep(RETRY_BASE_DELAY_S * 2 ** (attempt - 1))


def _batches(items: dict[str, str]) -> Iterator[dict[str, str]]:
    keys = list(items)
    for i in range(0, len(keys), _MAX_BATCH):
        yield {k: items[k] for k in keys[i : i + _MAX_BATCH]}


def _set_tags(tags: dict[str, str]) -> None:
    for batch in _batches({k: str(v) for k, v in tags.items()}):
        mlflow.set_tags(batch)


def _log_params(params: dict[str, object]) -> None:
    for batch in _batches({k: str(v)[:_MAX_VALUE_LEN] for k, v in params.items()}):
        mlflow.log_params(batch)


def _log_inputs(tables: dict[str, pd.DataFrame], url_template: str) -> None:
    """One input per sensor and split, each pointing at that sensor's published dataset.

    A mixed-sensor table can only name one source, which made the lineage point at no dataset in
    particular. The frames digest hashes every timestamp a split uses, so a changed corpus shows up
    as a different digest even when the dataset URL is the same.
    """
    for split, df in tables.items():
        for sensor, part in df.groupby("sensor", sort=True):
            stamps = sorted(set(part["t0"]) | set(part["t1"]) | set(part["t2"]))
            digest = hashlib.sha256("\n".join(stamps).encode()).hexdigest()[:12]
            ds = from_pandas(
                part.reset_index(drop=True),
                source=url_template.format(sensor=sensor),
                name=f"{sensor}-{split}",
            )
            mlflow.log_input(
                ds,
                context=split,
                tags={"sensor": str(sensor), "frames": str(len(stamps)), "frames_digest": digest},
            )


class RunLogger:
    """Thin wrapper so the training loop never calls mlflow directly.

    Used as a context manager, `__enter__` does not start a run: the caller calls `start()` inside
    the block, because only it knows whether to resume. `__exit__` ends whatever run is active,
    marking it KILLED on Ctrl-C, FAILED on any other exception, FINISHED otherwise.
    """

    def __init__(self, cfg: TrainConfig) -> None:
        self.cfg = cfg
        self._run_id: str | None = None
        mlflow.set_experiment(cfg.experiment)

    def start(self, resume_run_id: str | None = None) -> str:
        run = mlflow.start_run(
            run_id=resume_run_id,
            run_name=None if resume_run_id else self.cfg.run_name,
            log_system_metrics=True,
        )
        self._run_id = run.info.run_id
        return self._run_id

    def end(self, status: str = "FINISHED") -> None:
        if mlflow.active_run() is not None:
            mlflow.end_run(status=status)

    def __enter__(self) -> RunLogger:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is None:
            status = "FINISHED"
        elif issubclass(exc_type, KeyboardInterrupt):
            status = "KILLED"
        else:
            status = "FAILED"
        self.end(status)

    @property
    def run_id(self) -> str:
        if self._run_id is None:
            raise RuntimeError("RunLogger.start() has not been called")
        return self._run_id

    def log_setup(
        self,
        lineage: dict[str, str],
        counts: dict[str, int],
        tables: dict[str, pd.DataFrame],
        baseline_val: dict[str, float],
    ) -> None:
        """Tags, params, datasets and baseline reference lines; call once, on a fresh run only."""
        cfg = self.cfg
        _set_tags(
            {
                **lineage,
                "model": "GapUNet",
                "trigger_reason": cfg.trigger_reason,
                "group": cfg.group,
                "train_sensors": ",".join(cfg.trained_sensors),
                "git_sha": cfg.git_sha,
                "mlflow.note.content": cfg.note,
            }
        )
        _log_params({**cfg.as_params(), **counts})
        _log_inputs(tables, cfg.dataset_url_template)
        # The blend is fixed, so its scores are logged once as reference lines.
        mlflow.log_metrics({f"baseline/{k}": v for k, v in baseline_val.items()}, step=0)

    def log_step(self, metrics: dict[str, float], step: int) -> None:
        _retry("log_step", mlflow.log_metrics, metrics, step=step)

    def log_epoch(self, metrics: dict[str, float], epoch: int) -> None:
        _retry("log_epoch", mlflow.log_metrics, metrics, step=epoch)

    def log_figure(self, fig: Any, artifact_file: str) -> None:
        import matplotlib.pyplot as plt

        try:
            _retry("log_figure", mlflow.log_figure, fig, artifact_file)
        finally:
            plt.close(fig)

    def log_artifact(self, path: Path, artifact_path: str | None = None) -> None:
        _retry("log_artifact", mlflow.log_artifact, str(path), artifact_path)

    def set_tags(self, tags: dict[str, str]) -> None:
        _retry("set_tags", _set_tags, tags)

    def log_test(self, test: dict[str, float], baseline_test: dict[str, float]) -> None:
        gains = {
            f"test/l1_k_gain_{k[len('l1_k_') :]}": baseline_test[k] - v
            for k, v in test.items()
            if k.startswith("l1_k_") and k in baseline_test
        }
        mlflow.log_metrics(
            {
                **{f"test/{k}": v for k, v in test.items()},
                **{f"test_baseline/{k}": v for k, v in baseline_test.items()},
                **gains,
            }
        )

    def log_model(self, model: nn.Module, metadata: dict[str, object]) -> str:
        """Script a CPU copy (the caller's model stays on its device) and log it as `model`."""
        scripted = torch.jit.script(copy.deepcopy(model).cpu().eval())
        path = self.cfg.run_dir / "champion.pt"
        path.parent.mkdir(parents=True, exist_ok=True)
        scripted.save(str(path))
        mlflow.log_artifact(str(path), "checkpoint")
        # MLflow 3.16 cannot save a ScriptModule with the default "pt2" format.
        info = mlflow.pytorch.log_model(
            scripted,
            name="model",
            serialization_format="pickle",
            metadata={k: str(v) for k, v in metadata.items()},
        )
        return info.model_uri


def log_baseline_run(
    cfg: TrainConfig,
    lineage: dict[str, str],
    counts: dict[str, int],
    tables: dict[str, pd.DataFrame],
    baseline_val: dict[str, float],
    baseline_test: dict[str, float],
) -> str:
    """Log the linear blend as its own run, so every model run is compared against it in the UI."""
    mlflow.set_experiment(cfg.experiment)
    with mlflow.start_run(run_name=BASELINE_RUN_NAME) as run:
        _set_tags(
            {
                **lineage,
                "model": "linear-blend",
                "trigger_reason": cfg.trigger_reason,
                "group": "baseline",
                "git_sha": cfg.git_sha,
                "mlflow.note.content": BASELINE_NOTE,
            }
        )
        _log_params(dict(counts))
        _log_inputs(tables, cfg.dataset_url_template)
        mlflow.log_metrics(
            {
                **{f"val/{k}": v for k, v in baseline_val.items()},
                **{f"test/{k}": v for k, v in baseline_test.items()},
            }
        )
        return run.info.run_id
