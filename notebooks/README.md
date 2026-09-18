# Notebooks

Interactive drivers for the Antara pipeline. Core implementation lives in `src/antara/`.

- **`ingest_kaggle.ipynb`**: Interactive notebook for running the sync, EDA, and publish workflow on Kaggle.

Headless kernel runs are managed under `scripts/kernel/`, triggered via `task kaggle-run` or Airflow DAGs.
