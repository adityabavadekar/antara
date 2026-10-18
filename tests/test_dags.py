"""DAG contracts: every command a DAG calls exists, and no DAG imports the package.

Parsed rather than executed, so these need no scheduler.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import typer.main

from antara.cli import app

DAGS_DIR = Path(__file__).resolve().parents[1] / "airflow" / "dags"
DAG_FILES = sorted(p for p in DAGS_DIR.glob("*.py") if p.name != "common.py")

EXPECTED = {
    "kaggle_ingest",
    "ingest_daily",
    "preprocess",
    "interpolate_batch",
    "evaluate",
    "retrain",
    "report",
    "nowcast_alerts",
}


def commands() -> set[str]:
    return {c.name for c in typer.main.get_command(app).commands.values()}


def called(path: Path) -> set[str]:
    """First string argument of every `antara(...)` call."""
    tree = ast.parse(path.read_text())
    found = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "antara"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            found.add(node.args[0].value)
    return found


def test_expected_dags_present() -> None:
    assert {p.stem for p in DAG_FILES} == EXPECTED


@pytest.mark.parametrize("path", DAG_FILES, ids=lambda p: p.stem)
def test_commands_exist(path: Path) -> None:
    """Every command a DAG invokes is registered."""
    missing = called(path) - commands()
    assert not missing, f"{path.name} calls unregistered commands: {sorted(missing)}"


@pytest.mark.parametrize("path", DAG_FILES, ids=lambda p: p.stem)
def test_dag_id_matches_filename(path: Path) -> None:
    """One DAG per file, named after it."""
    ids = re.findall(r'dag_id="([^"]+)"', path.read_text())
    assert ids == [path.stem]


@pytest.mark.parametrize("path", DAG_FILES, ids=lambda p: p.stem)
def test_no_pipeline_logic(path: Path) -> None:
    """Pipeline logic belongs in `antara.cli`, so DVC and Airflow stay on one implementation."""
    src = path.read_text()
    assert "import antara" not in src and "from antara" not in src


@pytest.mark.integration
def test_dags_import() -> None:
    """Real Airflow parse, so it needs the orchestrate extra."""
    pytest.importorskip("airflow")
    import sys

    sys.path.insert(0, str(DAGS_DIR))
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAGS_DIR), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    assert set(bag.dag_ids) == EXPECTED
