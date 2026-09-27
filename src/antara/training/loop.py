"""Training loop: fit() wires data, model, losses, checkpoints and tracking together.

Robustness choices, each learned from a failed or misleading run:
- The checkpoint validation selects is the one tested, and selection is by val SSIM, labeled so.
- Resume restores optimizer, scheduler, scaler and the MLflow run, so the LR schedule and the
  run's charts continue instead of restarting.
- `last.pt` is saved before an epoch's metrics are logged, so a resumed run never repeats an
  epoch; step metrics the killed epoch already logged are not re-logged.
- The scheduler only steps when AMP did not skip the optimizer step.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from itertools import islice

import torch
import torch.nn as nn

from antara.training.checkpoint import CheckpointManager, TrainState
from antara.training.config import TrainConfig
from antara.training.data import FrameCache, TripletIndex, fixed_eval_set, train_loader
from antara.training.figures import gap_figure, history_figure, triplet_figure
from antara.training.losses import LossComputer
from antara.training.metrics import evaluate
from antara.training.model import build_model
from antara.training.tracking import RunLogger, log_baseline_run

log = logging.getLogger(__name__)


def _forward(
    model: nn.Module, x0: torch.Tensor, x2: torch.Tensor, gaps: torch.Tensor
) -> torch.Tensor:
    """The gap is a scalar input to the model, so a mixed batch runs once per gap."""
    pred = torch.empty_like(x0)
    for g in gaps.unique():
        m = gaps == g
        pred[m] = model(x0[m], x2[m], 0.5, float(g)).to(pred.dtype)
    return pred


def _last_logged_step(run_id: str, key: str) -> int:
    from mlflow import MlflowClient

    return max((m.step for m in MlflowClient().get_metric_history(run_id, key)), default=0)


def check_loss_grads(
    model: nn.Module, batch: torch.Tensor, gaps: torch.Tensor, losses: LossComputer
) -> list[str]:
    """Loss terms whose gradients are non-finite, found by backpropagating each one alone."""
    x0, gt, x2 = batch[:, 0:1], batch[:, 1:2], batch[:, 2:3]
    terms = losses(_forward(model, x0, x2, gaps), gt)
    bad = []
    for name in LossComputer.TERMS:
        model.zero_grad(set_to_none=True)
        terms[name].backward(retain_graph=True)
        if any(p.grad is not None and not torch.isfinite(p.grad).all() for p in model.parameters()):
            bad.append(name)
    model.zero_grad(set_to_none=True)
    return bad


def train_step(
    model: nn.Module,
    batch: torch.Tensor,
    gaps: torch.Tensor,
    opt: torch.optim.Optimizer,
    sched: torch.optim.lr_scheduler.LRScheduler,
    scaler: torch.amp.GradScaler,
    losses: LossComputer,
    cfg: TrainConfig,
) -> dict[str, float]:
    x0, gt, x2 = batch[:, 0:1], batch[:, 1:2], batch[:, 2:3]
    with torch.autocast(batch.device.type, dtype=torch.float16, enabled=scaler.is_enabled()):
        pred = _forward(model, x0, x2, gaps)
    terms = losses(pred, gt)

    opt.zero_grad(set_to_none=True)
    scaler.scale(terms["total"]).backward()
    scaler.unscale_(opt)
    grad_norm = float(nn.utils.clip_grad_norm_(model.parameters(), cfg.grad_clip_norm))
    scale_before = scaler.get_scale()
    scaler.step(opt)
    scaler.update()
    if scaler.get_scale() >= scale_before:
        sched.step()

    with torch.no_grad():
        pred = pred.float()
        blend = 0.5 * (x0 + x2)
        stats = {f"loss_{k}": float(v) for k, v in terms.items()}
        stats.update({f"loss_{k}": v for k, v in losses.weighted(terms).items()})
        stats["l1_k"] = float((pred - gt).abs().mean()) * cfg.norm_range_k
        stats["residual_k"] = float((pred - blend).abs().mean()) * cfg.norm_range_k
        stats["grad_norm"] = grad_norm
    return stats


def fit(cfg: TrainConfig, resume: bool = True) -> dict[str, float]:
    """Train, select on val SSIM, test the selected checkpoint, log everything. Returns test metrics."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    # CUDA must initialize before thousands of frames are memory-mapped.
    torch.zeros(1, device=device)
    torch.manual_seed(cfg.seed)
    amp = cfg.amp and device.type == "cuda"

    cache = FrameCache(cfg.cache_dir)
    index = TripletIndex(cache, cfg)
    losses = LossComputer(cfg.loss_weights)
    val_sets = fixed_eval_set(cache, index, cfg, "val", cfg.val_crops_per_key, seed=1)
    test_sets = fixed_eval_set(cache, index, cfg, "test", cfg.test_crops_per_key, seed=2)
    for split, sets in (("val", val_sets), ("test", test_sets)):
        if not sets:
            raise ValueError(
                f"no {split} triplets in the cache at {cfg.cache_dir}: the {split} window of "
                f"split ratios {cfg.split_ratios} is too short for gaps {cfg.gaps}"
            )
    base_val = evaluate(None, val_sets, device, cfg, losses)
    base_test = evaluate(None, test_sets, device, cfg, losses)

    model = build_model(cfg.width, cfg.residual_scale).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    sched = torch.optim.lr_scheduler.OneCycleLR(
        opt, max_lr=cfg.lr, total_steps=cfg.epochs * cfg.steps_per_epoch, pct_start=cfg.pct_start
    )
    scaler = torch.amp.GradScaler(device.type, enabled=amp)
    ckpt = CheckpointManager(cfg.run_dir)
    state = ckpt.load_last(model, opt, sched, scaler) if resume else None
    fresh = state is None
    state = state or TrainState()
    tables = {split: index.table(split) for split in ("train", "val", "test")}

    if fresh and cfg.log_baseline_run:
        log_baseline_run(cfg, index.lineage(), index.counts(), tables, base_val, base_test)

    with RunLogger(cfg) as tracker:
        state.run_id = tracker.start(resume_run_id=state.run_id)
        if fresh:
            tracker.log_setup(index.lineage(), index.counts(), tables, base_val)
            tracker.set_tags(
                {"amp": str(amp), "device": torch.cuda.get_device_name(0) if amp else "cpu"}
            )
        else:
            log.info("resuming run %s after epoch %d", state.run_id, state.epoch)
        logged_steps_until = (
            0 if fresh else _last_logged_step(state.run_id, "train_step/loss_total")
        )

        for epoch in range(state.epoch + 1, cfg.epochs + 1):
            model.train()
            started = time.time()
            sums: dict[str, float] = defaultdict(float)
            window: dict[str, float] = defaultdict(float)
            window_start, window_n = time.time(), 0
            if device.type == "cuda":
                torch.cuda.reset_peak_memory_stats()

            loader = train_loader(cache, index, cfg, epoch_seed=epoch)
            for batch, gaps in islice(loader, cfg.steps_per_epoch):
                batch, gaps = batch.to(device, non_blocking=True), gaps.to(device)
                if state.step == 0:
                    bad = check_loss_grads(model, batch, gaps, losses)
                    tracker.set_tags({"grad_check_nonfinite_terms": ",".join(bad) or "none"})
                stats = train_step(model, batch, gaps, opt, sched, scaler, losses, cfg)
                state.step += 1
                for k, v in stats.items():
                    sums[k] += v
                    window[k] += v
                window_n += 1

                if state.step % cfg.step_log_every == 0:
                    elapsed = max(time.time() - window_start, 1e-6)
                    if state.step > logged_steps_until:
                        metrics = {f"train_step/{k}": v / window_n for k, v in window.items()}
                        metrics["train_step/lr"] = float(sched.get_last_lr()[0])
                        metrics["train_step/samples_per_sec"] = window_n * cfg.batch_size / elapsed
                        if device.type == "cuda":
                            metrics["train_step/gpu_mem_gb"] = torch.cuda.memory_allocated() / 1e9
                        tracker.log_step(metrics, state.step)
                    window, window_start, window_n = defaultdict(float), time.time(), 0

            val = evaluate(model, val_sets, device, cfg, losses)
            if val["ssim_mean"] > state.best:
                state.best, state.best_epoch, state.stale = val["ssim_mean"], epoch, 0
                ckpt.save_best(model)
            else:
                state.stale += 1

            metrics = {f"train/{k}": v / cfg.steps_per_epoch for k, v in sums.items()}
            metrics.update({f"val/{k}": v for k, v in val.items()})
            metrics.update(
                {
                    "train/lr": float(sched.get_last_lr()[0]),
                    "train/amp_scale": scaler.get_scale() if amp else 1.0,
                    "val/ssim_gain_over_blend": val["ssim_mean"] - base_val["ssim_mean"],
                    "val/l1_k_gain_over_blend": base_val["l1_k_mean"] - val["l1_k_mean"],
                    "val/is_best": float(state.best_epoch == epoch),
                    "val/best_ssim_mean": state.best,
                    "val/epochs_without_gain": float(state.stale),
                    "sys/epoch_minutes": (time.time() - started) / 60,
                }
            )
            if device.type == "cuda":
                metrics["sys/gpu_peak_mem_gb"] = torch.cuda.max_memory_allocated() / 1e9
            state.epoch = epoch
            state.history.append(
                {
                    "epoch": float(epoch),
                    **metrics,
                    "baseline/ssim_mean": base_val["ssim_mean"],
                    "baseline/l1_k_mean": base_val["l1_k_mean"],
                }
            )
            ckpt.save_last(model, opt, sched, scaler, state)
            tracker.log_epoch(metrics, epoch)

            if epoch == 1 or epoch % cfg.image_every == 0 or epoch == cfg.epochs:
                tracker.log_figure(
                    triplet_figure(
                        model, val_sets, device, cfg, f"{cfg.run_name}, validation, epoch {epoch}"
                    ),
                    f"progress/val_triplets_epoch{epoch:03d}.png",
                )
            if epoch % cfg.checkpoint_every == 0:
                tracker.log_artifact(ckpt.last_path, f"checkpoints/epoch_{epoch:03d}")
            log.info(
                "epoch %d loss %.4f val_ssim %.4f val_l1_k %.3f best_epoch %d",
                epoch,
                metrics["train/loss_total"],
                val["ssim_mean"],
                val["l1_k_mean"],
                state.best_epoch,
            )
            if state.stale >= cfg.early_stop_patience:
                tracker.set_tags({"early_stopped_at_epoch": str(epoch)})
                break

        ckpt.load_best(model)
        test = evaluate(model, test_sets, device, cfg, losses)
        tracker.log_test(test, base_test)
        tracker.set_tags({"best_epoch": str(state.best_epoch)})
        tracker.log_figure(
            triplet_figure(model, test_sets, device, cfg, f"{cfg.run_name}, test"),
            "report/test_triplets.png",
        )
        tracker.log_figure(gap_figure(test, base_test), "report/test_per_gap_vs_blend.png")
        tracker.log_figure(history_figure(state.history), "report/training_history.png")
        tracker.log_model(
            model,
            {
                "architecture": "GapUNet",
                "params_count": sum(p.numel() for p in model.parameters()),
                "selection_metric": "val/ssim_mean",
                "selection_mode": "max",
                "best_epoch": state.best_epoch,
                "best_val_ssim_mean": state.best,
                "input": "x0, x2: [N,1,H,W] BT normalized over norm_min_k..norm_max_k; time_step; gap_min",
                **cfg.as_params(),
            },
        )
        return test
