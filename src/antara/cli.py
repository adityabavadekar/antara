from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, TypedDict

import typer

from antara.config import get_settings
from antara.data.types import STORE_SUFFIX

app = typer.Typer(add_completion=False, help="Antara pipeline commands.")


class IngestLimits(TypedDict, total=False):
    list_workers: int
    fetch_ahead: int
    segment_workers: int
    min_free_bytes: int
    max_stored_bytes: int


def _limits(params: dict) -> IngestLimits:
    """Concurrency and storage limits from `params.yaml:ingest`."""
    ing = params.get("ingest") or {}
    out: IngestLimits = {}
    for k in ("list_workers", "fetch_ahead", "segment_workers"):
        if ing.get(k) is not None:
            out[k] = int(ing[k])  # type: ignore[literal-required]
    for key, gb in (("min_free_bytes", "min_free_gb"), ("max_stored_bytes", "max_stored_gb")):
        if ing.get(gb) is not None:
            out[key] = int(float(ing[gb]) * 1e9)  # type: ignore[literal-required]
    return out


@app.command()
def ingest(
    sensor: str,
    start: str,
    end: str,
    window: str | None = None,
    limit: int | None = None,
    progress: bool = True,
) -> None:
    """Fetch, extract and index frames for one sensor over a time range.

    `start` and `end` are ISO-8601. Re-running skips granules already indexed.
    """
    import logging
    from datetime import UTC, datetime

    from antara.config import get_params
    from antara.data.ingest import ingest_window

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    s = get_settings()
    limits = _limits(get_params())

    def iso(v: str) -> datetime:
        d = datetime.fromisoformat(v)
        return d if d.tzinfo else d.replace(tzinfo=UTC)

    token = None
    if sensor.startswith("insat"):
        from antara.data.insat import token as get_token

        if not (s.mosdac_username and s.mosdac_password):
            raise typer.BadParameter("MOSDAC_USERNAME and MOSDAC_PASSWORD are required")
        token, _, _ = get_token(s.mosdac_username, s.mosdac_password)

    bar = None
    if progress:
        logging.getLogger("antara.data.ingest").setLevel(logging.WARNING)
        try:
            from tqdm.auto import tqdm

            bar = tqdm(unit="granule", desc=sensor, total=1)
        except ImportError:
            pass

    def on_progress(p) -> None:
        if bar is None:
            return
        bar.total = max(p.total, 1)
        bar.n = p.done + p.skipped + p.failed
        bar.set_postfix_str(p.line(), refresh=True)

    result = ingest_window(
        sensor=sensor,
        start=iso(start),
        end=iso(end),
        raw_dir=s.data_root / "raw" / sensor,
        out_dir=s.data_root / "frames" / sensor,
        index_path=s.data_root / "frames" / sensor / "index.csv",
        window=window,
        token=token,
        limit=limit,
        on_progress=on_progress if bar else None,
        **limits,
    )
    if bar:
        bar.close()
    typer.echo(result.line())


@app.command()
def sync(
    sensor: str | None = None,
    window: str | None = None,
    days: int | None = None,
    until: str | None = None,
    limit: int | None = None,
    publish: bool | None = None,
) -> None:
    """Ingest every configured window for every configured sensor, then report.

    The whole data loop in one command, so Airflow, Kaggle and a local shell invoke the same
    thing. Idempotent: indexed frames are skipped, so a re-run resumes a partial one.

    `--days N` ingests the trailing N days instead, which is what the scheduled updater runs.

    `--publish` pushes each sensor's frames to its Kaggle Dataset afterwards. It defaults on
    when running on Kaggle, where `/kaggle/working` is wiped at session end and an unpublished
    run is simply lost.
    """
    import logging
    import shutil
    from datetime import UTC, date, datetime, time, timedelta

    from antara.config import get_params
    from antara.data.eda import report
    from antara.data.ingest import ingest_window
    from antara.data.types import MIN_FREE_BYTES

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    s = get_settings()
    params = get_params()
    cadence = {k: float(v) for k, v in params["data"]["cadence_min"].items()}
    order = params["data"].get("ingest_order") or list(cadence)
    sensors = [sensor] if sensor else [x for x in order if x in cadence]
    limits = _limits(params)

    def _utc(v: object) -> datetime:
        """A `date` from YAML, a `datetime`, or an ISO string, all as aware UTC."""
        if isinstance(v, datetime):
            return v if v.tzinfo else v.replace(tzinfo=UTC)
        if isinstance(v, date):
            return datetime.combine(v, time(), tzinfo=UTC)
        return datetime.fromisoformat(str(v)).replace(tzinfo=UTC)

    if days is not None:
        end = _utc(until) if until else datetime.now(UTC)
        windows = [("recent", end - timedelta(days=days), end)]
    else:
        windows = [
            (w["name"], _utc(w["start"]), _utc(w["end"]))
            for w in params["data"]["windows"]
            if window is None or w["name"] == window
        ]
    if not windows:
        typer.echo("no windows to ingest: set data.windows or pass --days")
        raise typer.Exit(1)

    token = None
    failures = 0
    stopped = False
    skipped: list[str] = []
    for name in sensors:
        if name.startswith("insat"):
            if not (s.mosdac_username and s.mosdac_password):
                # Fail, not skip: a green task that ingested nothing hides the missing credential.
                typer.echo(f"{name}: MOSDAC_USERNAME/MOSDAC_PASSWORD not set, cannot ingest")
                skipped.append(name)
                continue
            if token is None:
                from antara.data.insat import token as get_token

                token, _, _ = get_token(s.mosdac_username, s.mosdac_password)
        frames = s.data_root / "frames" / name
        frames.mkdir(parents=True, exist_ok=True)
        for label, start, end in windows:
            # A day at a time, so a halt lands on a boundary and the log stays legible.
            day = start
            while day < end:
                stop = min(day + timedelta(days=1), end)
                free = shutil.disk_usage(frames).free
                stored = sum(f.stat().st_size for f in frames.glob(f"*{STORE_SUFFIX}"))
                floor = limits.get("min_free_bytes", MIN_FREE_BYTES)
                if free < floor:
                    typer.echo(
                        f"{free / 1e9:.1f} GB free, below the {floor / 1e9:.1f} GB floor. "
                        "Free some disk, or lower ingest.min_free_gb in params.yaml."
                    )
                    stopped = True
                    break
                ceiling = limits.get("max_stored_bytes")
                if ceiling and stored >= ceiling:
                    typer.echo(f"{name} holds {stored / 1e9:.1f} GB, at ceiling, stopping")
                    stopped = True
                    break
                try:
                    p = ingest_window(
                        sensor=name,
                        start=day,
                        end=stop,
                        raw_dir=s.data_root / "raw" / name,
                        out_dir=frames,
                        index_path=frames / "index.csv",
                        window=label,
                        token=token,
                        limit=limit,
                        **limits,
                    )
                    typer.echo(f"{name} {label} {day:%Y-%m-%d}: {p.line()}")
                    failures += p.failed
                except Exception as exc:
                    failures += 1
                    typer.echo(f"{name} {label} {day:%Y-%m-%d}: FAILED {exc}")
                day = stop
            if stopped:
                break
        if stopped:
            break

    paths = {x: s.data_root / "frames" / x / "index.csv" for x in sensors}
    out_dir = s.outputs_root / "eda"
    out_dir.mkdir(parents=True, exist_ok=True)
    text = report(paths, cadence)
    (out_dir / "corpus_analysis.txt").write_text(text)
    typer.echo(text)
    typer.echo(f"wrote {out_dir / 'corpus_analysis.txt'}")

    if publish is None:
        publish = s.environment == "kaggle"
    if publish:
        from antara.data.publish import credentials_present

        if not credentials_present():
            typer.echo("publish requested but no Kaggle credentials found")
            failures += 1
        else:
            cfg = params.get("publish") or {}
            sha = _git_sha(s.params_path.parent)
            for name in sensors:
                try:
                    typer.echo(
                        _publish_sensor(
                            name, s.data_root / "frames" / name, cadence[name], cfg, sha
                        )
                    )
                except Exception as exc:
                    failures += 1
                    typer.echo(f"{name}: publish FAILED {exc}")

    if skipped:
        typer.echo(f"no credentials for: {', '.join(skipped)}")
    if failures or stopped or skipped:
        raise typer.Exit(1)


