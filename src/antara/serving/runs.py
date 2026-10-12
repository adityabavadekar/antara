"""Each user's recent interpolation runs, stored with their full result so any run reopens as it was."""

from __future__ import annotations

import gzip
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from antara.config import get_settings

KEEP_PER_USER = 30
ANONYMOUS = "local"
_lock = threading.Lock()


def _db_path() -> Path:
    s = get_settings()
    return s.runs_db or s.outputs_root / "runs.db"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS runs ("
        " id TEXT PRIMARY KEY, user TEXT NOT NULL, created REAL NOT NULL, summary TEXT NOT NULL,"
        " result BLOB NOT NULL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS runs_user ON runs (user, created)")
    return conn


def user_of(request: Request) -> str:
    return getattr(request.state, "user", None) or ANONYMOUS


def summarize(result: dict[str, Any], request_fields: dict[str, Any]) -> dict[str, Any]:
    model = (result.get("metrics") or {}).get("model") or {}
    blend = (result.get("metrics") or {}).get("blend") or {}
    return {
        **request_fields,
        "source": result.get("source"),
        "sensor": result.get("sensor"),
        "t0": result.get("t0"),
        "t1": result.get("t1"),
        "t2": result.get("t2"),
        "gap_min": result.get("gap_min"),
        "model_version": result.get("model_version"),
        "ssim": model.get("ssim"),
        "blend_ssim": blend.get("ssim"),
        "l1_k": model.get("mae_k", model.get("l1_k")),
        "latency_ms": result.get("latency_ms"),
    }


def record(user: str, summary: dict[str, Any], body: bytes) -> str:
    run_id = uuid.uuid4().hex[:12]
    now = time.time()
    with _lock, _connect() as conn:
        conn.execute(
            "INSERT INTO runs (id, user, created, summary, result) VALUES (?, ?, ?, ?, ?)",
            (run_id, user, now, json.dumps(summary), gzip.compress(body, 6)),
        )
        conn.execute(
            "DELETE FROM runs WHERE user = ? AND id NOT IN "
            "(SELECT id FROM runs WHERE user = ? ORDER BY created DESC LIMIT ?)",
            (user, user, KEEP_PER_USER),
        )
    return run_id


def list_runs(user: str, limit: int) -> list[dict[str, Any]]:
    with _lock, _connect() as conn:
        rows = conn.execute(
            "SELECT id, created, summary FROM runs WHERE user = ? ORDER BY created DESC LIMIT ?",
            (user, limit),
        ).fetchall()
    return [
        {
            "id": r[0],
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r[1])),
            **json.loads(r[2]),
        }
        for r in rows
    ]


router = APIRouter(prefix="/v1/runs", tags=["runs"])


@router.get("")
def runs(request: Request, limit: int = 20) -> dict[str, Any]:
    return {"items": list_runs(user_of(request), max(1, min(limit, KEEP_PER_USER)))}


@router.get("/{run_id}", response_model=None)
def run(run_id: str, request: Request) -> Response:
    with _lock, _connect() as conn:
        row = conn.execute(
            "SELECT result FROM runs WHERE id = ? AND user = ?", (run_id, user_of(request))
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"no run {run_id}")
    return Response(content=gzip.decompress(row[0]), media_type="application/json")


@router.delete("")
def clear(request: Request) -> dict[str, int]:
    with _lock, _connect() as conn:
        n = conn.execute("DELETE FROM runs WHERE user = ?", (user_of(request),)).rowcount
    return {"deleted": n}
