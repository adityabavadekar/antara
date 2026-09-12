# Notebooks

Kernels are drivers; implementation lives in `src/antara/`. Setup and credentials:
[README](../README.md#kaggle).

`ingest_kaggle.ipynb` is interactive. `scripts/kernel/` is the same flow headless, pushed by
`task kaggle-run` and by the `kaggle_ingest` DAG.

A kernel cannot clone a private repo, so `kaggle_sync.py` publishes the tracked source as the
`antara-source` dataset with the commit in `GIT_SHA`. The kernel locates it by searching for
`pyproject.toml`, since the mount path differs from the slug. `enable_internet: true` is required
and needs a phone-verified account.

## Gotchas

- `/kaggle/working` is wiped at session end, so only what `antara publish` uploads survives
- A kernel can exit `complete` having published nothing, so `kaggle-run` checks the dataset for
  frames and an index rather than trusting the status
- Publishing is asynchronous: files appear seconds after the CLI returns
- `kaggle kernels output` downloads everything the kernel wrote, corpus included
- A run killed at the 12 h cap still reports `complete`; the `finished` MLflow tag is the signal
- ~30 GPU-hours a week per account, and bulk ingest is CPU-only

Strip outputs before committing (`uv run nbstripout <file>`). Anything reused moves to
`src/antara/`.
