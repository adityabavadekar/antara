"""Create a tiny local indexed corpus for exercising the preview endpoint."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from antara.data.ingest import INDEX_FIELDS, store


output_dir = Path("outputs/preview-demo")
output_dir.mkdir(parents=True, exist_ok=True)
start = datetime(2026, 9, 10, tzinfo=UTC)

rows: list[dict[str, str]] = []
for index in range(3):
    height, width = 64, 64
    y, x = np.mgrid[:height, :width]
    frame = 275.0 + index * 5.0 + 3.0 * np.sin((x + index * 6) / 8.0)
    frame = frame.astype(np.float32)
    filename = f"preview-{index}.h5"
    store(frame, output_dir / filename)

    row = dict.fromkeys(INDEX_FIELDS, "")
    row.update(
        {
            "sensor": "insat3ds",
            "timestamp": (start + timedelta(minutes=index * 30)).isoformat(),
            "path": filename,
            "shape": f"{height}x{width}",
            "bt_min": str(float(np.min(frame))),
            "bt_max": str(float(np.max(frame))),
            "bt_mean": str(float(np.mean(frame))),
            "bt_std": str(float(np.std(frame))),
            "nan_fraction": "0.0",
        }
    )
    rows.append(row)

with (output_dir / "index.csv").open("w", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=INDEX_FIELDS)
    writer.writeheader()
    writer.writerows(rows)

print(output_dir.resolve() / "index.csv")
