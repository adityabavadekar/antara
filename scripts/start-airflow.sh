#!/usr/bin/env bash
# Start Airflow (web UI, scheduler, DAG processor) and print where to open it.
set -euo pipefail

cd "$(dirname "$0")/.."
units=(airflow-api airflow-scheduler airflow-dag-processor)

systemctl --user start "${units[@]}"

printf 'Starting Airflow'
for _ in $(seq 60); do
  curl -sf -o /dev/null http://127.0.0.1:8080/ && break
  printf '.'
  sleep 2
done
echo

for u in "${units[@]}"; do
  printf '  %-24s %s\n' "$u" "$(systemctl --user is-active "$u")"
done

ip=$(hostname -I | awk '{print $1}')
pass=$(python3 -c 'import json; print(json.load(open("airflow/home/simple_auth_manager_passwords.json.generated"))["admin"])' 2>/dev/null || echo "see airflow/home/simple_auth_manager_passwords.json.generated")

echo
echo "Airflow:  http://$ip:8080"
echo "Login:    admin / $pass"
echo "Stop:     systemctl --user stop ${units[*]}"