def _owner(cfg: dict) -> str:
    """`publish.owner`, else `KAGGLE_USERNAME`, else the authenticated Kaggle CLI account."""
    if owner := cfg.get("owner"):
        return str(owner)
    if owner := os.environ.get("KAGGLE_USERNAME"):
        return owner
    from antara.data.publish import cli_username

    if owner := cli_username():
        return owner
    raise typer.BadParameter(
        "no Kaggle account: set publish.owner in params.yaml or KAGGLE_USERNAME, "
        "or authenticate the Kaggle CLI"
    )


def _git_sha(cwd: Path) -> str:
    """Short HEAD for lineage; env var or stamped file wins as the Kaggle tarball has no `.git`."""
    import os
    import subprocess

    if sha := os.environ.get("ANTARA_GIT_SHA"):
        return sha
    if (stamp := cwd / "GIT_SHA").is_file():
        return stamp.read_text().strip() or "unknown"
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=cwd
        )
        return out.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def _publish_sensor(
    sensor: str,
    frames: Path,
    cadence_min: float,
    cfg: dict,
    sha: str,
    dry_run: bool = False,
    quiet: bool = False,
) -> str:
    """Push one sensor's frames, or describe the push when `dry_run`."""
    from datetime import UTC, datetime

    from antara.config import get_params
    from antara.data.eda import read_index, summarize
    from antara.data.publish import dataset_card
    from antara.data.publish import publish as push

    rows = read_index(frames / "index.csv")
    if not rows:
        return f"{sensor}: no frames, skipping"

    params = get_params()
    stats = summarize(rows, cadence_min)
    slug = cfg["slug_template"].format(owner=_owner(cfg), sensor=sensor)
    title = cfg["title_template"].format(sensor=sensor)
    notes = (
        f"{stats['frames']} frames · "
        f"{stats['first']:%Y-%m-%d} to {stats['last']:%Y-%m-%d} · "
        f"{stats['triplets']} triplets · {stats['stored_gb']:.2f} GB · git {sha}"
    )
    if dry_run:
        return f"{slug}\n  {title}\n  {notes}"

    lineage = {
        "git_sha": sha,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": get_settings().environment,
    }
    sensor_cfg = {
        "band": params["data"]["bands"].get(sensor),
        "cadence_min": cadence_min,
        "regimes": {w["name"]: w.get("regime", "") for w in params["data"].get("windows") or []},
        "attribution": (cfg.get("attribution") or {}).get(sensor, ""),
    }
    from antara.data.publish import SENSORS

    manifest = {
        "sensor": sensor,
        "platform": SENSORS.get(sensor, {}).get("platform"),
        "instrument": SENSORS.get(sensor, {}).get("instrument"),
        "product": SENSORS.get(sensor, {}).get("product"),
        "subsatellite_lon": SENSORS.get(sensor, {}).get("subsatellite_lon"),
        "grid": SENSORS.get(sensor, {}).get("grid"),
        "layout": {"frames": "frames/*.npz", "index": "index.csv"},
        "processing": [
            "planck_inversion" if sensor == "goes19" else "in_granule_calibration",
            "float16_cast",
            "deflate_compress",
        ],
        "not_applied": ["reproject", "regrid", "normalise", "crop", "gapfill", "cloudmask"],
        "frames": stats["frames"],
        "triplets": stats["triplets"],
        "coverage": [stats["first"], stats["last"]],
        "windows": dict(stats["windows"]),
        "stored_bytes": int(stats["stored_gb"] * 1e9),
        "band": sensor_cfg["band"],
        "cadence_min": cadence_min,
        "store_dtype": params["ingest"]["store_dtype"],
        "lineage": lineage,
    }
    return push(
        frames,
        slug,
        title,
        notes,
        keep_versions=cfg["keep_versions"],
        quiet=quiet,
        readme=dataset_card(sensor, stats, rows, sensor_cfg, lineage),
        manifest=manifest,
        description=notes,
    ).line()


@app.command()
def publish(
    sensor: str | None = None,
    dry_run: bool = False,
    quiet: bool = False,
) -> None:
    """Push each sensor's frames to its private Kaggle Dataset, versioning if it exists.

    The slug is stable, so a re-run adds a version rather than a second dataset, and the notes
    carry the frame count, coverage and commit that produced it.
    """
    import logging

    from antara.config import get_params
    from antara.data.publish import credentials_present

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    s = get_settings()
    params = get_params()
    cfg = params.get("publish") or {}
    cadence = {k: float(v) for k, v in params["data"]["cadence_min"].items()}
    sensors = [sensor] if sensor else list(cadence)

    if not dry_run and not credentials_present():
        typer.echo("no Kaggle credentials: set KAGGLE_USERNAME and KAGGLE_KEY")
        raise typer.Exit(1)

    sha = _git_sha(s.params_path.parent)
    failures = 0
    for name in sensors:
        try:
            typer.echo(
                _publish_sensor(
                    name,
                    s.data_root / "frames" / name,
                    cadence[name],
                    cfg,
                    sha,
                    dry_run=dry_run,
                    quiet=quiet,
                )
            )
        except Exception as exc:
            failures += 1
            typer.echo(f"{name}: FAILED {exc}")

    if failures:
        raise typer.Exit(1)


@app.command()
def config() -> None:
    """Print the resolved environment and paths: where data will actually land."""
    s = get_settings()
    typer.echo(f"environment  {s.environment}")
    typer.echo(f"params       {s.params_path}")
    typer.echo(f"data_root    {s.data_root}")
    typer.echo(f"outputs_root {s.outputs_root}")
    typer.echo(f"model_alias  {s.model_alias}")
    from antara.data.publish import credentials_present

    # Ask the publisher: Kaggle authenticates from ~/.kaggle or a kernel token, not from .env.
    creds = {
        "mosdac": bool(s.mosdac_username and s.mosdac_password),
        "kaggle": credentials_present(),
    }
    typer.echo("credentials  " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in creds.items()))


