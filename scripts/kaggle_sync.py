"""Publish the source as a Kaggle dataset and push the kernel that runs it."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = Path(tempfile.gettempdir()) / "antara-kaggle"
TRACKED = ["src", "params.yaml", "pyproject.toml", "README.md"]


def _kaggle_exe() -> list[str]:
    exe = Path(sys.executable).parent / "kaggle"
    if exe.exists():
        return [str(exe)]
    if found := shutil.which("kaggle"):
        return [found]
    raise SystemExit("no kaggle CLI: install it with `task setup-orchestrate`")


def kaggle(*args: str) -> None:
    cmd = [*_kaggle_exe(), *args]
    print("$", " ".join(cmd), flush=True)
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        raise SystemExit(1)


def _git(*args: str) -> str:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip()


def _owner() -> str:
    """Params, else KAGGLE_USERNAME, else the authenticated CLI."""
    import yaml

    cfg = yaml.safe_load((ROOT / "params.yaml").read_text()).get("publish") or {}
    if cfg.get("owner"):
        return str(cfg["owner"])
    if env := os.environ.get("KAGGLE_USERNAME"):
        return env
    out = subprocess.run([*_kaggle_exe(), "config", "view"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "username" in line and (name := line.split(":")[-1].strip()):
            return name
    raise SystemExit("no Kaggle account: set publish.owner, KAGGLE_USERNAME, or log in")


def stage(dst: Path) -> list[Path]:
    """Copy the tracked source and stamp the commit, since the payload carries no .git."""
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)

    files = [Path(p) for p in _git("ls-files", *TRACKED).split() if not p.startswith("frontend/")]
    for rel in files:
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst / rel)

    sha = _git("rev-parse", "--short", "HEAD")
    dirty = "-dirty" if _git("status", "--porcelain") else ""
    (dst / "GIT_SHA").write_text(f"{sha}{dirty}\n")
    print(f"staged {len(files)} files at {sha}{dirty}")
    return files


def verify(dst: Path) -> None:
    """Refuse to ship a package missing modules the working tree has."""
    real = {
        p.relative_to(ROOT / "src")
        for p in (ROOT / "src").rglob("*.py")
        if "__pycache__" not in str(p)
    }
    shipped = {p.relative_to(dst / "src") for p in (dst / "src").rglob("*.py")}
    if missing := real - shipped:
        raise SystemExit(f"payload is missing {len(missing)} modules: {sorted(map(str, missing))}")
    print(f"payload complete: {len(shipped)} modules")


def push_dataset(slug: str, notes: str) -> None:
    stage(STAGE)
    verify(STAGE)
    meta = {"title": "Antara source", "id": slug, "licenses": [{"name": "other"}]}
    (STAGE / "dataset-metadata.json").write_text(json.dumps(meta, indent=2))
    args = ["-p", str(STAGE), "-m", notes, "--keep-tabular", "--dir-mode", "zip"]
    kaggle("datasets", "version", *args)


def push_kernel(slug: str, kernel: str) -> None:
    """Render the metadata in a temp directory, keeping the tracked file free of an account."""
    src = ROOT / "scripts" / "kernel"
    meta = json.loads((src / "kernel-metadata.json").read_text())
    meta["id"] = kernel
    meta["dataset_sources"] = [slug]

    with tempfile.TemporaryDirectory(prefix="antara-kernel-") as tmp:
        out = Path(tmp)
        for f in src.iterdir():
            if f.is_file():
                shutil.copy2(f, out / f.name)
        (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
        kaggle("kernels", "push", "-p", str(out))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", default=None, help="defaults to the authenticated account")
    ap.add_argument("--dataset", default="antara-source")
    ap.add_argument("--kernel", default="antara-data-loop")
    ap.add_argument("--notes", default="source sync")
    ap.add_argument("--kernel-only", action="store_true")
    args = ap.parse_args()

    owner = args.owner or _owner()
    slug = f"{owner}/{args.dataset}"

    if not args.kernel_only:
        push_dataset(slug, args.notes)
    push_kernel(slug, f"{owner}/{args.kernel}")


if __name__ == "__main__":
    sys.exit(main())
