"""Settings, physical constants and `params.yaml` access.

Environment holds deployment concerns; `params.yaml` holds anything a DVC stage hashes, so
changing a server address does not invalidate the corpus.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

KAGGLE_WORKING = Path("/kaggle/working")
KAGGLE_INPUT = Path("/kaggle/input")


def detect_environment() -> str:
    """`kaggle`, `container`, or `local`.

    Explicit `ANTARA_ENVIRONMENT` wins. Otherwise the same command works unchanged in all
    three places, which is the point: nothing should need remembering per environment.
    """
    if env := os.environ.get("ANTARA_ENVIRONMENT"):
        return env
    if KAGGLE_WORKING.is_dir() or os.environ.get("KAGGLE_KERNEL_RUN_TYPE"):
        return "kaggle"
    if Path("/.dockerenv").exists():
        return "container"
    return "local"


def find_params() -> Path:
    """Locate `params.yaml` without being told where it is.

    Installed on Kaggle, `REPO_ROOT` points into site-packages while the real file sits under
    /kaggle/working or an attached input.
    """
    for candidate in (
        REPO_ROOT / "params.yaml",
        Path.cwd() / "params.yaml",
        *sorted(KAGGLE_WORKING.glob("*/params.yaml")),
        *sorted(KAGGLE_INPUT.glob("*/params.yaml")),
    ):
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "params.yaml"


def default_root() -> Path:
    """Writable base for data and outputs.

    `REPO_ROOT` is wrong once installed: on Kaggle that is site-packages, lost at session end.
    """
    env = detect_environment()
    if env == "kaggle":
        return KAGGLE_WORKING
    if env == "container":
        return Path("/app")
    return REPO_ROOT


# Outside this range is a decode or calibration fault, not weather.
BT_PHYSICAL_MIN_K: Final = 150.0
BT_PHYSICAL_MAX_K: Final = 350.0

KELVIN_TO_CELSIUS: Final = 273.15

SENSORS: Final = ("goes19", "himawari9", "insat3ds")

NOMINAL_CADENCE_MIN: Final = {"goes19": 10, "himawari9": 10, "insat3ds": 30}

TIR_BAND: Final = {"goes19": "C13", "himawari9": "B13", "insat3ds": "TIR1"}

TIR_WAVELENGTH_UM: Final = {"goes19": 10.35, "himawari9": 10.4, "insat3ds": 10.8}

NOAA_GOES19_BUCKET: Final = "noaa-goes19"
NOAA_GOES19_PRODUCT: Final = "ABI-L1b-RadF"


class Settings(BaseSettings):
    """Deployment configuration. Never holds anything a DVC stage depends on."""

    # Prefixed so a shared environment cannot collide with an unrelated HOST or PORT.
    model_config = SettingsConfigDict(
        env_prefix="ANTARA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: str = Field(default_factory=detect_environment)
    params_path: Path = Field(default_factory=find_params)
    data_root: Path = Field(default_factory=lambda: default_root() / "data")
    outputs_root: Path = Field(default_factory=lambda: default_root() / "outputs")

    mlflow_tracking_uri: str = Field(
        default="http://127.0.0.1:5000", validation_alias="MLFLOW_TRACKING_URI"
    )
    mlflow_experiment: str = "antara"
    mlflow_tracking_username: str | None = Field(
        default=None, validation_alias="MLFLOW_TRACKING_USERNAME"
    )
    mlflow_tracking_password: str | None = Field(
        default=None, validation_alias="MLFLOW_TRACKING_PASSWORD"
    )

    model_alias: str = "champion"
    model_name: str = "antara-interpolator"

    mosdac_username: str | None = Field(default=None, validation_alias="MOSDAC_USERNAME")
    mosdac_password: str | None = Field(default=None, validation_alias="MOSDAC_PASSWORD")

    kaggle_username: str | None = Field(default=None, validation_alias="KAGGLE_USERNAME")
    kaggle_key: str | None = Field(default=None, validation_alias="KAGGLE_KEY")

    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"

    api_base_url: str = Field(default="http://127.0.0.1:8000")

    # Browser-facing links the API hands to the frontend (env ANTARA_MLFLOW_PUBLIC_URL, ...).
    # Unset or empty means "not published", and the API answers null rather than guessing.
    mlflow_public_url: str | None = None
    grafana_public_url: str | None = None
    repo_url: str = "https://github.com/adityabavadekar/antara"
    # Internal only: the API queries it server-side for /v1/monitoring/health.
    prometheus_url: str | None = None
    # Response cache (env ANTARA_REDIS_URL); unset means no caching, never an error.
    redis_url: str | None = None


def public_url(value: str | None) -> str | None:
    """A configured URL without its trailing slash, or None when unset or blank."""
    if value is None or not value.strip():
        return None
    return value.strip().rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_params() -> dict[str, Any]:
    """Load `params.yaml`, the shared contract between DVC, Airflow and the Kaggle launcher."""
    path = get_settings().params_path
    with path.open() as fh:
        loaded = yaml.safe_load(fh)
    if not isinstance(loaded, dict):
        raise TypeError(f"{path} must contain a mapping at the top level")
    return loaded
