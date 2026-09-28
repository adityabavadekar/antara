"""Fail-soft Redis response cache, plus HTTP validators (ETag / 304) for cached GETs.

Redis is an accelerator, never a dependency: with `ANTARA_REDIS_URL` unset or the server down,
every call is a no-op (one warning, a reconnect attempt at most every `RETRY_S`), and handlers
compute as if there were no cache. Socket timeouts are short, so a hung Redis costs a request
at most a fraction of a second.

Keys are `antara:v1:<kind>:<sha256 of canonical params>`. Callers put everything the value
depends on into the params (served model version, index mtimes), so a promotion or a re-ingest
misses naturally instead of needing an invalidation step. Values are zlib-compressed and values
over `MAX_VALUE_BYTES` are not stored.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
import zlib
from collections.abc import Callable
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from prometheus_client import Counter

from antara.config import get_settings

log = logging.getLogger(__name__)

PREFIX = "antara:v1"
SOCKET_TIMEOUT_S = 0.2
RETRY_S = 30.0
MAX_VALUE_BYTES = 8 * 1024 * 1024
ZLIB_LEVEL = 3

CACHE_REQUESTS = Counter(
    "antara_cache_requests_total",
    "Response-cache lookups and stores by kind; result is hit, miss, error or skip",
    ["kind", "result"],
)

# Cache-Control presets for the GET endpoints.
PUBLIC_SHORT = "public, max-age=60"
PRIVATE_LONG = "private, max-age=300"


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.client: Any = None
        self.url: str | None = None
        self.next_retry = 0.0
        self.warned: set[str] = set()
        self.injected = False


_state = _State()


def _warn_once(what: str, message: str) -> None:
    if what not in _state.warned:
        _state.warned.add(what)
        log.warning(message)


def set_client(client: Any) -> None:
    """Use this client (e.g. fakeredis) regardless of settings; `None` restores normal lookup."""
    with _state.lock:
        _state.client = client
        _state.injected = client is not None
        _state.url = None
        _state.next_retry = 0.0


def reset() -> None:
    """Forget the client and any backoff, for tests and settings changes."""
    with _state.lock:
        _state.client = None
        _state.injected = False
        _state.url = None
        _state.next_retry = 0.0
        _state.warned.clear()


def _client() -> Any:
    """The live client, or None when unset, unreachable, or inside the retry backoff."""
    with _state.lock:
        if _state.injected:
            return _state.client
        url = (get_settings().redis_url or "").strip()
        if not url:
            _warn_once("unset", "ANTARA_REDIS_URL is not set; response caching is off")
            return None
        if _state.client is not None and _state.url == url:
            return _state.client
        now = time.monotonic()
        if now < _state.next_retry:
            return None
        try:
            import redis

            client = redis.Redis.from_url(
                url,
                socket_timeout=SOCKET_TIMEOUT_S,
                socket_connect_timeout=SOCKET_TIMEOUT_S,
                retry_on_timeout=False,
            )
            client.ping()
        except Exception as exc:
            _state.next_retry = now + RETRY_S
            _warn_once(f"down:{url}", f"Redis at {url} unreachable ({exc}); caching off, retrying")
            return None
        _state.client, _state.url = client, url
        _state.warned.discard(f"down:{url}")
        log.info("response cache connected to %s", url)
        return client


def _drop(exc: Exception) -> None:
    """A failed call: drop the client and back off, so the next requests skip Redis."""
    with _state.lock:
        if _state.injected:
            return
        _state.client = None
        _state.next_retry = time.monotonic() + RETRY_S
    _warn_once("dropped", f"Redis call failed ({exc}); caching off for {RETRY_S:.0f} s")


def make_key(kind: str, params: dict[str, Any]) -> str:
    canonical = json.dumps(params, sort_keys=True, default=str, separators=(",", ":"))
    return f"{PREFIX}:{kind}:{hashlib.sha256(canonical.encode()).hexdigest()}"


# --------------------------------------------------------------------------- bytes / json


def get_bytes(kind: str, key: str) -> bytes | None:
    client = _client()
    if client is None:
        CACHE_REQUESTS.labels(kind, "skip").inc()
        return None
    try:
        raw = client.get(key)
    except Exception as exc:
        CACHE_REQUESTS.labels(kind, "error").inc()
        _drop(exc)
        return None
    if raw is None:
        CACHE_REQUESTS.labels(kind, "miss").inc()
        return None
    try:
        value = zlib.decompress(raw)
    except zlib.error:
        CACHE_REQUESTS.labels(kind, "error").inc()
        return None
    CACHE_REQUESTS.labels(kind, "hit").inc()
    return value


def set_bytes(kind: str, key: str, value: bytes, ttl_s: float) -> bool:
    if len(value) > MAX_VALUE_BYTES:
        CACHE_REQUESTS.labels(kind, "skip").inc()
        return False
    client = _client()
    if client is None:
        return False
    try:
        client.set(key, zlib.compress(value, ZLIB_LEVEL), ex=max(1, round(ttl_s)))
    except Exception as exc:
        CACHE_REQUESTS.labels(kind, "error").inc()
        _drop(exc)
        return False
    return True


def render_json(payload: Any) -> bytes:
    """Bytes FastAPI's JSONResponse would send for this payload."""
    return json.dumps(
        jsonable_encoder(payload), ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def get_json(kind: str, key: str) -> tuple[bool, Any]:
    """(found, value); a stored JSON null is found."""
    raw = get_bytes(kind, key)
    if raw is None:
        return False, None
    try:
        return True, json.loads(raw)
    except ValueError:
        return False, None


def set_json(kind: str, key: str, value: Any, ttl_s: float) -> bool:
    try:
        body = render_json(value)
    except (TypeError, ValueError):
        CACHE_REQUESTS.labels(kind, "skip").inc()
        return False
    return set_bytes(kind, key, body, ttl_s)


def cached_body(
    kind: str, params: dict[str, Any], ttl_s: float, compute: Callable[[], bytes]
) -> tuple[bytes, str, str]:
    """(body, key, status): cached bytes, or `compute()` stored for next time.

    `status` is hit, miss, skip (Redis unset or down) or off (`ttl_s <= 0`: validators only).
    Exceptions from `compute` (HTTP 4xx included) propagate and nothing is stored.
    """
    key = make_key(kind, params)
    if ttl_s <= 0:
        return compute(), key, "off"
    if _client() is None:
        CACHE_REQUESTS.labels(kind, "skip").inc()
        return compute(), key, "skip"
    body = get_bytes(kind, key)
    if body is not None:
        return body, key, "hit"
    body = compute()
    set_bytes(kind, key, body, ttl_s)
    return body, key, "miss"


# --------------------------------------------------------------------------- HTTP


def etag_for(key: str, body: bytes | None) -> str:
    """Validator over the cache key, and the bytes served when `body` is given.

    Key-only suits inference outputs: the key already holds the model version and index mtime,
    and the payload carries timings that differ on every recompute. Body-derived suits
    metadata whose content can change under an unchanged key (MLflow answers, file presence).
    """
    h = hashlib.sha256(key.encode())
    if body is not None:
        h.update(body)
    return f'"{h.hexdigest()[:32]}"'


def _matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    if header.strip() == "*":
        return True
    tags = [t.strip().removeprefix("W/") for t in header.split(",")]
    return etag in tags


def conditional(
    request: Request | None,
    body: bytes,
    key: str,
    media_type: str,
    cache_control: str | None,
    headers: dict[str, str] | None = None,
    status: str | None = None,
    etag_from_body: bool = True,
) -> Response:
    """200 with ETag/Cache-Control, or 304 when the client already holds this version."""
    etag = etag_for(key, body if etag_from_body else None)
    out = {"ETag": etag, **({"Cache-Control": cache_control} if cache_control else {})}
    if status is not None:
        out["X-Cache"] = status
    if request is not None and _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=out)
    return Response(content=body, media_type=media_type, headers={**out, **(headers or {})})


