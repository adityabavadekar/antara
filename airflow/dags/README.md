# DAGs

Seven DAGs on Airflow 3 (Task SDK, asset-triggered). `task airflow-up` runs them.

| DAG | Schedule | Runs | Status |
|---|---|---|---|
| `ingest_daily` | `17 3 * * *` | `sync` per sensor → `compact` → `eda`, emits `frames` | **works** |
| `kaggle_ingest` | `23 4 * * *` | push the kernel, wait, verify the dataset | **works** |
| `preprocess` | on `frames` | `validate` per sensor → `features`, emits `triplets` | stub |
| `retrain` | on `triplets` | gate on drift, new data and cooldown → `train` → register | stub |
| `evaluate` | on `challenger` | score champion and challenger → `compare` | stub |
| `interpolate_batch` | on `frames` | densify a day of INSAT to `.nc` | stub |
| `report` | `43 5 * * 1` | `eda` → `model-card` | `eda` works |

A stub parses with a correct graph; its tasks raise `NotImplementedError` from the CLI command they
call.

Tasks shell out to the same `antara` CLI that DVC stages use, so pipeline logic stays out of DAG
files. `tests/test_dags.py` rejects `import antara` here and checks every command a DAG invokes
exists. `common.py` holds the defaults, the assets and `antara()`.

`retrain` stops at registering a `challenger`; moving `champion` needs evaluate → approval → deploy.
