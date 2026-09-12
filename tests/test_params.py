"""params.yaml is the shared contract between DVC stages, Airflow tasks and the Kaggle
launcher, and five people will edit it. This guards the one field whose silent change would
invalidate every metric in the project."""

from antara.config import get_params


def test_split_stays_chronological() -> None:
    # Consecutive satellite frames are minutes apart and near-identical, so a random
    # split puts near-duplicates on both sides and inflates SSIM into a meaningless number.
    # Nothing errors when this changes, which is why it needs a test.
    split = get_params()["split"]
    assert split["mode"] == "event_window_chronological"
    assert abs(sum(split["ratios"].values()) - 1.0) < 1e-9
