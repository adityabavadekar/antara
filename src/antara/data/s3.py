"""Anonymous S3 access, shared by the NOAA-hosted sensors."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")

_local = threading.local()


def client():
    """Unsigned client, cached per thread.

    Construction costs ~0.5s, more than the listing it serves. Thread-local rather than
    global because botocore clients are not documented as thread-safe.
    """
    c = getattr(_local, "client", None)
    if c is None:
        import boto3
        from botocore import UNSIGNED
        from botocore.config import Config

        c = _local.client = boto3.client(
            "s3",
            config=Config(
                signature_version=UNSIGNED,
                max_pool_connections=32,
                retries={"max_attempts": 5, "mode": "adaptive"},
            ),
        )
    return c


def gather(fn: Callable[[T], R], items: Iterable[T], workers: int) -> Iterator[R]:
    """Map `fn` over `items` concurrently, yielding in input order.

    Order matters: the ingest loop walks granules chronologically, and resume depends on it.
    """
    items = list(items)
    if workers <= 1 or len(items) <= 1:
        yield from (fn(x) for x in items)
        return
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        yield from pool.map(fn, items)


def list_keys(bucket: str, prefix: str) -> Iterator[tuple[str, int]]:
    """Yield `(key, size)` under `prefix`, paginated."""
    paginator = client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            yield obj["Key"], obj["Size"]


def list_prefixes(bucket: str, prefixes: Iterable[str], workers: int) -> list[tuple[str, int]]:
    """Concurrent `list_keys` over several prefixes, concatenated in prefix order.

    Buckets are keyed by hour or scan slot, so a day is 24 or 144 independent round trips.
    """
    out: list[tuple[str, int]] = []
    for keys in gather(lambda p: list(list_keys(bucket, p)), prefixes, workers):
        out.extend(keys)
    return out


def download(bucket: str, key: str, dst: Path) -> Path:
    """Download via a `.part` sibling and rename, so a resume cannot read a half-file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(dst.suffix + ".part")
    part.unlink(missing_ok=True)
    client().download_file(bucket, key, str(part))
    part.rename(dst)
    return dst
