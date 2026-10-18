import numpy as np
import pandas as pd
import torch

from antara import explain
from antara.training.config import load_train_config
from antara.training.model import GapUNet

CFG = load_train_config("t")


def test_scene_features_see_motion() -> None:
    x = np.zeros((64, 64), np.float32)
    x[20:40, 10:30] = 0.8
    moved = np.roll(x, 6, axis=1)
    still = explain.scene_features(x, x, 20, "goes19", CFG)
    shifted = explain.scene_features(x, moved, 20, "goes19", CFG)
    assert set(still) == set(explain.FEATURES)
    assert still["change_k"] == 0.0
    assert shifted["flow_magnitude_px"] > still["flow_magnitude_px"]


def test_crop_records_one_row_per_crop() -> None:
    sets = {("insat3ds", 60): torch.rand(3, 3, 32, 32)}
    df = explain.crop_records(GapUNet(width=8).eval(), sets, torch.device("cpu"), CFG)
    assert len(df) == 3
    assert {"ssim", "ssim_blend", "l1_k", *explain.FEATURES} <= set(df.columns)


def test_explain_ranks_the_feature_that_drives_ssim() -> None:
    rng = np.random.default_rng(0)
    df = pd.DataFrame({f: rng.uniform(0, 1, 200) for f in explain.FEATURES})
    df["sensor"] = "goes19"
    df["ssim"] = 0.95 - 0.3 * df["change_k"] + rng.normal(0, 0.005, 200)
    result = explain.explain(df, worst=2)
    assert result["importance"][0]["feature"] == "change_k"
    assert result["importance"][0]["direction"] == -1.0
    assert result["surrogate_r2_cv"] > 0.9
    assert len(result["worst_cases"]) == 2


def test_explanation_reads_the_newest_xai_run(tmp_path, monkeypatch) -> None:
    from mlflow import MlflowClient

    from antara.config import get_settings
    from antara.serving import registry

    uri = f"sqlite:///{tmp_path}/mlflow.db"
    c = MlflowClient(tracking_uri=uri)
    exp = c.create_experiment("antara", artifact_location=(tmp_path / "a").as_uri())
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("ANTARA_MLFLOW_EXPERIMENT", "antara")
    get_settings.cache_clear()
    registry.clear_cache()
    assert registry.explanation()["available"] is False

    run = c.create_run(exp, run_name="xai-champion-test", tags={"group": "explainability"})
    body = {"target": "ssim", "importance": [{"feature": "change_k"}], "worst_cases": []}
    c.log_dict(run.info.run_id, body, "explain/attribution.json")
    c.set_terminated(run.info.run_id)
    registry.clear_cache()
    out = registry.explanation()
    assert out["available"] is True
    assert out["run_name"] == "xai-champion-test"
    assert out["importance"][0]["feature"] == "change_k"
    assert registry.last_training_run() is None
    get_settings.cache_clear()
    registry.clear_cache()
