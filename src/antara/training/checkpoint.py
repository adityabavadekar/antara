"""Resume and best-model checkpoints for a training run.

`last.pt` holds everything a killed run needs to continue as if it never stopped: weights,
optimizer, LR schedule, AMP scaler, the sampling RNG, loop counters and the MLflow run id.
Writes are atomic because Kaggle and preemptible GPUs kill processes mid-save.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import torch
from torch import nn

_STATE_FIELDS = ("epoch", "step", "best", "best_epoch", "stale", "history", "run_id")


@dataclass
class TrainState:
    epoch: int = 0
    step: int = 0
    best: float = float("-inf")
    best_epoch: int = 0
    stale: int = 0
    history: list[dict[str, float]] = field(default_factory=list)
    run_id: str | None = None
    rng_state: dict | None = None  # numpy bit_generator.state of the main-process RNG


def _atomic_save(obj: Any, path: Path) -> Path:
    """Save next to the target and rename, so a crash leaves the previous file intact."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            torch.save(obj, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


class CheckpointManager:
    """Owns `last.pt` (full resume state) and `best.pt` (weights selected by validation)."""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.last_path = self.run_dir / "last.pt"
        self.best_path = self.run_dir / "best.pt"

    def save_last(
        self,
        model: nn.Module,
        optimizer: torch.optim.Optimizer,
        scheduler: Any,
        scaler: torch.amp.GradScaler,
        state: TrainState,
    ) -> Path:
        payload = {
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict(),
            "scheduler": scheduler.state_dict(),
            "scaler": scaler.state_dict(),
            "rng": state.rng_state,
            **{k: v for k, v in asdict(state).items() if k in _STATE_FIELDS},
        }
        return _atomic_save(payload, self.last_path)

    def load_last(
        self,
        model: nn.Module,
        optimizer: torch.optim.Optimizer,
        scheduler: Any,
        scaler: torch.amp.GradScaler,
    ) -> TrainState | None:
        """Restore all four state dicts in place; None when there is nothing to resume."""
        if not self.last_path.exists():
            return None
        # weights_only=False: the payload carries the RNG state and history as plain Python objects.
        ckpt = torch.load(self.last_path, map_location="cpu", weights_only=False)
        model.load_state_dict(ckpt["model"])
        optimizer.load_state_dict(ckpt["optimizer"])
        scheduler.load_state_dict(ckpt["scheduler"])
        scaler.load_state_dict(ckpt["scaler"])
        return TrainState(
            **{k: ckpt[k] for k in _STATE_FIELDS if k in ckpt}, rng_state=ckpt.get("rng")
        )

    def save_best(self, model: nn.Module) -> Path:
        return _atomic_save(model.state_dict(), self.best_path)

    def load_best(self, model: nn.Module) -> None:
        model.load_state_dict(torch.load(self.best_path, map_location="cpu", weights_only=True))

    def verify(self, path: Path) -> dict[str, object]:
        """Prove a checkpoint deserializes before it is uploaded or trusted for a resume."""
        path = Path(path)
        ckpt = torch.load(path, map_location="cpu", weights_only=False)
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        info: dict[str, object] = {
            "path": str(path),
            "size_mb": round(path.stat().st_size / 1e6, 3),
            "sha256": digest.hexdigest(),
        }
        if isinstance(ckpt, dict) and "epoch" in ckpt:
            info["epoch"] = ckpt["epoch"]
        return info
