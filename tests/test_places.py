from antara.serving import geo, places

INSAT = {"sub_lon_deg": 82.0, "step_urad": 111.77, "native_px": 2816}


def test_india_crop_lists_india_first_with_borders() -> None:
    r, c = geo.pixel(geo.projection(INSAT, (2816, 2805)), 22.0, 79.0)
    out = places.crop_places(INSAT, (2816, 2805), r - 128, c - 128, 256)
    assert out is not None
    assert out["countries"][0]["iso2"] == "IN"
    assert 0.9 < out["countries"][0]["share"] <= 1.0
    assert out["borders"] and all(len(line) > 1 for line in out["borders"])
    assert len(out["grid"]) == places.GRID and out["grid"][places.GRID // 2][places.GRID // 2] == 0


def test_open_ocean_has_no_country() -> None:
    r, c = geo.pixel(geo.projection(INSAT, (2816, 2805)), -20.0, 80.0)
    out = places.crop_places(INSAT, (2816, 2805), r - 32, c - 32, 64)
    assert out is not None and out["countries"] == [] and out["water_share"] == 1.0


def test_off_disk_crop_has_no_places() -> None:
    assert places.crop_places(INSAT, (2816, 2805), 0, 0, 32) is None
