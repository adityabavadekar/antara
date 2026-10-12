"""DAG commands end to end on a tiny synthetic corpus and a local MLflow."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import mlflow
import numpy as np
import pytest
from mlflow import MlflowClient
from typer.testing import CliRunner

from antara.cli import app
from antara.config import get_params, get_settings
from antara.data.ingest import store

pytest.importorskip("matplotlib")
pytest.importorskip("netCDF4")

INDEX_HEADER = [
    "sensor",
    "timestamp",
    "path",
    "shape",
    "bt_min",
    "bt_max",
    "bt_mean",
    "bt_std",
    "nan_fraction",
    "cloud_fraction_240k",
    "cloud_fraction_260k",
    "source_bytes",
    "stored_bytes",
    "reversible",
    "source_sha256",
    "granule",
]
DAY = datetime(2026, 9, 1, tzinfo=UTC)
runner = CliRunner()


def _write_corpus(root: Path) -> None:
    folder = root / "frames" / "insat3ds"
    folder.mkdir(parents=True)
    y, x = np.mgrid[:96, :96]
    rows = []
    for i in range(40):
        ts = DAY + timedelta(minutes=30 * i)
        bt = (255 + 20 * np.sin((x + 3 * i) / 11) + 8 * np.cos(y / 9)).astype(np.float32)
        name = f"3SIMG_{i:03d}.h5"
        store(bt, folder / name)
        rows.append(
            {
                **dict.fromkeys(INDEX_HEADER, ""),
                "sensor": "insat3ds",
                "timestamp": ts.isoformat(),
                "path": name,
                "shape": "96x96",
                "bt_min": f"{bt.min():.3f}",
                "bt_max": f"{bt.max():.3f}",
                "bt_mean": f"{bt.mean():.3f}",
                "bt_std": f"{bt.std():.3f}",
                "nan_fraction": "0.0",
                "cloud_fraction_240k": f"{(bt < 240).mean():.4f}",
                "cloud_fraction_260k": f"{(bt < 260).mean():.4f}",
            }
        )
    with (folder / "index.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=INDEX_HEADER)
        writer.writeheader()
        writer.writerows(rows)


def _cli(*args: str) -> tuple[int, str]:
    """Exit code and stdout: the DAGs parse stdout, while MLflow logs to stderr."""
    result = runner.invoke(app, list(args))
    detail = ""
    if result.exit_code and result.exception and not isinstance(result.exception, SystemExit):
        import traceback

        detail = "".join(traceback.format_exception(result.exception))
    return result.exit_code, result.stdout + (result.stderr + detail if result.exit_code else "")


def _last_json(output: str) -> dict:
    return json.loads(output.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def pipeline(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("antara")
    mp = pytest.MonkeyPatch()
    mp.setenv("ANTARA_DATA_ROOT", str(root / "data"))
    mp.setenv("ANTARA_OUTPUTS_ROOT", str(root / "outputs"))
    mp.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{root}/mlflow.db")
    mp.setenv("ANTARA_MLFLOW_EXPERIMENT", "antara-cli-test")
    get_settings.cache_clear()
    get_params.cache_clear()
    previous = mlflow.get_tracking_uri()
    mlflow.set_tracking_uri(f"sqlite:///{root}/mlflow.db")
    mlflow.create_experiment("antara-cli-test", artifact_location=str(root / "artifacts"))
    _write_corpus(root / "data")

    code, out = _cli("features", "--cache-dir", str(root / "cache"))
    assert code == 0, out

    from antara.training.config import load_train_config
    from antara.training.loop import fit

    cfg = load_train_config("tiny").with_overrides(
        sensors=("insat3ds",),
        gaps=(60,),
        epochs=1,
        steps_per_epoch=2,
        batch_size=2,
        crop_size=32,
        width=8,
        num_workers=0,
        amp=False,
        val_crops_per_key=2,
        test_crops_per_key=2,
        cache_dir=root / "cache",
        output_dir=root / "runs",
    )
    fit(cfg)
    from antara.models import registry

    registry.register("champion", allow_champion=True)
    yield {"root": root, "client": MlflowClient()}
    mlflow.set_tracking_uri(previous)
    mp.undo()
    get_settings.cache_clear()
    get_params.cache_clear()


def test_register_refuses_champion_without_a_human(pipeline) -> None:
    code, out = _cli("register", "--alias", "champion")
    assert code == 1 and "promotion needs a human" in out
    code, out = _cli("register", "--alias", "challenger")
    assert code == 0, out
    assert _last_json(out)["alias"] == "challenger"
    # A retry must not mint a second version for the same run.
    code, out = _cli("register", "--alias", "challenger")
    assert _last_json(out)["reused_version"] is True
    code, out = _cli("register", "--alias", "champion", "--allow-champion")
    assert code == 0, out


def test_evaluate_logs_an_eval_run(pipeline) -> None:
    code, out = _cli(
        "evaluate",
        "--alias",
        "champion",
        "--split",
        "test",
        "--cache-dir",
        str(pipeline["root"] / "cache"),
    )
    assert code == 0, out
    summary = _last_json(out)
    assert "ssim_mean" in summary["model"] and "ssim_mean" in summary["baseline"]
    c = pipeline["client"]
    exp = c.get_experiment_by_name("antara-cli-test")
    runs = [r for r in c.search_runs([exp.experiment_id]) if r.info.run_name.startswith("eval-")]
    assert runs and "test/ssim_insat3ds_gap60" in runs[0].data.metrics
    assert runs[0].data.tags["group"] == "evaluation"


def test_compare_reports_and_never_promotes(pipeline) -> None:
    code, out = _cli("compare", "--challenger", "challenger", "--champion", "champion")
    assert code == 0, out
    assert "challenger_better" in _last_json(out)


def test_drift_report_has_the_retrain_gate_keys(pipeline) -> None:
    code, out = _cli("drift-report", "--json")
    assert code == 0, out
    report = _last_json(out)
    for key in ("new_frames", "days_since_last_run", "drift", "ssim_floor_breach"):
        assert key in report


def test_validate_passes_a_clean_sensor(pipeline) -> None:
    code, out = _cli("validate", "insat3ds")
    assert code == 0, out


def test_interpolate_batch_writes_netcdf(pipeline) -> None:
    code, out = _cli("interpolate-batch", "--date", DAY.date().isoformat(), "--alias", "champion")
    assert code == 0, out
    path = Path(_last_json(out)["path"])
    assert path.is_file()
    import netCDF4

    with netCDF4.Dataset(path) as ds:
        # 40 observed frames 30 min apart densify to 79 at 15 min.
        assert len(ds.dimensions["time"]) == 79


def test_model_card_writes_markdown_and_json(pipeline) -> None:
    code, out = _cli("model-card", "--alias", "champion")
    assert code == 0, out
    md = Path(_last_json(out)["path"])
    assert md.read_text().startswith("# antara-interpolator@champion")
    card = json.loads(md.with_suffix(".json").read_text())
    assert card["per_sensor"][0]["sensor"] == "insat3ds"
    code, out = _cli("model-card", "--alias", "nope")
    assert code == 1


def test_compare_gate_fails_a_challenger_that_is_not_better(pipeline) -> None:
    # Both aliases come from the same run, so the challenger cannot be better.
    _cli("register", "--alias", "challenger")
    code, out = _cli("compare", "--challenger", "challenger", "--champion", "champion", "--gate")
    assert code == 2, out
    assert _last_json(out)["challenger_better"] is False


def test_explain_logs_an_xai_run(pipeline) -> None:
    ckpt = pipeline["root"] / "runs" / "tiny" / "champion.pt"
    code, out = _cli(
        "explain",
        "--checkpoint",
        str(ckpt),
        "--cache-dir",
        str(pipeline["root"] / "cache"),
        "--crops-per-key",
        "24",
        "--crop",
        "32",
    )
    assert code == 0, out
    assert _last_json(out)["importance"]
    run = pipeline["client"].search_runs(
        [mlflow.get_experiment_by_name("antara-cli-test").experiment_id],
        filter_string="tags.group = 'explainability'",
    )[0]
    assert "explain/attribution.json" in [
        a.path for a in pipeline["client"].list_artifacts(run.info.run_id, "explain")
    ]


def test_compare_prefers_eval_runs_on_identical_crops(pipeline) -> None:
    cache = str(pipeline["root"] / "cache")
    code, out = _cli("evaluate", "--alias", "champion", "--cache-dir", cache)
    assert code == 0, out
    code, out = _cli("compare", "--challenger", "challenger", "--champion", "champion")
    assert code == 0, out
    assert "eval run eval-champion-test" in out