@app.command("kaggle-run")
def kaggle_run(
    kernel: str = "antara-data-loop",
    sensor: str = "goes19",
    sync_source: bool = True,
    timeout_min: int = 120,
) -> None:
    """Run the data loop on Kaggle and confirm the dataset landed.

    What Airflow calls: the schedule stays on the host, the ingest runs where the disk is.
    Fails if the kernel errors or the dataset lacks frames or an index.
    """
    import logging
    import subprocess

    from antara.config import get_params
    from antara.kaggle import dataset_ready, run_kernel

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    s = get_settings()
    cfg = get_params().get("publish") or {}
    root = s.params_path.parent
    slug = f"{_owner(cfg)}/{kernel}"

    if sync_source:
        subprocess.run(
            [sys.executable, str(root / "scripts" / "kaggle_sync.py"), "--kernel-only"],
            cwd=root,
            check=True,
        )
        subprocess.run(
            [sys.executable, str(root / "scripts" / "kaggle_sync.py"), "--notes", "airflow sync"],
            cwd=root,
            check=True,
        )

    run = run_kernel(
        root / "scripts" / "kernel",
        slug,
        s.outputs_root / "kaggle",
        timeout_s=timeout_min * 60,
    )
    typer.echo(run.line())
    typer.echo(run.log_tail)
    if not run.ok:
        raise typer.Exit(1)

    info = dataset_ready(cfg["slug_template"].format(owner=_owner(cfg), sensor=sensor))
    typer.echo(
        f"{info['slug']}: {info['frames']} frames, {info['bytes'] / 1e9:.2f} GB, "
        f"index={info['has_index']}, manifest={info['has_manifest']}"
    )
    if not (info["frames"] and info["has_index"]):
        typer.echo("dataset is incomplete")
        raise typer.Exit(1)


@app.command()
def compact(
    sensor: str,
    prune_missing: bool = typer.Option(
        False, help="Also drop rows whose file is not local; published frames often are not"
    ),
) -> None:
    """Deduplicate the index."""
    from antara.data.ingest import compact_index

    s = get_settings()
    frames = s.data_root / "frames" / sensor
    kept, removed = compact_index(
        frames / "index.csv", frames_dir=frames if prune_missing else None
    )
    typer.echo(f"{kept} rows kept, {removed} removed")


@app.command()
def eda(sensor: str | None = None, out: str | None = None, plot: bool = True) -> None:
    """Analyse the ingest index: coverage, gaps, triplet yield, balance, plots."""
    from antara.config import get_params
    from antara.data.eda import plots, report

    s = get_settings()
    params = get_params()
    cadence = {k: float(v) for k, v in params["data"]["cadence_min"].items()}
    sensors = [sensor] if sensor else list(cadence)
    paths = {x: s.data_root / "frames" / x / "index.csv" for x in sensors}

    text = report(paths, cadence)
    out_dir = Path(out) if out else s.outputs_root / "eda"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "corpus_analysis.txt").write_text(text)
    typer.echo(text)
    typer.echo(f"wrote {out_dir / 'corpus_analysis.txt'}")

    if plot:
        try:
            typer.echo(f"wrote {plots(paths, cadence, out_dir=out_dir)}")
        except ImportError:
            typer.echo("matplotlib not installed; install the explain extra for plots")


def _parse_shape(value: object) -> tuple[int, int] | None:
    try:
        h, w = str(value).lower().split("x")
        return int(h), int(w)
    except ValueError:
        return None


@app.command()
def validate(
    sensor: str,
    frames: int = typer.Option(3, help="Local frames to check pixel by pixel (newest first)"),
    max_nan_scanlines: float = typer.Option(
        0.01, help="Largest share of all-NaN scanlines inside the disk"
    ),
) -> None:
    """Data contracts over one sensor: index statistics, grid, cadence, and a few frames.

    Hard failures (exit 1): BT outside params.calibrate bounds, a changed grid, dropped
    scanlines. Cadence gaps are warnings: archives backfill late, and gaps only cost triplets.
    """
    from collections import Counter

    import numpy as np

    from antara.config import get_params
    from antara.data.eda import read_index
    from antara.data.ingest import load_frame
    from antara.data.validate import (
        check_bt_range,
        check_cadence,
        check_grid_shape,
        check_nan_scanlines,
    )

    s = get_settings()
    params = get_params()
    cal = params.get("calibrate") or {}
    vmin, vmax = float(cal.get("bt_valid_min", 150.0)), float(cal.get("bt_valid_max", 350.0))
    cadence = float(params["data"]["cadence_min"][sensor])
    tolerance = float((params["data"].get("cadence_tolerance_min") or {}).get(sensor, 1.0))
    folder = s.data_root / "frames" / sensor
    rows = read_index(folder / "index.csv")
    if not rows:
        typer.echo(f"{sensor}: no index at {folder / 'index.csv'}; nothing to validate")
        return

    failures: list[str] = []
    warnings: list[str] = []

    bad_range = [
        r
        for r in rows
        if (np.isfinite(r["bt_min"]) and r["bt_min"] < vmin)
        or (np.isfinite(r["bt_max"]) and r["bt_max"] > vmax)
    ]
    if bad_range:
        worst = bad_range[0]
        failures.append(
            f"{len(bad_range)} frames with BT outside {vmin:g}..{vmax:g} K, e.g. "
            f"{worst['path']} {worst['bt_min']:.1f}..{worst['bt_max']:.1f} K"
        )
    no_stats = sum(1 for r in rows if not np.isfinite(r["bt_min"]))
    if no_stats:
        warnings.append(f"{no_stats} rows without BT statistics")

    shapes = Counter(_parse_shape(r.get("shape")) for r in rows)
    # The established grid is the one most frames have; a minority on another grid changed.
    expected = shapes.most_common(1)[0][0]
    if expected is None:
        failures.append("index has no parseable shape column")
    else:
        off = {k: v for k, v in shapes.items() if k != expected}
        if off:
            desc = ", ".join(
                f"{v} x {'unparseable' if k is None else f'{k[0]}x{k[1]}'}" for k, v in off.items()
            )
            failures.append(f"grid changed: expected {expected[0]}x{expected[1]}, found {desc}")

    cad = check_cadence([r["timestamp"] for r in rows], cadence, tolerance)
    if not cad.ok:
        warnings.append(f"cadence: {cad.reason}")

    local = [r for r in reversed(rows) if r.get("path") and (folder / r["path"]).is_file()]
    checked = 0
    for r in local[:frames]:
        # One full disk at a time; nothing is kept between frames.
        bt = load_frame(folder / r["path"])
        for result in (
            check_bt_range(bt, vmin, vmax),
            check_nan_scanlines(bt, max_nan_scanlines),
            check_grid_shape(bt, expected) if expected else None,
        ):
            if result is not None and not result.ok:
                failures.append(f"{r['path']}: {result.reason}")
        del bt
        checked += 1

    typer.echo(
        f"{sensor}: {len(rows)} indexed frames, {len(local)} local, {checked} checked pixel-wise"
    )
    for w in warnings:
        typer.echo(f"WARNING {w}")
    for f in failures:
        typer.echo(f"FAIL {f}")
    if failures:
        typer.echo(f"{sensor}: {len(failures)} contract violations")
        raise typer.Exit(1)
    typer.echo(f"{sensor}: ok")


