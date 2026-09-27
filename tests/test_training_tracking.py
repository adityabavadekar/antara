"""Tests for training checkpoints and MLflow run logging, against a throwaway sqlite store."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import mlflow
import mlflow.pytorch
import numpy as np
import pandas as pd
import pytest
import torch
from mlflow.tracking import MlflowClient
from mlflow.tracking import fluent as mlflow_fluent
from mlflow.tracking._tracking_service import utils as tracking_utils

from antara.training import tracking
from antara.training.checkpoint import CheckpointManager, TrainState
from antara.training.config import TrainConfig
from antara.training.model import GapUNet
from antara.training.tracking import BASELINE_RUN_NAME, RunLogger, log_baseline_run

EXPERIMENT = "antara-test"


def _cfg(tmp_path: Path, **overrides: object) -> TrainConfig:
    cfg = TrainConfig(
        run_name="unit",
        sensors=("goes19", "insat3dr"),
        gaps=(30, 60),
        cadence_min={"goes19": 10, "insat3dr": 30},
        train_sensors=("goes19",),
        width=8,
        output_dir=tmp_path / "runs",
        experiment=EXPERIMENT,
        group="unit-tests",
        note="tracking test run",
        git_sha="abc123",
    )
    return cfg.with_overrides(**overrides)


@pytest.fixture
def tracking_uri(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Point MLflow at a temp sqlite store and restore every global it mutates afterwards."""
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.delenv("MLFLOW_EXPERIMENT_ID", raising=False)
    monkeypatch.setenv("MLFLOW_DISABLE_AGENT_HINT", "1")
    monkeypatch.setattr(tracking_utils, "_tracking_uri", None)
    monkeypatch.setattr(mlflow_fluent, "_active_experiment_id", None)
    monkeypatch.setattr(tracking, "RETRY_BASE_DELAY_S", 0.0)
    uri = f"sqlite:///{tmp_path}/mlflow.db"
    mlflow.set_tracking_uri(uri)
    mlflow.create_experiment(EXPERIMENT, artifact_location=(tmp_path / "artifacts").as_uri())
    yield uri
    while mlflow.active_run() is not None:
        mlflow.end_run()


def _tables() -> dict[str, pd.DataFrame]:
    return {
        split: pd.DataFrame(
            {
                "sensor": ["goes19", "insat3dr"],
                "gap_min": [30, 60],
                "t0": ["t_a", "t_b"],
                "t1": ["t_a1", "t_b1"],
                "t2": ["t_a2", "t_b2"],
            }
        )
        for split in ("train", "val", "test")
    }


def _training_objects(steps: int = 3) -> tuple:
    torch.manual_seed(0)
    model = GapUNet(width=8)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=1e-3, total_steps=20)
    scaler = torch.amp.GradScaler("cpu", enabled=False)
    for _ in range(steps):
        x0, x2 = torch.rand(2, 1, 1, 16, 16)
        loss = (model(x0, x2) - 0.5).abs().mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        sched.step()
    return model, opt, sched, scaler


def test_checkpoint_round_trip(tmp_path: Path) -> None:
    model, opt, sched, scaler = _training_objects()
    rng = np.random.default_rng(7)
    rng.random(5)
    state = TrainState(
        epoch=2,
        step=3,
        best=0.81,
        best_epoch=1,
        stale=1,
        history=[{"epoch": 1.0, "val/ssim_mean": 0.81}],
        run_id="abc",
        rng_state=dict(rng.bit_generator.state),
    )
    manager = CheckpointManager(tmp_path / "run")
    assert manager.save_last(model, opt, sched, scaler, state) == manager.last_path
    assert [p.name for p in manager.run_dir.iterdir()] == ["last.pt"]

    fresh_model, fresh_opt, fresh_sched, fresh_scaler = _training_objects(steps=0)
    restored = manager.load_last(fresh_model, fresh_opt, fresh_sched, fresh_scaler)
    assert restored == state
    for a, b in zip(model.state_dict().values(), fresh_model.state_dict().values(), strict=True):
        assert torch.equal(a, b)
    assert fresh_sched.last_epoch == sched.last_epoch == 3
    assert fresh_opt.state_dict()["state"][0]["step"] == opt.state_dict()["state"][0]["step"]
    resumed = np.random.default_rng()
    assert restored is not None and restored.rng_state is not None
    resumed.bit_generator.state = restored.rng_state
    assert resumed.random() == rng.random()

    info = manager.verify(manager.last_path)
    assert len(str(info["sha256"])) == 64
    assert isinstance(info["size_mb"], float) and info["size_mb"] > 0
    assert info["epoch"] == 2


def test_checkpoint_empty_and_best(tmp_path: Path) -> None:
    model, opt, sched, scaler = _training_objects(steps=1)
    manager = CheckpointManager(tmp_path / "run")
    assert manager.load_last(model, opt, sched, scaler) is None

    manager.save_best(model)
    other = GapUNet(width=8)
    manager.load_best(other)
    for a, b in zip(model.state_dict().values(), other.state_dict().values(), strict=True):
        assert torch.equal(a, b)
    info = manager.verify(manager.best_path)
    assert "epoch" not in info
    assert not [p for p in manager.run_dir.iterdir() if p.suffix == ".tmp"]


