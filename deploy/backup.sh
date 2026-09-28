#!/usr/bin/env bash
# Nightly MLflow backup: the tracking/registry database and the artifact volume, 7 days kept.
# Artifacts live in a Docker volume until they move to S3; this is what makes the host disk
# not the only copy. Cron: `15 2 * * * /home/ubuntu/projects/antara/deploy/backup.sh`.
set -euo pipefail

cd "$(dirname "$0")/.."
dest="backups/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$dest"
docker exec antara-postgres pg_dump -U mlflow -d mlflow -Fc > "$dest/mlflow.dump"
docker exec antara-postgres pg_dump -U mlflow -d mlflow_auth -Fc > "$dest/mlflow_auth.dump"
docker exec antara-mlflow tar czf - -C /mlartifacts . > "$dest/mlartifacts.tgz"
ls -1dt backups/*/ | tail -n +8 | xargs -r rm -rf
echo "backup written to $dest ($(du -sh "$dest" | cut -f1))"
