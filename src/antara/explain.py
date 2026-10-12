"""When does the model fail: a per-crop SSIM surrogate over scene statistics, explained by SHAP and LIME."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import torch

SENSOR_CODES = {"goes19": 0, "himawari9": 1, "insat3ds": 2}
FEATURES = (
    "gap_min",
    "sensor_code",
    "cloud_fraction_240k",
    "cold_core_fraction_210k",
    "bt_mean_k",
    "bt_std_k",
    "change_k",
    "flow_magnitude_px",
    "flow_divergence",
    "edge_energy_k",
)
FEATURE_LABELS = {
    "gap_min": "Gap (min)",
    "sensor_code": "Sensor",
    "cloud_fraction_240k": "Cloud fraction < 240 K",
    "cold_core_fraction_210k": "Cold-core fraction < 210 K",
    "bt_mean_k": "Mean BT (K)",
    "bt_std_k": "BT spread (K)",
    "change_k": "Mean |T2 - T0| (K)",
    "flow_magnitude_px": "Cloud motion (px)",
    "flow_divergence": "Flow divergence",
    "edge_energy_k": "Edge energy (K/px)",
}


def _flow(x0: np.ndarray, x2: np.ndarray) -> np.ndarray:
    """Farneback flow T0 -> T2 on 8-bit crops, `[H, W, 2]` in pixels."""
    import cv2

    a = np.clip(x0 * 255, 0, 255).astype(np.uint8)
    b = np.clip(x2 * 255, 0, 255).astype(np.uint8)
    init = np.zeros((*a.shape, 2), np.float32)
    return np.asarray(cv2.calcOpticalFlowFarneback(a, b, init, 0.5, 4, 21, 3, 5, 1.1, 0))


def scene_features(x0: np.ndarray, x2: np.ndarray, gap: int, sensor: str, cfg: Any) -> dict:
    """Statistics of one input pair (normalized `[H, W]` crops); no ground truth needed."""
    scale, lo = cfg.norm_range_k, cfg.norm_min_k
    k0, k2 = x0 * scale + lo, x2 * scale + lo
    both = np.stack([k0, k2])
    flow = _flow(x0, x2)
    div = np.gradient(flow[..., 0], axis=1) + np.gradient(flow[..., 1], axis=0)
    gy, gx = np.gradient(k0)
    return {
        "gap_min": float(gap),
        "sensor_code": float(SENSOR_CODES.get(sensor, -1)),
        "cloud_fraction_240k": float((both < 240).mean()),
        "cold_core_fraction_210k": float((both < 210).mean()),
        "bt_mean_k": float(both.mean()),
        "bt_std_k": float(both.std()),
        "change_k": float(np.abs(k2 - k0).mean()),
        "flow_magnitude_px": float(np.hypot(flow[..., 0], flow[..., 1]).mean()),
        "flow_divergence": float(np.abs(div).mean()),
        "edge_energy_k": float(np.hypot(gx, gy).mean()),
    }


@torch.no_grad()
def crop_records(
    model: Any, sets: dict[tuple[str, int], torch.Tensor], device: torch.device, cfg: Any
) -> pd.DataFrame:
    """One row per evaluation crop: scene features, model and blend SSIM and L1."""
    from antara.training.losses import ssim

    rows = []
    for (sensor, gap), crops in sets.items():
        for i in range(0, len(crops), 32):
            c = crops[i : i + 32].to(device)
            x0, gt, x2 = c[:, 0:1], c[:, 1:2], c[:, 2:3]
            blend = 0.5 * (x0 + x2)
            pred = model(x0, x2, 0.5, float(gap)).float()
            s_model, s_blend = ssim(pred, gt).cpu(), ssim(blend, gt).cpu()
            l1 = ((pred - gt).abs().mean(dim=(1, 2, 3)) * cfg.norm_range_k).cpu()
            l1_blend = ((blend - gt).abs().mean(dim=(1, 2, 3)) * cfg.norm_range_k).cpu()
            a, b = x0[:, 0].cpu().numpy(), x2[:, 0].cpu().numpy()
            for j in range(len(c)):
                rows.append(
                    {
                        "sensor": sensor,
                        **scene_features(a[j], b[j], gap, sensor, cfg),
                        "ssim": float(s_model[j]),
                        "ssim_blend": float(s_blend[j]),
                        "l1_k": float(l1[j]),
                        "l1_k_blend": float(l1_blend[j]),
                    }
                )
    return pd.DataFrame(rows)


def explain(df: pd.DataFrame, target: str = "ssim", worst: int = 5, seed: int = 0) -> dict:
    """Fit the surrogate, then global SHAP importance and LIME on the worst crops."""
    import shap
    from lime.lime_tabular import LimeTabularExplainer
    from sklearn.ensemble import GradientBoostingRegressor
    from sklearn.model_selection import cross_val_score

    x, y = df[list(FEATURES)].to_numpy(), df[target].to_numpy()
    surrogate = GradientBoostingRegressor(
        n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8, random_state=seed
    )
    folds = min(5, max(2, len(df) // 20))
    r2 = cross_val_score(surrogate, x, y, cv=folds, scoring="r2")
    surrogate.fit(x, y)

    values = shap.TreeExplainer(surrogate).shap_values(x)
    importance = sorted(
        (
            {
                "feature": f,
                "label": FEATURE_LABELS[f],
                "mean_abs_shap": float(np.abs(values[:, i]).mean()),
                # Sign of the feature-SHAP correlation: does more of it raise or lower the target?
                "direction": float(np.sign(np.corrcoef(x[:, i], values[:, i])[0, 1]))
                if np.std(x[:, i]) > 0
                else 0.0,
            }
            for i, f in enumerate(FEATURES)
        ),
        key=lambda r: -float(r["mean_abs_shap"]),
    )

    lime = LimeTabularExplainer(
        x,
        feature_names=list(FEATURES),
        mode="regression",
        random_state=seed,
        discretize_continuous=True,
    )
    cases = []
    for idx in np.argsort(y)[:worst]:
        exp = lime.explain_instance(x[idx], surrogate.predict, num_features=4)
        cases.append(
            {
                "sensor": str(df.iloc[idx]["sensor"]),
                "gap_min": int(df.iloc[idx]["gap_min"]),
                target: float(y[idx]),
                "predicted": float(surrogate.predict(x[idx : idx + 1])[0]),
                "reasons": [{"rule": r, "weight": float(w)} for r, w in exp.as_list()],
            }
        )
    return {
        "target": target,
        "crops": len(df),
        "surrogate": "GradientBoostingRegressor",
        "surrogate_r2_cv": float(r2.mean()),
        "importance": importance,
        "worst_cases": cases,
        "_shap_values": values,
    }


def summary_figure(df: pd.DataFrame, result: dict) -> Any:
    """Mean |SHAP| bars and a beeswarm-style scatter for the top features."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    imp = result["importance"]
    values = result["_shap_values"]
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.5))
    axes[0].barh([r["label"] for r in imp][::-1], [r["mean_abs_shap"] for r in imp][::-1])
    axes[0].set_title(f"Mean |SHAP| on predicted {result['target'].upper()}")
    top = [r["feature"] for r in imp[:5]]
    for row, f in enumerate(top):
        i = FEATURES.index(f)
        v = df[f].to_numpy()
        span = np.ptp(v) or 1.0
        axes[1].scatter(
            values[:, i],
            np.full(len(v), row) + np.random.default_rng(row).uniform(-0.2, 0.2, len(v)),
            c=(v - v.min()) / span,
            cmap="coolwarm",
            s=8,
        )
    axes[1].set_yticks(range(len(top)), [FEATURE_LABELS[f] for f in top])
    axes[1].invert_yaxis()
    axes[1].axvline(0, c="gray", lw=0.8)
    axes[1].set_title("SHAP per crop (colour: feature value, low blue to high red)")
    fig.tight_layout()
    return fig
