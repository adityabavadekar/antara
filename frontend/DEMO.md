# Antara recorded demo

This branch exports a read-only website. Run `pnpm install --frozen-lockfile` and
`pnpm build` in `frontend`. The static site is in `out/`. No API or credentials are needed.

The seven scenes are the latest EC2 results for each distinct sensor, time window and crop in
the saved inference history. Images, temperature arrays, scores and inference latencies come
from those runs. The overview, corpus, model, evaluation and regional storm summaries were
exported using the restored API, satellite files, model and MLflow metadata. Storm warnings
are historical. The MLflow and Grafana links open screenshots.

Keep this branch separate from the authenticated application on main. Only publish reviewed
recordings and summaries. Never include the source databases, deployment secrets or account data.