def _local_frames_root(data_root: Path, sensors: list[str], shim: Path) -> Path:
    """Expose local frames in the Kaggle `antara-<sensor>-frames/` layout via a symlink shim."""
    import csv

    for sensor in sensors:
        src = data_root / "frames" / sensor
        index = src / "index.csv"
        dst = shim / f"antara-{sensor}-frames"
        if not index.is_file():
            continue
        dst.mkdir(parents=True, exist_ok=True)
        link = dst / "frames"
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(src.resolve(), target_is_directory=True)
        with index.open(newline="") as fin, (dst / "index.csv").open("w", newline="") as fout:
            reader = csv.DictReader(fin)
            writer = csv.DictWriter(fout, fieldnames=reader.fieldnames or [])
            writer.writeheader()
            for row in reader:
                if row.get("path") and (src / row["path"]).is_file():
                    writer.writerow(row)
    return shim


@app.command()
def features(
    input_root: str | None = typer.Option(
        None, help="Folder of antara-<sensor>-frames datasets (Kaggle layout); default data_root"
    ),
    cache_dir: str | None = typer.Option(
        None, help="Frame cache folder; default the train config's"
    ),
    workers: int = typer.Option(1, help="Conversion processes; each holds one full disk"),
) -> None:
    """Calibrate every local frame into the training cache and report triplets per split.

    Corpus-wide: a per-sensor normalization scale would make the comparison meaningless.
    Reads `data_root/frames/<sensor>/` directly, or `--input-root` in the Kaggle layout.
    """
    from antara.training.config import load_train_config
    from antara.training.data import FrameCache, TripletIndex, build_frame_cache

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    s = get_settings()
    cfg = load_train_config("features").with_overrides(
        cache_dir=Path(cache_dir) if cache_dir else None
    )
    if input_root:
        root = Path(input_root)
    else:
        root = _local_frames_root(s.data_root, list(cfg.sensors), cfg.cache_dir / ".inputs")
    manifest = build_frame_cache(cfg, root, workers=workers)
    cache = FrameCache(cfg.cache_dir)
    index = TripletIndex(cache, cfg)
    typer.echo(f"manifest {manifest}")
    typer.echo(f"{'sensor':<10} {'frames':>6} {'train':>6} {'val':>6} {'test':>6}")
    for sensor in cfg.sensors:
        counts = {
            split: sum(len(t) for (sn, _g), t in index.splits[split].items() if sn == sensor)
            for split in ("train", "val", "test")
        }
        typer.echo(
            f"{sensor:<10} {len(cache.timestamps(sensor)):>6} {counts['train']:>6} "
            f"{counts['val']:>6} {counts['test']:>6}"
        )
    for key, n in sorted(index.counts().items()):
        typer.echo(f"  {key} {n}")


def _last_json(obj: dict) -> None:
    """One JSON object on the final stdout line, which the DAGs parse."""
    import json

    typer.echo(json.dumps(obj, default=str, separators=(",", ":")))


@app.command()
def compare(
    challenger: str = typer.Option(..., help="Challenger alias"),
    champion: str = typer.Option(..., help="Champion alias"),
    split: str = "test",
    gate: bool = typer.Option(False, help="Exit 2 unless the challenger passes (CI model gate)"),
) -> None:
    """Report challenger against champion per sensor and gap. Reports only, never promotes.

    Uses each version's newest `eval-*` run on the split, else its training run's test
    metrics. Exits 0 unless `--gate`: moving `champion` is a human decision.
    """
    from antara.config import get_params
    from antara.evaluation.scoring import compare_sides, comparison_table, side_for_alias
    from antara.models import registry as reg

    cfg = get_params().get("promote") or {}
    metric = str(cfg.get("metric", "ssim"))
    try:
        c = reg.client()
        exp = reg.experiment_id(c)
        a = side_for_alias(c, exp, challenger, metric, split)
        b = side_for_alias(c, exp, champion, metric, split)
    except reg.RegistryError as exc:
        typer.echo(f"cannot compare: {exc}")
        raise typer.Exit(1) from exc
    result = compare_sides(
        a,
        b,
        metric,
        require_no_sensor_regression=bool(cfg.get("require_no_sensor_regression", True)),
        min_value=cfg.get("min_value"),
    )
    typer.echo(comparison_table(result))
    _last_json(
        {
            "challenger_better": result["challenger_better"],
            "regressions": result["regressions"],
            "no_sensor_regression": result["no_sensor_regression"],
            "metric": metric,
            "mean": result["mean"],
            "challenger_version": a.version,
            "champion_version": b.version,
        }
    )
    if gate and not result["challenger_better"]:
        raise typer.Exit(2)


def _get_mlflow_uri() -> str:
    return get_settings().mlflow_tracking_uri


@app.command("build-cache")
def build_cache(
    input_root: str = typer.Option(..., help="Folder holding antara-<sensor>-frames datasets"),
    cache_dir: str | None = None,
    workers: int = 4,
    sensors: str | None = typer.Option(None, help="Comma-separated; default params.data.sensors"),
) -> None:
    """Calibrate every frame once into the float16 training cache."""
    from antara.training.config import load_train_config
    from antara.training.data import build_frame_cache

    cfg = load_train_config("cache").with_overrides(
        cache_dir=Path(cache_dir) if cache_dir else None,
        sensors=tuple(sensors.split(",")) if sensors else None,
    )
    typer.echo(build_frame_cache(cfg, Path(input_root), workers=workers))