def test_run_logger_full_run(tmp_path: Path, tracking_uri: str) -> None:
    cfg = _cfg(tmp_path)
    tables = _tables()
    with RunLogger(cfg) as run_log:
        run_id = run_log.start()
        assert run_log.run_id == run_id
        run_log.log_setup(
            lineage={"split": "chronological"},
            counts={"triplets_train_goes19_gap30": 12},
            tables=tables,
            baseline_val={"ssim_mean": 0.7},
        )
        for step in (1, 2, 3):
            run_log.log_step({"train/loss": 1.0 / step}, step=step)
        run_log.log_epoch({"val/ssim_mean": 0.75}, epoch=1)
        try:
            import matplotlib

            matplotlib.use("Agg")
            import matplotlib.pyplot as plt

            fig, ax = plt.subplots()
            ax.plot([0, 1], [0, 1])
            run_log.log_figure(fig, "progress/curve.png")
        except ImportError:
            pass
        run_log.log_test({"l1_k_mean": 1.0, "ssim_mean": 0.8}, {"l1_k_mean": 1.5, "ssim_mean": 0.7})
        run_log.set_tags({"best_epoch": "1"})
        model_uri = run_log.log_model(GapUNet(width=8), {"architecture": "GapUNet", "width": 8})

    client = MlflowClient(tracking_uri)
    run = client.get_run(run_id)
    assert run.info.status == "FINISHED"
    assert run.info.run_name == "unit"
    tags = run.data.tags
    assert tags["group"] == "unit-tests"
    assert tags["mlflow.note.content"] == "tracking test run"
    assert tags["train_sensors"] == "goes19"
    assert tags["best_epoch"] == "1"
    params = run.data.params
    assert params["width"] == "8"
    assert params["triplets_train_goes19_gap30"] == "12"
    assert run.inputs is not None
    inputs = run.inputs.dataset_inputs
    assert len(inputs) == 2 * len(tables)  # one per sensor per split
    by_name = {i.dataset.name: i for i in inputs}
    assert "goes19-train" in by_name and "insat3dr-test" in by_name
    assert by_name["goes19-train"].dataset.source.endswith('antara-goes19-frames"}')
    assert {t.key for t in by_name["goes19-train"].tags} >= {"sensor", "frames_digest"}
    assert [m.step for m in client.get_metric_history(run_id, "train/loss")] == [1, 2, 3]
    assert run.data.metrics["baseline/ssim_mean"] == pytest.approx(0.7)
    assert run.data.metrics["test/l1_k_gain_mean"] == pytest.approx(0.5)
    assert run.data.metrics["test_baseline/ssim_mean"] == pytest.approx(0.7)
    assert [a.path for a in client.list_artifacts(run_id, "checkpoint")] == [
        "checkpoint/champion.pt"
    ]
    assert (cfg.run_dir / "champion.pt").exists()
    assert client.search_logged_models(experiment_ids=[run.info.experiment_id])

    loaded = mlflow.pytorch.load_model(model_uri)
    x0, x2 = torch.rand(2, 1, 1, 40, 56)
    assert loaded(x0, x2, time_step=0.5).shape == (1, 1, 40, 56)


def test_resume_continues_same_run(tmp_path: Path, tracking_uri: str) -> None:
    cfg = _cfg(tmp_path)
    first = RunLogger(cfg)
    run_id = first.start()
    first.log_step({"train/loss": 1.0}, step=1)
    first.end("KILLED")
    client = MlflowClient(tracking_uri)
    assert client.get_run(run_id).info.status == "KILLED"

    with RunLogger(cfg) as second:
        assert second.start(resume_run_id=run_id) == run_id
        second.log_step({"train/loss": 0.5}, step=2)
    assert client.get_run(run_id).info.status == "FINISHED"
    assert [m.step for m in client.get_metric_history(run_id, "train/loss")] == [1, 2]


def test_context_manager_marks_failed(tmp_path: Path, tracking_uri: str) -> None:
    run_id = ""
    with pytest.raises(RuntimeError), RunLogger(_cfg(tmp_path)) as run_log:
        run_id = run_log.start()
        raise RuntimeError("boom")
    assert MlflowClient(tracking_uri).get_run(run_id).info.status == "FAILED"
    assert mlflow.active_run() is None


def test_retry_recovers_and_gives_up(
    tmp_path: Path, tracking_uri: str, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    run_log = RunLogger(_cfg(tmp_path))
    run_id = run_log.start()
    real = mlflow.log_metrics
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise ConnectionError("tunnel dropped")
        return real(*args, **kwargs)

    monkeypatch.setattr(mlflow, "log_metrics", flaky)
    run_log.log_step({"train/loss": 0.3}, step=5)
    assert calls["n"] == 3

    def broken(*args, **kwargs):
        raise ConnectionError("tunnel gone")

    monkeypatch.setattr(mlflow, "log_metrics", broken)
    with caplog.at_level(logging.WARNING, logger="antara.training.tracking"):
        run_log.log_epoch({"val/ssim_mean": 0.9}, epoch=1)
    assert "failed after 3 attempts" in caplog.text
    run_log.end()

    run = MlflowClient(tracking_uri).get_run(run_id)
    assert run.data.metrics == {"train/loss": pytest.approx(0.3)}


def test_log_baseline_run(tmp_path: Path, tracking_uri: str) -> None:
    run_id = log_baseline_run(
        _cfg(tmp_path),
        lineage={"split": "chronological"},
        counts={"triplets_val_goes19_gap30": 4},
        tables=_tables(),
        baseline_val={"ssim_mean": 0.7},
        baseline_test={"ssim_mean": 0.68},
    )
    run = MlflowClient(tracking_uri).get_run(run_id)
    assert run.info.run_name == BASELINE_RUN_NAME
    assert run.info.status == "FINISHED"
    assert run.data.tags["group"] == "baseline"
    assert run.data.tags["model"] == "linear-blend"
    assert run.data.params == {"triplets_val_goes19_gap30": "4"}
    assert run.data.metrics["test/ssim_mean"] == pytest.approx(0.68)
    assert run.inputs is not None and len(run.inputs.dataset_inputs) == 6
