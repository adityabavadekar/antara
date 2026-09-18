"""Drive a Kaggle kernel from outside: push, wait, report.

The GPU and the 20 GB working disk are there, so Airflow keeps the schedule and Kaggle
does the work.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from antara.data.types import STORE_SUFFIX

log = logging.getLogger(__name__)

TERMINAL = {"complete", "error", "cancelacknowledged", "cancelrequested"}


@dataclass(frozen=True)
class KernelRun:
    slug: str
    status: str
    seconds: float
    log_tail: str

    @property
    def ok(self) -> bool:
        return self.status == "complete"

    def line(self) -> str:
        return f"{self.slug}: {self.status} after {self.seconds / 60:.1f} min"


def _kaggle_cmd() -> list[str]:
    """The Kaggle CLI: the venv's own first, then PATH, then uv's tool cache.

    `sys.executable`'s directory is checked first so a subprocess finds the pinned version even
    when the venv is not activated.
    """
    for candidate in (Path(sys.executable).parent / "kaggle", shutil.which("kaggle")):
        if candidate and Path(candidate).exists():
            return [str(candidate)]
    if shutil.which("uv"):
        return ["uv", "tool", "run", "kaggle"]
    raise RuntimeError("no kaggle CLI: install it with `uv sync --extra orchestrate`")


def kaggle(*args: str, timeout: int = 900) -> tuple[int, str]:
    cmd = [*_kaggle_cmd(), *args]
    p = subprocess.run(
        cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout
    )
    return p.returncode, p.stdout.strip()


def push(kernel_dir: Path) -> str:
    code, out = kaggle("kernels", "push", "-p", str(kernel_dir))
    if code != 0:
        raise RuntimeError(f"kernel push failed: {out}")
    log.info("%s", out)
    return out


def status(slug: str) -> str:
    """Lower-cased worker status, or `unknown` when the CLI cannot say."""
    code, out = kaggle("kernels", "status", slug, timeout=300)
    if code != 0:
        return "unknown"
    for token in out.replace('"', " ").split():
        if "KernelWorkerStatus." in token:
            return token.split(".")[-1].strip().lower()
    return "unknown"


def wait(slug: str, timeout_s: int = 7200, poll_s: int = 30) -> tuple[str, float]:
    """Block until the kernel reaches a terminal state.

    A timeout raises: a run still going has not produced a dataset.
    """
    start = time.monotonic()
    seen = ""
    while (elapsed := time.monotonic() - start) < timeout_s:
        st = status(slug)
        if st != seen:
            log.info("%s: %s", slug, st)
            seen = st
        if st in TERMINAL:
            return st, elapsed
        time.sleep(poll_s)
    raise TimeoutError(f"{slug} still running after {timeout_s}s")


def fetch_log(slug: str, dst: Path, lines: int = 40) -> str:
    """Pull the run log and return its tail, so a failure is visible in the task log.

    `kernels output` downloads everything the kernel wrote, 1.7 GB of frames to read a 60 KB log,
    so it lands in a temp directory and only the log is kept.
    """
    import tempfile

    dst.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="antara-kernel-") as tmp:
        code, out = kaggle("kernels", "output", slug, "-p", tmp)
        if code != 0:
            return f"could not fetch log: {out}"
        for f in Path(tmp).glob("*.log"):
            shutil.copy2(f, dst / f.name)
    entries: list[str] = []
    for f in dst.glob("*.log"):
        try:
            for e in json.loads(f.read_text()):
                text = (e.get("data") or "").rstrip()
                if text and "━" not in text:
                    entries.append(f"[{e.get('stream_name', '')}] {text}")
        except (json.JSONDecodeError, TypeError):
            entries.append(f.read_text()[-4000:])
    return "\n".join(entries[-lines:])


def run_kernel(
    kernel_dir: Path, slug: str, log_dir: Path, timeout_s: int = 7200, poll_s: int = 30
) -> KernelRun:
    """Push, wait, and return the outcome with a log tail."""
    push(kernel_dir)
    st, secs = wait(slug, timeout_s=timeout_s, poll_s=poll_s)
    return KernelRun(slug, st, secs, fetch_log(slug, log_dir))


def list_files(slug: str, max_pages: int = 50) -> list[dict[str, str]]:
    """Every file in a dataset, following pagination.

    The listing pages at 20 and prints `Next Page Token = ...` above the CSV header, so one
    unpaged read both truncates the result and mis-parses the header.
    """
    import csv
    import io

    rows: list[dict[str, str]] = []
    token = ""
    for _ in range(max_pages):
        args = ["datasets", "files", slug, "-v"]
        if token:
            args += ["--page-token", token]
        code, out = kaggle(*args, timeout=300)
        if code != 0:
            raise RuntimeError(f"cannot list {slug}: {out}")

        token = ""
        body: list[str] = []
        for line in out.splitlines():
            if line.startswith("Next Page Token"):
                token = line.split("=", 1)[1].strip()
            elif line.strip() and not line.startswith("Warning:"):
                body.append(line)
        rows += list(csv.DictReader(io.StringIO("\n".join(body))))
        if not token:
            break
    return rows


def dataset_ready(slug: str, settle_s: int = 180, poll_s: int = 15) -> dict:
    """Wait for a published version to finish processing, then describe it.

    Kaggle processes an accepted upload asynchronously, so checking immediately reports an
    empty dataset for a push that succeeded.
    """
    deadline = time.monotonic() + settle_s
    rows: list[dict[str, str]] = []
    while True:
        rows = list_files(slug)
        frames = [r for r in rows if (r.get("name") or "").endswith(STORE_SUFFIX)]
        if frames and any((r.get("name") or "") == "index.csv" for r in rows):
            break
        if time.monotonic() > deadline:
            break
        log.info("%s: not ready yet (%d files), waiting", slug, len(rows))
        time.sleep(poll_s)

    frames = [r for r in rows if (r.get("name") or "").endswith(STORE_SUFFIX)]
    names = {r.get("name") or "" for r in rows}
    return {
        "slug": slug,
        "files": len(rows),
        "frames": len(frames),
        "bytes": sum(int(r["size"]) for r in rows if (r.get("size") or "").isdigit()),
        "has_index": "index.csv" in names,
        "has_manifest": "antara-manifest.json" in names,
        "has_readme": "README.md" in names,
    }