@app.command()
def train(
    run_name: str | None = typer.Option(
        None,
        help="MLflow run name and checkpoint folder; pass one to resume it. "
        "Default: a fresh <arch>-<UTC yyyymmdd-HHMM>",
    ),
    smoke: bool = typer.Option(False, help="Write a tiny synthetic checkpoint and exit"),
    trigger_reason: str | None = None,
    group: str | None = typer.Option(None, help="Experiment group tag"),
    note: str | None = typer.Option(None, help="Run description shown in MLflow"),
    sensors: str | None = typer.Option(None, help="Comma-separated; default params.data.sensors"),
    train_sensors: str | None = typer.Option(None, help="Train on a subset, evaluate on all"),
    gaps: str | None = typer.Option(None, help="Comma-separated gap minutes"),
    epochs: int | None = None,
    steps: int | None = typer.Option(None, help="Steps per epoch"),
    batch: int | None = None,
    crop: int | None = None,
    lr: float | None = None,
    width: int | None = None,
    arch: str | None = typer.Option(
        None, help="gap_unet, a1_pyramid or rife; default params.train.arch"
    ),
    pretrained: str | None = typer.Option(
        None, "--weights", help="Pretrained weights to start from (rife)"
    ),
    loss: str | None = typer.Option(None, help="Enabled loss terms, e.g. l1,ssim"),
    split: str | None = typer.Option(None, help="Train,val,test ratios, e.g. 0.7,0.1,0.2"),
    cache_dir: str | None = None,
    baseline: bool = typer.Option(False, help="Also log the linear-blend baseline run"),
    resume: bool = typer.Option(True, help="Continue from the run folder's last.pt if present"),
) -> None:
    """Train the interpolator per params.yaml, tracked in MLflow; flags override params for experiments."""
    if smoke:
        from antara.models.interpolator import train_smoke_checkpoint

        checkpoint = Path("checkpoints/champion.pt")
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        final = train_smoke_checkpoint(str(checkpoint))
        typer.echo(f"wrote smoke checkpoint: {checkpoint} (final_loss={final:.6f})")
        return

    from datetime import UTC, datetime

    import mlflow

    from antara.config import get_params
    from antara.training.config import load_train_config
    from antara.training.loop import fit

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    params = get_params()
    if run_name is None:
        # Unique by default, else an automated retrain resumes the previous run's last.pt.
        prefix = (arch or params["train"]["arch"]).replace("_", "-")
        run_name = f"{prefix}-{datetime.now(UTC):%Y%m%d-%H%M}"
    if arch:
        params = {**params, "train": {**params["train"], "arch": arch}}
    cfg = load_train_config(run_name, params)
    if pretrained:
        cfg = cfg.with_overrides(arch_opts={**cfg.arch_opts, "weights": pretrained})

    def csv_of(value: str | None, cast: type = str) -> tuple | None:
        return tuple(cast(v) for v in value.split(",")) if value else None

    weights = None
    if loss:
        enabled = set(loss.split(","))
        weights = {k: (v if k in enabled else 0.0) for k, v in cfg.loss_weights.items()}
    cfg = cfg.with_overrides(
        sensors=csv_of(sensors),
        train_sensors=csv_of(train_sensors),
        gaps=csv_of(gaps, int),
        epochs=epochs,
        steps_per_epoch=steps,
        batch_size=batch,
        crop_size=crop,
        lr=lr,
        width=width,
        loss_weights=weights,
        split_ratios=csv_of(split, float),
        cache_dir=Path(cache_dir) if cache_dir else None,
        group=group,
        note=note,
        git_sha=_git_sha(get_settings().params_path.parent),
        log_baseline_run=baseline,
        trigger_reason=trigger_reason,
    )
    mlflow.set_tracking_uri(_get_mlflow_uri())
    test = fit(cfg, resume=resume)
    typer.echo({k: round(v, 4) for k, v in test.items() if k.endswith("_mean")})


@app.command()
def evaluate(
    alias: str | None = typer.Option(None, help="Registry alias to score, e.g. champion"),
    checkpoint: str | None = typer.Option(None, help="Local TorchScript checkpoint instead"),
    split: str = typer.Option("test", help="test or val"),
    cache_dir: str | None = typer.Option(None, help="Frame cache; default params/config"),
    metrics_out: str | None = typer.Option(
        None, help="Also write the scores as JSON (DVC metrics)"
    ),
    model_version: str | None = typer.Option(
        None, help="Registry version a --checkpoint is, so compare can match it"
    ),
) -> None:
    """Score a model per sensor and gap next to the linear blend, and log an `eval-*` run.

    Scores the same fixed crops training evaluated, so an eval run is comparable with the
    training run's test metrics. The JSON summary on the last line is what a DAG reads.
    """
    import mlflow
    import torch

    from antara.evaluation.scoring import score_split
    from antara.models import registry as reg
    from antara.training.config import load_train_config
    from antara.training.model import ARCHITECTURES

    if bool(alias) == bool(checkpoint):
        raise typer.BadParameter("pass exactly one of --alias or --checkpoint")
    mlflow.set_tracking_uri(_get_mlflow_uri())
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    version = None
    trained: dict[str, str] = {}
    if alias:
        c = reg.client()
        mv = reg.version_for_alias(c, alias)
        version = f"{get_settings().model_name}:v{mv.version}"
        path = reg.download_checkpoint(mv)
        trained = c.get_run(reg.source_run_id(mv)).data.params
    else:
        path = Path(str(checkpoint))
    model = reg.load_scripted(path, device)

    # Use the version's tested crop size and sensors so this run matches its training metrics.
    cfg = load_train_config(f"eval-{alias or path.stem}-{split}")
    cfg = cfg.with_overrides(
        cache_dir=Path(cache_dir) if cache_dir else None,
        crop_size=int(trained["crop_size"]) if "crop_size" in trained else None,
        sensors=tuple(trained["sensors"].split(",")) if trained.get("sensors") else None,
        gaps=tuple(int(g) for g in trained["gaps"].split(",")) if trained.get("gaps") else None,
        split_ratios=tuple(float(r) for r in trained["split_ratios"].split(","))
        if trained.get("split_ratios")
        else None,
    )
    scored = score_split(model, cfg, split, device)

    mlflow.set_experiment(cfg.experiment)
    with mlflow.start_run(run_name=f"eval-{alias or path.stem}-{split}"):
        mlflow.set_tags(
            {
                "group": reg.EVALUATION_GROUP,
                "model": ARCHITECTURES.get(trained.get("arch", "gap_unet"), "unknown"),
                "alias": alias or "",
                "model_name": get_settings().model_name,
                # A bare version number is what `compare` matches eval runs on.
                "model_version": version.rsplit("v", 1)[-1]
                if version
                else (model_version or str(path)),
                "split": split,
                "git_sha": _git_sha(get_settings().params_path.parent),
                "mlflow.note.content": f"Scores {version or path} on the {split} split "
                "against the linear blend on identical crops.",
            }
        )
        mlflow.log_params({f"crops_{k}": v for k, v in scored["crops"].items()})
        mlflow.log_metrics({f"{split}/{k}": v for k, v in scored["model"].items()})
        mlflow.log_metrics({f"{split}_baseline/{k}": v for k, v in scored["baseline"].items()})
    m, b = scored["model"], scored["baseline"]
    typer.echo(
        f"{version or path} on {split}: SSIM {m['ssim_mean']:.4f} (blend {b['ssim_mean']:.4f}), "
        f"L1 {m['l1_k_mean']:.3f} K (blend {b['l1_k_mean']:.3f} K)"
    )
    result = {"model_version": version, "split": split, "model": m, "baseline": b}
    if metrics_out:
        import json

        Path(metrics_out).parent.mkdir(parents=True, exist_ok=True)
        Path(metrics_out).write_text(json.dumps(result, indent=2))
    _last_json(result)


