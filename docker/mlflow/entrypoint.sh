#!/bin/sh
# basic_auth.ini does not expand env vars, so it is written here at startup.
set -eu

cat > /tmp/basic_auth.ini <<INI
[mlflow]
default_permission = READ
database_uri = ${MLFLOW_AUTH_DATABASE_URI}
admin_username = ${MLFLOW_ADMIN_USERNAME}
admin_password = ${MLFLOW_ADMIN_PASSWORD}
INI
export MLFLOW_AUTH_CONFIG_PATH=/tmp/basic_auth.ini

exec mlflow server \
    --backend-store-uri "${MLFLOW_BACKEND_STORE_URI}" \
    --artifacts-destination "${MLFLOW_ARTIFACTS_DESTINATION:-/mlartifacts}" \
    --serve-artifacts \
    --app-name basic-auth \
    --host 0.0.0.0 \
    --port 5000 \
    --workers 1 \
    --allowed-hosts "${MLFLOW_ALLOWED_HOSTS:-localhost,localhost:5000,127.0.0.1:5000,mlflow:5000}" \
    --cors-allowed-origins "${MLFLOW_CORS_ALLOWED_ORIGINS:-http://localhost:5000}"
