"""Response cache (Redis, fail-soft), HTTP validators, and the decoded-frame disk cache."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import fakeredis
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from antara.config import get_settings
from antara.serving import cache, corpus, registry
from antara.serving.inference import pipeline
from antara.serving.routes_corpus import IndexedInterpolateRequest, _indexed_key
from antara.serving.routes_corpus import router as corpus_router
from test_routes_corpus import BASE, _iso, data_root  # noqa: F401


def _count(kind: str, result: str) -> float:
    v = REGISTRY.get_sample_value("antara_cache_requests_total", {"kind": kind, "result": result})
    return v or 0.0


@pytest.fixture
def fake_redis() -> Iterator[fakeredis.FakeRedis]:
    r = fakeredis.FakeRedis()
    cache.set_client(r)
    registry.clear_cache()
    yield r
    cache.reset()
    registry.clear_cache()


@pytest.fixture
def client(data_root: Path) -> TestClient:  # noqa: F811
    app = FastAPI()
    app.include_router(corpus_router)
    return TestClient(app)


# --------------------------------------------------------------------------- fail-soft


def test_noop_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTARA_REDIS_URL", raising=False)
    get_settings.cache_clear()
    cache.reset()
    before = _count("t_unset", "skip")
    assert cache.get_bytes("t_unset", "k") is None
    assert cache.set_bytes("t_unset", "k", b"v", 10) is False
    body, _, status = cache.cached_body("t_unset", {"a": 1}, 10, lambda: b"computed")
    assert (body, status) == (b"computed", "skip")
    assert _count("t_unset", "skip") == before + 2
    get_settings.cache_clear()


def test_noop_when_unreachable_is_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_REDIS_URL", "redis://127.0.0.1:9/0")
    get_settings.cache_clear()
    cache.reset()
    try:
        start = time.perf_counter()
        assert cache.get_bytes("t_down", "k") is None
        first = time.perf_counter() - start
        start = time.perf_counter()
        for _ in range(50):  # inside the retry backoff: no connection attempts at all
            assert cache.get_bytes("t_down", "k") is None
        rest = time.perf_counter() - start
        assert first < 1.0 and rest < 0.1
    finally:
        cache.reset()
        get_settings.cache_clear()


def test_redis_errors_drop_to_noop() -> None:
    class Broken:
        def get(self, key: str) -> bytes:
            raise ConnectionError("boom")

        def set(self, *a: object, **k: object) -> None:
            raise ConnectionError("boom")

    cache.set_client(Broken())
    try:
        before = _count("t_err", "error")
        body, _, _ = cache.cached_body("t_err", {"a": 1}, 10, lambda: b"x")
        assert body == b"x"
        assert _count("t_err", "error") == before + 2
    finally:
        cache.reset()


# --------------------------------------------------------------------------- hit / miss


def test_hit_miss_roundtrip_and_size_cap(fake_redis: fakeredis.FakeRedis) -> None:
    calls = []

    def compute() -> bytes:
        calls.append(1)
        return b"payload" * 100

    hits, misses = _count("t_rt", "hit"), _count("t_rt", "miss")
    a = cache.cached_body("t_rt", {"x": 1, "y": [1, 2]}, 60, compute)
    b = cache.cached_body("t_rt", {"y": [1, 2], "x": 1}, 60, compute)  # key order irrelevant
    assert a[0] == b[0] and a[1] == b[1] and (a[2], b[2]) == ("miss", "hit")
    assert len(calls) == 1
    assert _count("t_rt", "hit") == hits + 1 and _count("t_rt", "miss") == misses + 1
    (key,) = fake_redis.keys("antara:v1:t_rt:*")
    assert 0 < fake_redis.ttl(key) <= 60
    assert fake_redis.get(key) != b"payload" * 100  # stored compressed

    big = os.urandom(cache.MAX_VALUE_BYTES + 1)
    assert cache.set_bytes("t_rt", "big", big, 60) is False
    assert fake_redis.get("big") is None

    found, value = cache.get_json("t_rt", "nope")
    assert not found and value is None
    cache.set_json("t_rt", "j", {"v": None}, 60)
    assert cache.get_json("t_rt", "j") == (True, {"v": None})


def test_indexed_interpolation_served_from_cache(
    client: TestClient, fake_redis: fakeredis.FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = pipeline.synthesize
    calls = []

    def counting(*a: object, **k: object) -> dict:
        calls.append(1)
        return real(*a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(pipeline, "synthesize", counting)
    body = {"sensor": "insat3ds", "t0": _iso(BASE), "gap_min": 60, "size": 128}
    r1 = client.post("/v1/interpolate/indexed", json=body)
    # The same instant spelled differently shares the entry.
    r2 = client.post(
        "/v1/interpolate/indexed", json={**body, "t0": BASE.isoformat().replace("Z", "")}
    )
    assert r1.status_code == r2.status_code == 200
    assert (r1.headers["x-cache"], r2.headers["x-cache"]) == ("miss", "hit")
    assert r1.json() == r2.json()
    assert len(calls) == 1
    # Errors are not cached.
    bad = {**body, "t0": "2020-01-01T00:00:00Z"}
    assert client.post("/v1/interpolate/indexed", json=bad).status_code == 404
    assert client.post("/v1/interpolate/indexed", json=bad).status_code == 404


def test_key_tracks_model_version_and_index_mtime(
    data_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    req = IndexedInterpolateRequest(sensor="insat3ds", t0=_iso(BASE))
    k1 = cache.make_key("interpolate", _indexed_key(req))
    monkeypatch.setattr(pipeline, "model_version", "antara-interpolator:v99")
    k2 = cache.make_key("interpolate", _indexed_key(req))
    index = corpus.index_path("insat3ds")
    st = index.stat()
    os.utime(index, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    k3 = cache.make_key("interpolate", _indexed_key(req))
    assert len({k1, k2, k3}) == 3
    assert cache.make_key("interpolate", _indexed_key(req)) == k3


def test_mlflow_results_survive_a_restart_via_redis(
    fake_redis: fakeredis.FakeRedis,
) -> None:
    calls = []

    def fetch() -> dict:
        calls.append(1)
        return {"answer": 42}

    assert registry._cached(("t_mlflow", "uri"), fetch) == {"answer": 42}
    registry.clear_cache()  # a new process: L1 empty, Redis still warm
    assert registry._cached(("t_mlflow", "uri"), fetch) == {"answer": 42}
    assert len(calls) == 1

    def failing() -> dict:
        raise registry.RegistryUnavailableError("down")

    with pytest.raises(registry.RegistryUnavailableError):
        registry._cached(("t_mlflow_fail", "uri"), failing)
    assert not fake_redis.keys("*t_mlflow_fail*")
    assert len(fake_redis.keys("antara:v1:mlflow:*")) == 1  # the failure was not stored


# --------------------------------------------------------------------------- HTTP validators


def test_etag_and_304(client: TestClient) -> None:
    r = client.get("/v1/corpus/coverage")
    assert r.status_code == 200
    etag = r.headers["etag"]
    assert r.headers["cache-control"] == "public, max-age=60"
    again = client.get("/v1/corpus/coverage", headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""
    assert again.headers["etag"] == etag
    weak = client.get("/v1/corpus/coverage", headers={"If-None-Match": f'"x", W/{etag}'})
    assert weak.status_code == 304
    assert client.get("/v1/corpus/coverage", headers={"If-None-Match": '"x"'}).status_code == 200

    frames = client.get("/v1/frames/insat3ds?limit=3")
    assert frames.headers["cache-control"] == "public, max-age=60"
    assert len(frames.json()["frames"]) == 3

    t = client.get("/v1/timeline/insat3ds?count=2&size=128")
    assert t.headers["cache-control"] == "private, max-age=300"
    assert (
        client.get(
            "/v1/timeline/insat3ds?count=2&size=128", headers={"If-None-Match": t.headers["etag"]}
        ).status_code
        == 304
    )

    g = client.get("/v1/timeline/insat3ds/export?format=gif&count=2&size=128")
    assert g.headers["cache-control"] == "private, max-age=300"
    assert g.headers["content-disposition"].startswith("attachment;")
    assert g.content[:3] == b"GIF"
    h = client.get(
        "/v1/timeline/insat3ds/export?format=gif&count=2&size=128",
        headers={"If-None-Match": g.headers["etag"]},
    )
    assert h.status_code == 304


def test_exports_served_from_cache(client: TestClient, fake_redis: fakeredis.FakeRedis) -> None:
    url = f"/v1/timeline/insat3ds/export?format=nc&count=2&size=128&start={_iso(BASE)}"
    a, b = client.get(url), client.get(url)
    assert (a.headers["x-cache"], b.headers["x-cache"]) == ("miss", "hit")
    assert a.content == b.content and a.headers["etag"] == b.headers["etag"]
    assert b.headers["content-disposition"] == a.headers["content-disposition"]
    body = {"sensor": "insat3ds", "t0": _iso(BASE), "gap_min": 60, "size": 128}
    x = client.post("/v1/interpolate/export", json=body)
    y = client.post("/v1/interpolate/export", json=body)
    assert (x.headers["x-cache"], y.headers["x-cache"]) == ("miss", "hit")
    assert x.content == y.content and "etag" not in y.headers  # POST: no validators


# --------------------------------------------------------------------------- frame disk cache


def test_frame_disk_cache_writes_once_then_memmaps(
    data_root: Path,  # noqa: F811
) -> None:
    frame = next(f for f in corpus.load_frames("insat3ds") or [] if f.local)
    a = corpus.load_pixels("insat3ds", frame.path)
    files = list((corpus.disk_cache_root() / "insat3ds").glob("*.npy"))
    assert len(files) == 1 and files[0].name.startswith(frame.path.stem + ".")
    assert isinstance(a, np.memmap) and a.dtype == np.float16
    assert not a.flags.writeable
    written = files[0].stat().st_mtime_ns

    corpus.clear_caches()  # a restart: memory LRU gone, disk cache stays
    b = corpus.load_pixels("insat3ds", frame.path)
    assert isinstance(b, np.memmap)
    assert [p.stat().st_mtime_ns >= written for p in files] == [True]
    assert len(list((corpus.disk_cache_root() / "insat3ds").glob("*.npy"))) == 1

    crop = corpus.crop_kelvin(b, 10, 20, 64)
    assert crop.dtype == np.float32 and crop.shape == (64, 64) and crop.flags.writeable
    # INSAT space (<= 180 K) is NaN in the cache already; values within float16 rounding.
    assert np.isnan(b[0, 0])
    ref = corpus._read_pixels("insat3ds", frame.path)
    assert np.nanmax(np.abs(ref[10:74, 20:84] - crop)) <= 0.25

    # A rewritten source file gets a new cache entry and the stale one is removed.
    st = frame.path.stat()
    os.utime(frame.path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    corpus.clear_caches()
    corpus.load_pixels("insat3ds", frame.path)
    now = list((corpus.disk_cache_root() / "insat3ds").glob("*.npy"))
    assert len(now) == 1 and now[0] != files[0]


def test_frame_disk_cache_cap_and_disable(
    data_root: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    local = [f for f in corpus.load_frames("insat3ds") or [] if f.local]
    one = 160 * 160 * 2 + 128  # float16 frame + .npy header
    monkeypatch.setenv("ANTARA_FRAME_DISK_CACHE_GB", str(2.5 * one / 1e9))
    for f in local[:4]:
        corpus.load_pixels("insat3ds", f.path)
        time.sleep(0.01)
    kept = sorted((corpus.disk_cache_root() / "insat3ds").glob("*.npy"))
    assert len(kept) == 2
    assert {p.name.split(".")[0] for p in kept} == {f.path.stem for f in local[2:4]}

    monkeypatch.setenv("ANTARA_FRAME_DISK_CACHE_GB", "0")
    corpus.clear_caches()
    arr = corpus.load_pixels("insat3ds", local[5].path)
    assert not isinstance(arr, np.memmap) and arr.dtype == np.float32
    assert not any(p.name.startswith(local[5].path.stem) for p in kept)
