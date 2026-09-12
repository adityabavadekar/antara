"""Corpus analysis over the ingest index.

Reads `index.csv`, not the frames, so a full report costs no decompression. Answers what
ingestion cannot: is the corpus usable, and balanced enough for per-sensor metrics to mean
anything.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import numpy as np


@dataclass
class Gap:
    after: datetime
    before: datetime
    minutes: float
    missing: int


def read_index(path: Path) -> list[dict]:
    """Rows with numerics coerced. Empty list when the index is absent."""
    if not path.exists():
        return []
    rows = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            for k in (
                "bt_min",
                "bt_max",
                "bt_mean",
                "bt_std",
                "nan_fraction",
                "cloud_fraction_240k",
                "cloud_fraction_260k",
            ):
                r[k] = float(r[k]) if r.get(k) else float("nan")
            for k in ("source_bytes", "stored_bytes"):
                r[k] = int(r[k]) if r.get(k) else 0
            r["timestamp"] = datetime.fromisoformat(r["timestamp"])
            rows.append(r)
    return sorted(rows, key=lambda r: r["timestamp"])


def find_gaps(rows: list[dict], cadence_min: float, tolerance_min: float = 1.0) -> list[Gap]:
    """Intervals wider than one nominal cadence.

    A gap costs three triplets, not one, since every window containing it fails.
    """
    gaps = []
    for a, b in pairwise(rows):
        delta = (b["timestamp"] - a["timestamp"]).total_seconds() / 60
        if delta > cadence_min + tolerance_min:
            gaps.append(Gap(a["timestamp"], b["timestamp"], delta, round(delta / cadence_min) - 1))
    return gaps


def triplet_yield(rows: list[dict], cadence_min: float, tolerance_min: float = 1.0) -> int:
    """Triplets this corpus would produce at the nominal cadence."""
    n = 0
    for i in range(len(rows) - 2):
        g1 = (rows[i + 1]["timestamp"] - rows[i]["timestamp"]).total_seconds() / 60
        g2 = (rows[i + 2]["timestamp"] - rows[i + 1]["timestamp"]).total_seconds() / 60
        if abs(g1 - cadence_min) <= tolerance_min and abs(g2 - cadence_min) <= tolerance_min:
            n += 1
    return n


def by_window(rows: list[dict]) -> dict[str, list[dict]]:
    """Group rows by window label, keeping time order within each."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r.get("window") or "unlabelled", []).append(r)
    return groups


def summarize(rows: list[dict], cadence_min: float) -> dict:
    """Per-sensor summary: coverage, completeness, storage, scene statistics.

    Completeness, gaps and triplets are computed per window and summed, never over the whole
    index. Windows are deliberately months apart, so one continuous span reports the space
    between them as missing data, which read as 20,923 missing frames against 5 real gaps.
    """
    if not rows:
        return {}
    groups = by_window(rows)

    expected = 0
    gaps: list[Gap] = []
    triplets = 0
    for g in groups.values():
        span = (g[-1]["timestamp"] - g[0]["timestamp"]).total_seconds() / 60
        expected += int(span / cadence_min) + 1
        gaps += find_gaps(g, cadence_min)
        triplets += triplet_yield(g, cadence_min)

    ts = [r["timestamp"] for r in rows]
    src = sum(r["source_bytes"] for r in rows)
    out = sum(r["stored_bytes"] for r in rows)
    return {
        "frames": len(rows),
        "first": ts[0],
        "last": ts[-1],
        "span_days": sum(
            (g[-1]["timestamp"] - g[0]["timestamp"]).total_seconds() / 86400
            for g in groups.values()
        ),
        "expected_frames": expected,
        "completeness": len(rows) / expected if expected else 0.0,
        "gaps": len(gaps),
        "missing_frames": sum(g.missing for g in gaps),
        "largest_gap_min": max((g.minutes for g in gaps), default=0.0),
        "triplets": triplets,
        "source_gb": src / 1e9,
        "stored_gb": out / 1e9,
        "compression": src / out if out else 0.0,
        "windows": Counter(r["window"] for r in rows if r.get("window")),
        "bt_mean": float(np.nanmean([r["bt_mean"] for r in rows])),
        "bt_min": float(np.nanmin([r["bt_min"] for r in rows])),
        "bt_max": float(np.nanmax([r["bt_max"] for r in rows])),
        "nan_fraction": float(np.nanmean([r["nan_fraction"] for r in rows])),
        "cloud_240k": float(np.nanmean([r["cloud_fraction_240k"] for r in rows])),
        "cloud_260k": float(np.nanmean([r["cloud_fraction_260k"] for r in rows])),
    }


