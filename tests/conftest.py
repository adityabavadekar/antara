import pytest

from antara.config import get_settings


@pytest.fixture(autouse=True)
def _isolated_state_dbs(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path_factory.mktemp("state")
    monkeypatch.setenv("ANTARA_RUNS_DB", str(root / "runs.db"))
    monkeypatch.setenv("ANTARA_AUTH_DB", str(root / "auth.db"))
    monkeypatch.setenv("ANTARA_WARM_NOWCAST", "0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