@app.command()
def register(
    alias: str = typer.Option(..., help="Alias to point at the new version, e.g. challenger"),
    run_id: str | None = typer.Option(None, help="Training run; default the latest finished one"),
    allow_champion: bool = typer.Option(
        False, help="Allow setting the champion alias by hand (promotion needs a human)"
    ),
) -> None:
    """Register a training run's logged model and point an alias at it."""
    from antara.models import registry as reg

    try:
        result = reg.register(alias, run_id=run_id, allow_champion=allow_champion)
    except reg.RegistryError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from err
    typer.echo(
        f"{result['model']} v{result['version']} <- {result['alias']} "
        f"(run {result['run_name']}{', existing version' if result['reused_version'] else ''})"
    )
    _last_json(result)


@app.command("drift-report")
def drift_report(json_out: bool = typer.Option(False, "--json")) -> None:
    """Drift state and retrain gate inputs: triggers, new frames, days since last run.

    `--json` emits one object on the last line, which the `retrain` DAG parses.
    """
    import mlflow

    from antara.evaluation.drift import drift_report as build_report
    from antara.evaluation.drift import report_text

    mlflow.set_tracking_uri(_get_mlflow_uri())
    report = build_report()
    if json_out:
        _last_json(report)
    else:
        typer.echo(report_text(report))


@app.command("interpolate-batch")
def interpolate_batch(
    date: str = typer.Option(..., help="UTC day, YYYY-MM-DD, or 'latest' for the newest local day"),
    alias: str = typer.Option("champion", help="Registry alias of the model"),
    format: str = typer.Option("nc", help="Output format; only nc"),
    sensor: str = typer.Option("insat3ds", help="Sensor to densify"),
) -> None:
    """Densify one day of local frames with the aliased model and write CF NetCDF."""
    from datetime import date as date_type

    import mlflow
    import torch

    from antara.config import get_params
    from antara.models import registry as reg
    from antara.models.densify import day_frames, densify_day

    if format != "nc":
        raise typer.BadParameter("only --format nc is supported")
    params = get_params()
    settings = get_settings()
    index = settings.data_root / "frames" / sensor / "index.csv"
    if date == "latest":
        from antara.data.eda import read_index

        rows = read_index(index) if index.is_file() else []
        if not rows:
            typer.echo(f"no {sensor} index under {index.parent}", err=True)
            raise typer.Exit(1)
        date = max(r["timestamp"] for r in rows).date().isoformat()
    day = date_type.fromisoformat(date)
    frames = day_frames(
        index,
        day,
        float(params["data"]["cadence_min"][sensor]),
        float(params["data"]["cadence_tolerance_min"][sensor]),
    )
    if not frames.frames:
        typer.echo(f"no local {sensor} frames on {date} under {index.parent}", err=True)
        raise typer.Exit(1)

    mlflow.set_tracking_uri(_get_mlflow_uri())
    c = reg.client()
    mv = reg.version_for_alias(c, alias)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = reg.load_scripted(reg.download_checkpoint(mv), device)
    out = settings.outputs_root / "batch" / f"{sensor}_{date}_densified.nc"
    out.parent.mkdir(parents=True, exist_ok=True)
    result = densify_day(
        model,
        frames,
        out,
        sensor,
        device,
        attrs={"model_version": f"{settings.model_name}:v{mv.version}", "alias": alias},
    )
    typer.echo(
        f"{out}: {result['observed']} observed + {result['synthesized']} synthesized frames, "
        f"{result['skipped_pairs']} pairs skipped for missing granules"
    )
    _last_json(result)


def _card_markdown(name: str, alias: str, version: str | None, card: dict) -> str:
    def cell(x: object) -> str:
        return "n/a" if x is None else f"{x:.4f}" if isinstance(x, float) else str(x)

    lines = [f"# {name}@{alias} (v{version or '?'})", "", "## Intended use", card["intended_use"]]
    lines += ["", "## Out of scope", *(f"- {x}" for x in card["out_of_scope"])]
    lines += [
        "",
        "## Data",
        "| sensor | frames | train window | test window |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {d['sensor']} | {cell(d['frames'])} | {cell(d['train_window'])} "
        f"| {cell(d['test_window'])} |"
        for d in card["data_composition"]
    ]
    lines += [
        "",
        "## Test metrics (model vs linear blend)",
        "| sensor | gap (min) | SSIM | blend SSIM | L1 (K) | blend L1 (K) |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r['sensor']} | {r['gap_min']} | {cell(r['ssim'])} | {cell(r['blend_ssim'])} "
        f"| {cell(r['l1_k'])} | {cell(r['blend_l1_k'])} |"
        for r in card["per_sensor"]
    ]
    lines += ["", "## Known failure modes", *(f"- {x}" for x in card["known_failure_modes"])]
    return "\n".join(lines) + "\n"


@app.command("nowcast")
def nowcast_cmd(
    sensor: str = typer.Option("insat3ds", help="Sensor to watch"),
    region: str | None = typer.Option(
        None, help="Region id from display.regions; default region if omitted"
    ),
    out_dir: str | None = typer.Option(None, help="Default: <outputs>/alerts/<sensor>"),
) -> None:
    """Rapid cloud-top cooling alerts on the latest densified sequence; writes GeoJSON."""
    import json
    import os

    from antara.config import get_params

    os.environ.setdefault("ANTARA_MODEL_SOURCE", "registry")
    from antara.serving.routes_corpus import _nowcast, latlon_center

    params = get_params()
    cfg = params.get("nowcast") or {}
    center = None
    if region:
        pick = next((r for r in params["display"].get("regions", []) if r["id"] == region), None)
        if pick is None:
            raise typer.BadParameter(f"no region {region!r} in display.regions")
        r, c = latlon_center(sensor, [pick["lat"], pick["lon"]])
        center = f"{r},{c}"
    result = _nowcast(sensor, int(cfg.get("frames", 6)), int(cfg.get("size", 512)), center)
    out = Path(out_dir) if out_dir else get_settings().outputs_root / "alerts" / sensor
    out.mkdir(parents=True, exist_ok=True)
    stamp = result["window"]["last"].replace(":", "").replace("-", "")
    path = out / f"{sensor}_{region or 'default'}_{stamp}.geojson"
    path.write_text(json.dumps(result["geojson"]))
    counts = result["counts"]
    typer.echo(
        f"{sensor} {result['window']['first']} to {result['window']['last']}: "
        f"{counts['warning']} warnings, {counts['watch']} watches -> {path}"
    )
    _last_json({"path": str(path), **counts, "window": result["window"]})


