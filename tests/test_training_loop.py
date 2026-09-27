"""End-to-end training on a synthetic cache: a run killed mid-epoch resumes into the same
MLflow run without repeating metrics, and its checkpoint serves through the real pipeline."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import mlflow
import numpy as np
import pytest
from mlflow import MlflowClient

from antara.training import loop
from antara.training.config import TrainConfig

pytest.importorskip("matplotlib")


def _synthetic_cache(root: Path) -> Path:
    manifest: dict[str, list[dict]] = {}
    start = datetime(2026, 9, 1, tzinfo=UTC)
    y, x = np.mgrid[:96, :96]
    for sensor, cadence, count in (("insat3ds", 30, 30), ("goes19", 10, 40)):
        (root / sensor).mkdir(parents=True)
        manifest[sensor] = []
        for i in range(count):
            frame = 250 + 20 * np.sin((x + 3 * i) / 12) + 10 * np.cos(y / 9)
            path = root / sensor / f"{i:03d}.npy"
            np.save(path, frame.astype(np.float16))
            ts = start + timedelta(minutes=cadence * i)
            manifest[sensor].append(
                {"timestamp": ts.isoformat(), "path": str(path), "shape": [96, 96]}
            )
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root


@pytest.fixture
def tracking(tmp_path: Path):
    previous = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri(f"sqlite:///{tmp_path}/mlflow.db")
    mlflow.create_experiment("antara-test", artifact_location=str(tmp_path / "artifacts"))
    yield MlflowClient()
    mlflow.set_tracking_uri(previous)


def _config(tmp_path: Path) -> TrainConfig:
    return TrainConfig(
        run_name="loop-test",
        sensors=("insat3ds", "goes19"),
        gaps=(20, 60),
        cadence_min={"insat3ds": 30, "goes19": 10},
        epochs=3,
        steps_per_epoch=4,
        batch_size=2,
        crop_size=32,
        width=8,
        num_workers=0,
        amp=False,
        val_crops_per_key=2,
        test_crops_per_key=2,
        step_log_every=2,
        image_every=2,
        checkpoint_every=2,
        cache_dir=_synthetic_cache(tmp_path / "cache"),
        output_dir=tmp_path / "runs",
        experiment="antara-test",
        group="test",
        note="loop test",
        log_baseline_run=True,
    )


def test_killed_run_resumes_into_the_same_run(
    tmp_path: Path, tracking: MlflowClient, monkeypatch
) -> None:
    cfg = _config(tmp_path)
    real_step = loop.train_step
    calls = {"n": 0}

    def dies_in_epoch_three(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2 * cfg.steps_per_epoch + 3:
            raise KeyboardInterrupt
        return real_step(*args, **kwargs)

    monkeypatch.setattr(loop, "train_step", dies_in_epoch_three)
    with pytest.raises(KeyboardInterrupt):
        loop.fit(cfg)
    monkeypatch.setattr(loop, "train_step", real_step)
    test = loop.fit(cfg)

    exp = tracking.get_experiment_by_name("antara-test")
    runs = {r.info.run_name: r for r in tracking.search_runs([exp.experiment_id])}
    assert set(runs) == {"loop-test", "baseline-linear-blend"}
    run = runs["loop-test"]
    assert run.info.status == "FINISHED"
    assert run.data.tags["group"] == "test"
    assert run.data.tags["grad_check_nonfinite_terms"] == "none"

    epochs = [m.step for m in tracking.get_metric_history(run.info.run_id, "val/ssim_mean")]
    assert epochs == [1, 2, 3]
    steps = [m.step for m in tracking.get_metric_history(run.info.run_id, "train_step/loss_total")]
    assert len(steps) == len(set(steps)) and max(steps) == cfg.epochs * cfg.steps_per_epoch

    assert "ssim_mean" in test and "test/l1_k_mean" in run.data.metrics
    artifacts = {a.path for a in tracking.list_artifacts(run.info.run_id, "report")}
    assert "report/test_per_gap_vs_blend.png" in artifacts
    names = {i.dataset.name for i in run.inputs.dataset_inputs}
    assert {"insat3ds-train", "goes19-train", "goes19-test"} <= names
    assert tracking.search_logged_models(experiment_ids=[exp.experiment_id])

    from antara.serving.inference import AntaraInferencePipeline

    pipeline = AntaraInferencePipeline(cfg.run_dir / "champion.pt")
    assert pipeline.backend.startswith("neural-checkpoint")
    t0 = np.full((40, 56), 270.0, dtype=np.float32)
    out = pipeline.synthesize(t0, t0 + 10.0, time_step=0.5)
    assert out["synthesized"]["shape"] == [40, 56]