def json_response(
    request: Request | None,
    kind: str,
    params: dict[str, Any],
    ttl_s: float,
    compute: Callable[[], Any],
    cache_control: str | None = None,
    etag_from_body: bool = True,
) -> Response:
    """A JSON handler through Redis; GETs (a `request` and `cache_control`) also get ETags."""
    body, key, status = cached_body(kind, params, ttl_s, lambda: render_json(compute()))
    if cache_control is None:
        return Response(content=body, media_type="application/json", headers={"X-Cache": status})
    return conditional(
        request,
        body,
        key,
        "application/json",
        cache_control,
        status=status,
        etag_from_body=etag_from_body,
    )


# Attachments (exports) are stored as a small JSON header, a NUL, then the file bytes.


def pack_attachment(filename: str, media_type: str, content: bytes) -> bytes:
    head = json.dumps({"filename": filename, "media_type": media_type}).encode()
    return head + b"\0" + content


def attachment_response(
    request: Request | None,
    packed: bytes,
    key: str,
    cache_control: str | None,
    status: str | None = None,
) -> Response:
    head, _, content = packed.partition(b"\0")
    meta = json.loads(head)
    extra = {"Content-Disposition": f'attachment; filename="{meta["filename"]}"'}
    if cache_control is None:
        if status is not None:
            extra["X-Cache"] = status
        return Response(content=content, media_type=meta["media_type"], headers=extra)
    # Exports embed a write time (NetCDF history), so the version is the key, not the bytes.
    return conditional(
        request,
        content,
        key,
        meta["media_type"],
        cache_control,
        extra,
        status=status,
        etag_from_body=False,
    )