@app.command("cross-validate")
def cross_validate(
    alias: str | None = typer.Option(None, help="Registry alias to score, e.g. champion"),
    checkpoint: str | None = typer.Option(None, help="Local TorchScript checkpoint instead"),
    cache_dir: str | None = typer.Option(None, help="Frame cache holding both sensors"),
    size: int = typer.Option(768, help="Square region in pixels, centred on the default region"),
    split: str = typer.Option("test", help="Window of the scored pairs: test, val or train"),
    label: str | None = typer.Option(None, help="Run label; default the alias or file name"),
) -> None:
    """15-minute INSAT-3DS frames scored against INSAT-3DR, which scans at the 3DS midpoints."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import mlflow
    import numpy as np
    import torch

    from antara.config import get_params
    from antara.evaluation import cross_sensor as xs
    from antara.models import registry as reg
    from antara.serving import corpus, geo
    from antara.training.config import load_train_config
    from antara.training.data import FrameCache

    if bool(alias) == bool(checkpoint):
        raise typer.BadParameter("pass exactly one of --alias or --checkpoint")
    params = get_params()
    xcfg = params["data"].get("cross_validation") or {}
    sensor, truth = str(xcfg.get("sensor", "insat3ds")), str(xcfg.get("truth", "insat3dr"))
    geos = params["data"]["geos"]
    mlflow.set_tracking_uri(_get_mlflow_uri())
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    version = None
    if alias:
        c = reg.client()
        mv = reg.version_for_alias(c, alias)
        version = f"{get_settings().model_name}:v{mv.version}"
        path = reg.download_checkpoint(mv)
    else:
        path = Path(str(checkpoint))
    model = reg.load_scripted(path, device)
    name = label or alias or path.stem
    cfg = load_train_config(f"xval-{name}").with_overrides(
        cache_dir=Path(cache_dir) if cache_dir else None, sensors=(sensor, truth)
    )
    cache = FrameCache(cfg.cache_dir)
    cadence = float(cfg.cadence_min[sensor])
    found = xs.triples(cache.timestamps(sensor), cache.timestamps(truth), cadence, cfg.split_ratios)
    if not any(t.split == split for t in found):
        typer.echo(f"no {sensor} pairs with a {truth} midpoint in the {split} window", err=True)
        raise typer.Exit(1)
    shape = tuple(cache.frame(sensor, found[0].t0).shape)
    p_s = geo.projection(geos[sensor], shape)
    p_t = geo.projection(geos[truth], tuple(cache.frame(truth, found[0].t1).shape))
    r0, c0, s = corpus.crop_window(shape, size, geo.default_center(sensor, shape))
    lo, rng = cfg.norm_min_k, cfg.norm_range_k

    def crop(sensor_id: str, t: Any) -> np.ndarray:
        return np.asarray(cache.frame(sensor_id, t)[r0 : r0 + s, c0 : c0 + s], dtype=np.float32)

    def truth_at(t: Any) -> np.ndarray:
        return xs.reproject(cache.frame(truth, t), p_t, p_s, r0, c0, s)

    # The two radiometers differ by a near-constant offset; measure it where no test pair is.
    offsets = []
    for t in [x for x in found if x.split == "train"][:60]:
        d = truth_at(t.t1) - 0.5 * (crop(sensor, t.t0) + crop(sensor, t.t2))
        if np.isfinite(d).mean() > 0.9:
            offsets.append(float(np.nanmean(d)))
    offset = float(np.median(offsets)) if offsets else 0.0

    @torch.no_grad()
    def predict(a0: np.ndarray, a2: np.ndarray) -> np.ndarray:
        def norm(a: np.ndarray) -> torch.Tensor:
            a = np.where(np.isfinite(a), a, np.nanmean(a))
            return torch.from_numpy(np.clip((a - lo) / rng, 0, 1)).float()[None, None].to(device)

        out = model(norm(a0), norm(a2), 0.5, float(cadence))
        return out[0, 0].float().cpu().numpy() * rng + lo

    rows: list[dict[str, Any]] = []
    example: tuple[str, np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None = None
    worst = -1.0
    for t in [x for x in found if x.split == split]:
        a0, a2 = crop(sensor, t.t0), crop(sensor, t.t2)
        gt = truth_at(t.t1) - offset
        pred = predict(a0, a2)
        row = {
            "t1": t.t1.isoformat(),
            "model": xs.scores(pred, gt, rng),
            "blend": xs.scores(0.5 * (a0 + a2), gt, rng),
            "persistence": xs.scores(a0, gt, rng),
        }
        model_scores = xs.scores(pred, gt, rng)
        if model_scores:
            rows.append(row)
            if model_scores["mae_k"] > worst:
                worst = model_scores["mae_k"]
                example = (t.t1.isoformat(), a0, pred, gt, a2)
    summary = xs.summarize(rows)

    mlflow.set_experiment(cfg.experiment)
    with mlflow.start_run(run_name=f"eval-{name}-insat15-vs-{truth}"):
        mlflow.set_tags(
            {
                "group": reg.EVALUATION_GROUP,
                "kind": "cross-sensor",
                "alias": alias or "",
                "model_version": version or str(path),
                "split": split,
                "git_sha": _git_sha(get_settings().params_path.parent),
                "mlflow.note.content": f"{cadence:g}-min {sensor} pairs; the midpoint is scored against "
                f"the real {truth} scan reprojected to the {sensor} grid, offset removed.",
            }
        )
        mlflow.log_params(
            {
                "sensor": sensor,
                "truth": truth,
                "region_px": s,
                "region_origin": f"{r0},{c0}",
                "gap_min": cadence,
                "offset_pairs": len(offsets),
            }
        )
        mlflow.log_metric("inter_sensor_offset_k", offset)
        mlflow.log_metrics({f"{split}15/{k}": v for k, v in summary.items()})
        mlflow.log_dict({"offset_k": offset, "rows": rows}, "cross_sensor/pairs.json")
        if example is not None:
            when, a0, pred, gt, a2 = example
            fig, axes = plt.subplots(1, 5, figsize=(20, 4.4))
            panels = [
                (a0, "T0 (3DS)"),
                (pred, "model"),
                (gt, f"truth ({truth})"),
                (a2, "T2 (3DS)"),
                (np.abs(pred - gt), "|model - truth| K"),
            ]
            for ax, (img, title) in zip(axes, panels, strict=True):
                ax.imshow(
                    img,
                    cmap="magma" if "|" in title else "inferno_r",
                    vmin=0 if "|" in title else lo,
                    vmax=15 if "|" in title else lo + rng,
                )
                ax.set_title(title)
                ax.axis("off")
            fig.suptitle(f"Hardest {split} pair, midpoint {when}")
            fig.tight_layout()
            mlflow.log_figure(fig, "cross_sensor/hardest_pair.png")
            plt.close(fig)
    typer.echo(
        f"{int(summary['pairs'])} pairs, offset {offset:+.2f} K: MAE model "
        f"{summary.get('model_mae_k', float('nan')):.2f} K, blend {summary.get('blend_mae_k', float('nan')):.2f} K, "
        f"persistence {summary.get('persistence_mae_k', float('nan')):.2f} K"
    )
    _last_json({"offset_k": offset, **summary})


@app.command("explain")
def explain_cmd(
    alias: str | None = typer.Option(None, help="Registry alias to explain, e.g. champion"),
    checkpoint: str | None = typer.Option(None, help="Local TorchScript checkpoint instead"),
    split: str = typer.Option("test", help="test or val"),
    cache_dir: str | None = typer.Option(None, help="Frame cache; default params/config"),
    crops_per_key: int = typer.Option(96, help="Evaluation crops per sensor x gap"),
    crop: int | None = typer.Option(None, help="Crop size; default the run's, else params"),
) -> None:
    """SHAP and LIME on a surrogate of per-crop SSIM; logs an `xai-*` run to MLflow."""
    import tempfile

    import mlflow
    import torch

    from antara import explain
    from antara.evaluation.scoring import SPLIT_SEEDS
    from antara.models import registry as reg
    from antara.training.config import load_train_config
    from antara.training.data import FrameCache, TripletIndex, fixed_eval_set

    if bool(alias) == bool(checkpoint):
        raise typer.BadParameter("pass exactly one of --alias or --checkpoint")
    mlflow.set_tracking_uri(_get_mlflow_uri())
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    version, trained = None, {}
    if alias:
        c = reg.client()
        mv = reg.version_for_alias(c, alias)
        version = f"{get_settings().model_name}:v{mv.version}"
        path = reg.download_checkpoint(mv)
        trained = c.get_run(reg.source_run_id(mv)).data.params
    else:
        path = Path(str(checkpoint))
    model = reg.load_scripted(path, device)
    cfg = load_train_config(f"xai-{alias or path.stem}").with_overrides(
        cache_dir=Path(cache_dir) if cache_dir else None,
        crop_size=crop or (int(trained["crop_size"]) if "crop_size" in trained else None),
        split_ratios=tuple(float(r) for r in trained["split_ratios"].split(","))
        if trained.get("split_ratios")
        else None,
    )
    cache = FrameCache(cfg.cache_dir)
    sets = fixed_eval_set(
        cache, TripletIndex(cache, cfg), cfg, split, crops_per_key, seed=SPLIT_SEEDS[split]
    )
    df = explain.crop_records(model, sets, device, cfg)
    if len(df) < 5:
        typer.echo(
            f"only {len(df)} {split} crops of {cfg.crop_size} px: too few to explain", err=True
        )
        raise typer.Exit(1)
    result = explain.explain(df)
    shap_values = result.pop("_shap_values")

    mlflow.set_experiment(cfg.experiment)
    with mlflow.start_run(run_name=f"xai-{alias or path.stem}-{split}"):
        mlflow.set_tags(
            {
                "group": "explainability",
                "alias": alias or "",
                "model_version": version or str(path),
                "split": split,
                "git_sha": _git_sha(get_settings().params_path.parent),
                "mlflow.note.content": "Which scene conditions lower SSIM: a gradient-boosted "
                "surrogate of per-crop SSIM, explained by SHAP (global) and LIME (worst crops).",
            }
        )
        mlflow.log_params({"crops": len(df), "surrogate": result["surrogate"], "split": split})
        mlflow.log_metric("surrogate_r2_cv", result["surrogate_r2_cv"])
        for r in result["importance"]:
            mlflow.log_metric(f"shap/{r['feature']}", r["mean_abs_shap"])
        mlflow.log_dict(result, "explain/attribution.json")
        mlflow.log_figure(
            explain.summary_figure(df, {**result, "_shap_values": shap_values}),
            "explain/shap_summary.png",
        )
        with tempfile.TemporaryDirectory() as tmp:
            df.to_csv(Path(tmp) / "crops.csv", index=False)
            mlflow.log_artifact(str(Path(tmp) / "crops.csv"), "explain")
    top = ", ".join(r["label"] for r in result["importance"][:3])
    typer.echo(f"surrogate R2 {result['surrogate_r2_cv']:.3f} on {len(df)} crops; top: {top}")
    _last_json(
        {k: v for k, v in result.items() if k != "worst_cases"}
        | {"cases": len(result["worst_cases"])}
    )


@app.command("model-card")
def model_card(
    alias: str = "champion",
    out_dir: str | None = typer.Option(None, help="Default: <outputs>/reports"),
) -> None:
    """Write the model card for a registry alias as JSON and Markdown."""
    import json
    import os

    from antara.serving import registry
    from antara.serving.model_card import build_card

    previous = os.environ.get("ANTARA_MODEL_ALIAS")
    os.environ["ANTARA_MODEL_ALIAS"] = alias
    get_settings.cache_clear()
    try:
        settings = get_settings()
        registry.clear_cache()
        reg = registry.model_registry()
    finally:
        if previous is None:
            os.environ.pop("ANTARA_MODEL_ALIAS", None)
        else:
            os.environ["ANTARA_MODEL_ALIAS"] = previous
        get_settings.cache_clear()
    if reg.get("registry") is None:
        typer.echo(f"no model card: {reg.get('registry_reason')}", err=True)
        raise typer.Exit(1)
    card = build_card(reg)
    version = reg["registry"].get("version")
    out = Path(out_dir) if out_dir else settings.outputs_root / "reports"
    out.mkdir(parents=True, exist_ok=True)
    stem = f"model_card_{alias}"
    (out / f"{stem}.json").write_text(json.dumps({"version": version, **card}, indent=2))
    (out / f"{stem}.md").write_text(_card_markdown(settings.model_name, alias, version, card))
    typer.echo(f"wrote {out / stem}.md and .json for {settings.model_name} v{version}")
    _last_json({"alias": alias, "version": version, "path": str(out / f"{stem}.md")})


user_app = typer.Typer(help="API sign-in accounts. There is no self sign-up.")
app.add_typer(user_app, name="user")


def _user_call(fn: Any, *args: object) -> None:
    try:
        fn(*args)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@user_app.command("add")
def user_add(email: str) -> None:
    """Create an account; prompts for the password."""
    from antara.serving import auth

    password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
    _user_call(auth.add_user, email, password)
    typer.echo(f"added {auth.normalize_email(email)}")


@user_app.command("passwd")
def user_passwd(email: str) -> None:
    """Set a new password and sign the user out everywhere."""
    from antara.serving import auth

    password = typer.prompt("New password", hide_input=True, confirmation_prompt=True)
    _user_call(auth.set_password, email, password)
    typer.echo(f"password changed for {email}")


@user_app.command("disable")
def user_disable(email: str) -> None:
    """Block sign-in and end every session."""
    from antara.serving import auth

    _user_call(auth.set_active, email, False)
    typer.echo(f"disabled {email}")


@user_app.command("enable")
def user_enable(email: str) -> None:
    from antara.serving import auth

    _user_call(auth.set_active, email, True)
    typer.echo(f"enabled {email}")


@user_app.command("revoke")
def user_revoke(email: str) -> None:
    """End every session of the user; the password stays."""
    from antara.serving import auth

    _user_call(auth.revoke, email)
    typer.echo(f"revoked sessions of {email}")


@user_app.command("list")
def user_list() -> None:
    from antara.serving import auth

    for u in auth.list_users():
        typer.echo(f"{u['email']}  {'active' if u['active'] else 'disabled'}")


@app.command()
def serve(reload: bool = False) -> None:
    """Run the API on the configured host and port."""
    import uvicorn

    s = get_settings()
    uvicorn.run("antara.serving.app:app", host=s.host, port=s.port, reload=reload)


if __name__ == "__main__":
    app()
