"""Antara data loop on Kaggle: install, ingest, report, publish."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

WORK = Path("/kaggle/working")
INPUT = Path("/kaggle/input")
SRC = WORK / "antara-src"
SENSOR = "goes19"
WINDOW = "cyclone_ditwah_bob"
LIMIT = "6"


def run(*args: str, check: bool = False) -> None:
    print(f"\n=== {' '.join(args[:2])} ===", flush=True)
    subprocess.run(list(args), check=check)


# The mount path is not the slug, so locate the source instead of guessing.
staged = next((p.parent for p in INPUT.rglob("pyproject.toml")), None)
if staged is None:
    raise SystemExit("attach the antara-source dataset as an input")
print("source:", staged, flush=True)

# /kaggle/input is read-only and `pip install -e` needs to write.
if SRC.exists():
    shutil.rmtree(SRC)
shutil.copytree(staged, SRC)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-e", str(SRC)], check=True)
os.chdir(SRC)

# MOSDAC only: a kernel's Kaggle CLI is already authorized.
try:
    from kaggle_secrets import UserSecretsClient

    secrets = UserSecretsClient()
    for key in ("MOSDAC_USERNAME", "MOSDAC_PASSWORD"):
        try:
            os.environ[key] = secrets.get_secret(key)
        except Exception:
            print(f"{key} not set, INSAT will be skipped", flush=True)
except Exception as exc:
    print(f"kaggle_secrets unavailable: {type(exc).__name__}", flush=True)

run("antara", "config", check=True)
run("antara", "sync", "--sensor", SENSOR, "--window", WINDOW, "--limit", LIMIT)
run("antara", "eda")
run("antara", "publish", "--sensor", SENSOR, "--quiet")
print("\n=== done ===", flush=True)