def report(index_paths: dict[str, Path], cadence_min: dict[str, float]) -> str:
    """Text report across sensors, plus the cross-sensor balance check."""
    lines: list[str] = []
    totals: dict[str, dict] = {}

    for sensor, path in sorted(index_paths.items()):
        rows = read_index(path)
        if not rows:
            lines += [f"{sensor}: no index at {path}", ""]
            continue
        s = summarize(rows, cadence_min[sensor])
        totals[sensor] = s
        lines += [
            f"{sensor}",
            "-" * len(sensor),
            f"  frames        {s['frames']} of {s['expected_frames']} expected"
            f"  ({s['completeness'] * 100:.1f}% complete)",
            f"  coverage      {s['first']:%Y-%m-%d %H:%M} .. {s['last']:%Y-%m-%d %H:%M}"
            f"  ({s['span_days']:.1f} days across {len(s['windows']) or 1} window(s))",
            f"  gaps          {s['gaps']}, {s['missing_frames']} frames missing,"
            f" largest {s['largest_gap_min']:.0f} min",
            f"  triplets      {s['triplets']} at {cadence_min[sensor]:.0f}-min cadence",
            f"  storage       {s['source_gb']:.2f} GB raw -> {s['stored_gb']:.2f} GB"
            f"  (x{s['compression']:.1f})",
            f"  brightness    {s['bt_min']:.1f} .. {s['bt_max']:.1f} K, mean {s['bt_mean']:.1f} K",
            f"  off-disk      {s['nan_fraction'] * 100:.1f}% NaN",
            f"  cloud cover   {s['cloud_240k'] * 100:.1f}% below 240 K,"
            f" {s['cloud_260k'] * 100:.1f}% below 260 K",
        ]
        if s["windows"]:
            for w, n in s["windows"].most_common():
                lines.append(f"    {w:<28} {n} frames")
        lines.append("")

    if len(totals) > 1:
        lines += ["balance", "-------"]
        tri = {k: v["triplets"] for k, v in totals.items()}
        total = sum(tri.values()) or 1
        for k, v in sorted(tri.items(), key=lambda x: -x[1]):
            lines.append(f"  {k:<12} {v:6d} triplets  {v / total * 100:5.1f}%")
        low = min(tri, key=lambda k: tri[k])
        if tri[low] / total < 0.15:
            lines.append(
                f"  {low} is {tri[low] / total * 100:.1f}% of the corpus, so per-sensor"
                " metrics on it will have little statistical power"
            )
        lines.append("")

    return "\n".join(lines)


def plots(index_paths: dict[str, Path], cadence_min: dict[str, float], out_dir: Path | None = None):
    """Six panels over the index. Returns the figure; saves it when `out_dir` is given.

    Returning the figure is what renders inline on Kaggle; `out_dir` is for headless runs.
    """
    import matplotlib

    if out_dir is not None:
        matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt

    data = {s: read_index(p) for s, p in sorted(index_paths.items())}
    data = {s: r for s, r in data.items() if r}
    if not data:
        raise ValueError("no index rows to plot")

    fig, ax = plt.subplots(2, 3, figsize=(16, 8))
    fig.suptitle("Corpus analysis", fontsize=13)

    # Coverage: one row per sensor, a mark per frame, so gaps read as whitespace.
    a = ax[0][0]
    for i, (s, rows) in enumerate(data.items()):
        a.plot([r["timestamp"] for r in rows], [i] * len(rows), "|", ms=8, label=s)
    a.set_yticks(range(len(data)))
    a.set_yticklabels(list(data))
    a.set_title("Temporal coverage")
    a.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    a.grid(axis="x", alpha=0.3)

    # Gap histogram in units of nominal cadence: 1.0 means no gap.
    a = ax[0][1]
    for s, rows in data.items():
        deltas = [
            (b["timestamp"] - x["timestamp"]).total_seconds() / 60 / cadence_min[s]
            for x, b in pairwise(rows)
        ]
        if deltas:
            a.hist(deltas, bins=30, alpha=0.6, label=s)
    a.set_title("Frame spacing / nominal cadence")
    a.set_yscale("log")
    a.legend(fontsize=8)

    # BT distribution, the drift reference.
    a = ax[0][2]
    for s, rows in data.items():
        a.hist([r["bt_mean"] for r in rows], bins=30, alpha=0.6, label=s)
    a.set_title("Mean brightness temperature (K)")
    a.legend(fontsize=8)

    # Cloud fraction over time: the regime signal.
    a = ax[1][0]
    for s, rows in data.items():
        a.plot(
            [r["timestamp"] for r in rows],
            [r["cloud_fraction_240k"] * 100 for r in rows],
            ".-",
            ms=3,
            lw=0.8,
            label=s,
        )
    a.set_title("Deep convective cover, < 240 K (%)")
    a.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    a.legend(fontsize=8)

    # Triplet yield per sensor, which is what training actually consumes.
    a = ax[1][1]
    tri = {s: triplet_yield(r, cadence_min[s]) for s, r in data.items()}
    a.bar(list(tri), list(tri.values()))
    a.set_title("Triplet yield")
    for i, v in enumerate(tri.values()):
        a.text(i, v, str(v), ha="center", va="bottom", fontsize=9)

    # Storage: raw against stored, so the compression claim is visible.
    a = ax[1][2]
    idx = np.arange(len(data))
    raw = [sum(r["source_bytes"] for r in rows) / 1e9 for rows in data.values()]
    kept = [sum(r["stored_bytes"] for r in rows) / 1e9 for rows in data.values()]
    a.bar(idx - 0.2, raw, 0.4, label="raw")
    a.bar(idx + 0.2, kept, 0.4, label="stored")
    a.set_xticks(idx)
    a.set_xticklabels(list(data))
    a.set_title("Storage (GB)")
    a.legend(fontsize=8)

    fig.tight_layout()
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = out_dir / "corpus_analysis.png"
        fig.savefig(dst, dpi=120, bbox_inches="tight")
        plt.close(fig)
        return dst
    return fig
