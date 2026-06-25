#!/usr/bin/env bash
# Start the Foundry Agent Shim with the single-user pod.
#
# Jupyter's start-notebook hook runs every executable in this directory before
# launching the server. We background the shim (loopback only) and wait briefly
# for /healthz so misconfiguration shows up in the pod logs immediately.
set -euo pipefail

DEFAULT_ENV="${FOUNDRY_SHIM_ENV:-/opt/conda/envs/default}"
BIND="${SHIM_BIND:-127.0.0.1:8080}"
HEALTH_URL="http://${BIND}/healthz"
LOG_FILE="${FOUNDRY_SHIM_LOG:-/tmp/foundry-shim.log}"

if [[ -z "${FOUNDRY_PROJECT_ENDPOINT:-}" ]]; then
  echo "[foundry-shim] FOUNDRY_PROJECT_ENDPOINT not set; skipping shim startup." >&2
  exit 0
fi

echo "[foundry-shim] launching on ${BIND} (logs: ${LOG_FILE})" >&2
nohup "${DEFAULT_ENV}/bin/foundry-shim" >>"${LOG_FILE}" 2>&1 &

# Best-effort readiness probe; do not block pod startup if it is slow.
for _ in $(seq 1 15); do
  if curl -fsS "${HEALTH_URL}" >/dev/null 2>&1; then
    echo "[foundry-shim] healthy at ${HEALTH_URL}" >&2
    break
  fi
  sleep 1
done
