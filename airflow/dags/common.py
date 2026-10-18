"""Shared DAG scaffolding: defaults, assets, and the CLI shim.

Pipeline logic lives in `antara.cli`, never here. A DAG decides when and in what order; the
CLI decides what.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

import yaml
from airflow.sdk import Asset

REPO_ROOT = Path(__file__).resolve().parents[2]

FRAMES = Asset("antara://frames")
TRIPLETS = Asset("antara://triplets")
CHALLENGER = Asset("antara://model/challenger")

DEFAULT_ARGS: dict[str, Any] = {
    "owner": "antara",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=30),
    "execution_timeout": timedelta(hours=6),
}


def params() -> dict[str, Any]:
    """`params.yaml`. Call it inside a task: the scheduler re-imports DAG files constantly."""
    path = os.environ.get("ANTARA_PARAMS_PATH") or REPO_ROOT / "params.yaml"
    return yaml.safe_load(Path(path).read_text())


def sensors() -> list[str]:
    """Configured sensors in ingest order, so GOES leads and MOSDAC cannot block it."""
    p = params()["data"]
    cadence = p["cadence_min"]
    return [s for s in (p.get("ingest_order") or list(cadence)) if s in cadence]


def antara(*args: str, env: dict[str, str] | None = None) -> str:
    """Run one `antara` subcommand, streaming output into the task log.

    A subprocess, not an import, so the logged command is what a human would type to reproduce
    the task.
    """
    cmd = [sys.executable, "-m", "antara.cli", *args]
    print("$", shlex.join(cmd), flush=True)

    # ANTARA_ENVIRONMENT is deliberately not set: config auto-detects, and pinning it here
    # sent tasks to the wrong data root.
    merged = {**os.environ, **(env or {})}
    merged.setdefault("PYTHONUNBUFFERED", "1")

    proc = subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        env=merged,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    print(proc.stdout, flush=True)
    if proc.returncode != 0:
        raise RuntimeError(f"antara {' '.join(args)} exited {proc.returncode}")
    return proc.stdout
