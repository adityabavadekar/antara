import time
from collections.abc import Iterator

import jwt
import pytest
from fastapi.testclient import TestClient

from antara.config import get_settings
from antara.serving import auth

SECRET = "s" * 48
EMAIL = "analyst@isro.gov.in"
PASSWORD = "correct horse battery"


@pytest.fixture
def client(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ANTARA_JWT_SECRET", SECRET)
    monkeypatch.setenv("ANTARA_AUTH_DB", str(tmp_path / "auth.db"))
    get_settings.cache_clear()
    auth.reset_rate_limits()
    auth.add_user(EMAIL, PASSWORD)
    from antara.serving.app import create_app

    yield TestClient(create_app())
    monkeypatch.undo()
    get_settings.cache_clear()
    auth.reset_rate_limits()


def _login(client: TestClient, password: str = PASSWORD, email: str = EMAIL):
    return client.post("/v1/auth/login", json={"email": email, "password": password})


def _claims(**override: object) -> dict:
    now = int(time.time())
    base = {
        "sub": EMAIL,
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "iss": auth.ISSUER,
        "aud": auth.AUDIENCE,
        "jti": "x",
        "ver": 0,
    }
    return {**base, **override}


def test_public_paths_need_no_token(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/v1/config").status_code == 200


def test_protected_routes_reject_anonymous_requests(client: TestClient) -> None:
    for method, path in [
        ("get", "/v1/model/info"),
        ("post", "/v1/interpolate/upload"),
        ("post", "/interpolate"),
        ("get", "/v1/frames/insat3ds"),
    ]:
        r = getattr(client, method)(path)
        assert r.status_code == 401, path
        assert r.headers["www-authenticate"].startswith("Bearer")


def test_login_and_use_the_token(client: TestClient) -> None:
    r = _login(client, email=" Analyst@ISRO.gov.in ")
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == EMAIL


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient) -> None:
    a, b = _login(client, "wrong password!!"), _login(client, email="nobody@x.org")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_login_is_rate_limited_per_email(client: TestClient) -> None:
    codes = [
        _login(client, "wrong password!!").status_code for _ in range(auth.LOGIN_MAX_PER_EMAIL)
    ]
    assert codes == [401] * auth.LOGIN_MAX_PER_EMAIL
    assert _login(client).status_code == 429


@pytest.mark.parametrize(
    "token",
    [
        jwt.encode(_claims(exp=int(time.time()) - 3600), SECRET, algorithm="HS256"),
        jwt.encode(_claims(aud="someone-else"), SECRET, algorithm="HS256"),
        jwt.encode(_claims(iss="someone-else"), SECRET, algorithm="HS256"),
        jwt.encode(_claims(), "another secret of more than 32 bytes!!", algorithm="HS256"),
        jwt.encode(_claims(), SECRET, algorithm="HS512"),
        jwt.encode({k: v for k, v in _claims().items() if k != "jti"}, SECRET, algorithm="HS256"),
        jwt.encode(_claims(), None, algorithm="none"),
        "not-a-jwt",
    ],
    ids=[
        "expired",
        "audience",
        "issuer",
        "signature",
        "alg-hs512",
        "missing-claim",
        "alg-none",
        "garbage",
    ],
)
def test_bad_tokens_are_rejected(client: TestClient, token: str) -> None:
    r = client.get("/v1/model/info", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_revoke_and_disable_end_existing_sessions(client: TestClient) -> None:
    token = _login(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/v1/auth/me", headers=headers).status_code == 200
    auth.revoke(EMAIL)
    assert client.get("/v1/auth/me", headers=headers).status_code == 401
    auth.reset_rate_limits()
    auth.set_active(EMAIL, False)
    assert _login(client).status_code == 401


def test_password_rules() -> None:
    with pytest.raises(ValueError, match="at least"):
        auth.check_password("short")
    with pytest.raises(ValueError, match="email"):
        auth.normalize_email("not-an-email")


def test_short_secret_refuses_to_start(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTARA_JWT_SECRET", "too-short")
    get_settings.cache_clear()
    from antara.serving.app import create_app

    with pytest.raises(RuntimeError, match="at least"):
        create_app()
    monkeypatch.undo()
    get_settings.cache_clear()
