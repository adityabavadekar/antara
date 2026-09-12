"""EDA correctness over the ingest index."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from antara.data.eda import find_gaps, summarize, triplet_yield


def rows(start: datetime, n: int, window: str, step_min: float = 10.0) -> list[dict]:
    return [
        {
            "timestamp": start + timedelta(minutes=step_min * i),
            "window": window,
            "source_bytes": 1000,
            "stored_bytes": 400,
            "bt_min": 200.0,
            "bt_max": 300.0,
            "bt_mean": 260.0,
            "nan_fraction": 0.2,
            "cloud_fraction_240k": 0.1,
            "cloud_fraction_260k": 0.2,
        }
        for i in range(n)
    ]


def test_disjoint_windows_are_not_one_span() -> None:
    """Two 6-frame windows five months apart: 12 frames, 12 expected, no gaps.

    Treating the index as one continuous span reported ~21,000 missing frames instead.
    """
    a = rows(datetime(2026, 4, 18, tzinfo=UTC), 6, "april")
    b = rows(datetime(2026, 9, 10, tzinfo=UTC), 6, "september")
    s = summarize(a + b, 10.0)

    assert s["frames"] == 12
    assert s["expected_frames"] == 12
    assert s["completeness"] == 1.0
    assert s["gaps"] == 0
    assert s["missing_frames"] == 0


def test_real_gap_inside_a_window_is_counted() -> None:
    """A gap inside a window is a real loss and is still counted."""
    r = rows(datetime(2026, 4, 18, tzinfo=UTC), 3, "april")
    r += rows(datetime(2026, 4, 18, 1, 0, tzinfo=UTC), 3, "april")
    s = summarize(r, 10.0)

    assert s["gaps"] == 1
    assert s["missing_frames"] == 3


def test_triplets_do_not_span_windows() -> None:
    """A triplet needs three consecutive frames, so it cannot straddle two windows."""
    a = rows(datetime(2026, 4, 18, tzinfo=UTC), 3, "april")
    b = rows(datetime(2026, 9, 10, tzinfo=UTC), 3, "september")
    assert summarize(a + b, 10.0)["triplets"] == 2


def test_gap_costs_three_triplets() -> None:
    """One missing frame breaks every window containing it."""
    r = rows(datetime(2026, 4, 18, tzinfo=UTC), 6, "april")
    assert triplet_yield(r, 10.0) == 4
    del r[3]
    assert triplet_yield(r, 10.0) == 1
    assert len(find_gaps(r, 10.0)) == 1


def test_empty_index() -> None:
    assert summarize([], 10.0) == {}
