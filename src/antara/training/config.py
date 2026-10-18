"""Frozen per-run training config from `params.yaml` plus CLI overrides."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from antara.config import BT_PHYSICAL_MAX_K, BT_PHYSICAL_MIN_K, get_params, get_settings

# The serving pipeline normalizes over this band, so training must use the same one.
NORM_MIN_K = 180.0
NORM_MAX_K = 330.0


@dataclass(frozen=True)
class TrainConfig:
    run_name: str
    sensors: tuple[str, ...]
    gaps: tuple[int, ...]
    cadence_min: dict[str, int]
    # Train on a subset while still evaluating every sensor, e.g. to measure transfer to INSAT.
    train_sensors: tuple[str, ...] | None = None

    split_ratios: tuple[float, float, float] = (0.70, 0.10, 0.20)
    seed: int = 42
    epochs: int = 30
    steps_per_epoch: int = 300
    batch_size: int = 16
    crop_size: int = 256
    lr: float = 2e-3
    weight_decay: float = 1e-4
    pct_start: float = 0.1
    grad_clip_norm: float = 1.0
    amp: bool = True
    early_stop_patience: int = 8
    num_workers: int = 3

    arch: str = "gap_unet"
    arch_opts: dict[str, Any] = field(default_factory=dict)
    width: int = 32
    residual_scale: float = 0.25
    loss_weights: dict[str, float] = field(
        default_factory=lambda: {"l1": 1.0, "ssim": 0.2, "gradient": 0.1}
    )
    augment_hflip: bool = True
    augment_time_reversal: bool = True

    norm_min_k: float = NORM_MIN_K
    norm_max_k: float = NORM_MAX_K
    valid_min_k: float = BT_PHYSICAL_MIN_K
    valid_max_k: float = BT_PHYSICAL_MAX_K
    cloud_threshold_k: float = 240.0

    val_crops_per_key: int = 24
    test_crops_per_key: int = 48
    step_log_every: int = 25
    image_every: int = 5
    checkpoint_every: int = 10

    cache_dir: Path = Path("outputs/cache")
    output_dir: Path = Path("outputs/runs")
    experiment: str = "antara"
    group: str = "adhoc"
    note: str = ""
    git_sha: str = "unknown"
    # Recorded as a tag so the registry shows why an automated run happened.
    trigger_reason: str = "manual"
    log_baseline_run: bool = False
    # Where each sensor's frames are published; recorded as the source of every MLflow dataset input.
    dataset_url_template: str = "https://www.kaggle.com/datasets/pad1tya/antara-{sensor}-frames"

    @property
    def norm_range_k(self) -> float:
        return self.norm_max_k - self.norm_min_k

    @property
    def run_dir(self) -> Path:
        return self.output_dir / self.run_name

    @property
    def trained_sensors(self) -> tuple[str, ...]:
        return self.train_sensors or self.sensors

    def with_overrides(self, **overrides: Any) -> TrainConfig:
        """New config with the non-None overrides applied."""
        return replace(self, **{k: v for k, v in overrides.items() if v is not None})

    def as_params(self) -> dict[str, str]:
        """Flat, MLflow-safe view of every field. Paths and free text are left to tags."""
        skip = {
            "run_name",
            "cache_dir",
            "output_dir",
            "experiment",
            "group",
            "note",
            "git_sha",
            "trigger_reason",
            "dataset_url_template",
        }
        flat: dict[str, str] = {}
        for key, value in asdict(self).items():
            if key in skip:
                continue
            if isinstance(value, dict):
                flat.update({f"{key}.{k}": str(v) for k, v in value.items()})
            elif isinstance(value, (tuple, list)):
                flat[key] = ",".join(str(v) for v in value)
            else:
                flat[key] = str(value)
        return flat


def load_train_config(run_name: str, params: dict[str, Any] | None = None) -> TrainConfig:
    """Build a config from `params.yaml` (`data`, `split`, `triplets`, `train`, `model.<train.arch>`)."""
    params = params or get_params()
    train = params["train"]
    arch = str(train["arch"])
    model = params["model"][arch]
    ratios = params["split"]["ratios"]
    settings = get_settings()
    return TrainConfig(
        run_name=run_name,
        sensors=tuple(params["data"]["sensors"]),
        gaps=tuple(int(g) for g in params["triplets"]["gap_strides_min"]),
        cadence_min={k: int(v) for k, v in params["data"]["cadence_min"].items()},
        split_ratios=(float(ratios["train"]), float(ratios["val"]), float(ratios["test"])),
        seed=int(train["seed"]),
        epochs=int(train["epochs"]),
        steps_per_epoch=int(train["steps_per_epoch"]),
        batch_size=int(train["batch_size"]),
        crop_size=int(params["features"]["crop_size"]),
        lr=float(train["lr"]),
        weight_decay=float(train["weight_decay"]),
        pct_start=float(train["pct_start"]),
        grad_clip_norm=float(train["grad_clip_norm"]),
        amp=bool(train["amp"]),
        early_stop_patience=int(train["early_stop_patience"]),
        arch=arch,
        arch_opts={k: v for k, v in model.items() if k not in ("width", "residual_scale")},
        width=int(model["width"]),
        residual_scale=float(model["residual_scale"]),
        loss_weights={k: float(v) for k, v in train["loss"].items()},
        cloud_threshold_k=float(params["evaluate"]["cloud_dice_thresholds_k"][0]),
        output_dir=settings.outputs_root / "runs",
        cache_dir=settings.outputs_root / "cache",
        experiment=settings.mlflow_experiment,
    )
