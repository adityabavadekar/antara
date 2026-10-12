import pytest

from antara.serving import geo

GOES = {"sub_lon_deg": -75.2, "step_urad": 56.0, "native_px": 5424}


def test_sub_satellite_point_and_space() -> None:
    p = geo.projection(GOES, (5424, 5424))
    assert geo.latlon(p, 2711.5, 2711.5) == (0.0, -75.2)
    assert geo.latlon(p, 0, 0) is None  # disk corner is space


def test_pooled_grid_matches_native() -> None:
    native = geo.latlon(geo.projection(GOES, (5424, 5424)), 1001, 2001)
    pooled = geo.latlon(geo.projection(GOES, (2712, 2712)), 500.25, 1000.25)
    assert native == pytest.approx(pooled, abs=0.05)


def test_north_is_up_and_east_is_right() -> None:
    p = geo.projection(GOES, (5424, 5424))
    lat_n, _ = geo.latlon(p, 1500, 2711.5)
    _, lon_e = geo.latlon(p, 2711.5, 3500)
    assert lat_n > 0 and lon_e > -75.2
