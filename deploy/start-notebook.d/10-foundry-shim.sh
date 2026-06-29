#!/usr/bin/env bash
# Start the Foundry Agent Shim with the single-user pod.
#
# Jupyter's start-notebook hook runs every executable in this directory before
# launching the server. We background the shim (loopback only) and wait briefly
# for /healthz so misconfiguration shows up in the pod logs immediately.
set -euo pipefail

# Load config from a .env if present so the shim AND child processes (e.g. the
# Codex/ACP persona) inherit the same vars. Nebari extraEnv still wins because
# we only export keys not already set. Override location with SHIM_ENV_FILE.
ENV_FILE="${SHIM_ENV_FILE:-${HOME}/.env}"
if [[ -f "${ENV_FILE}" ]]; then
  echo "[foundry-shim] loading env from ${ENV_FILE}" >&2
  while IFS= read -r line; do
    line="${line%%$'\r'}"
    [[ -z "${line}" || "${line}" == \#* || "${line}" != *=* ]] && continue
    key="${line%%=*}"; val="${line#*=}"
    key="${key// /}"; val="${val%\"}"; val="${val#\"}"; val="${val%\'}"; val="${val#\'}"
    [[ -n "${key}" && -z "${!key:-}" ]] && export "${key}=${val}"
  done < "${ENV_FILE}"
fi

# Always refresh config templates from the image into the user's home, so a
# rebuilt image's settings take effect on the next spawn instead of being
# shadowed by stale copies on persistent NFS. Overwrites unconditionally.
sync_template() {
  local src="$1" dst="$2"
  [[ -f "${src}" ]] || return 0
  mkdir -p "$(dirname "${dst}")"
  cp -f "${src}" "${dst}"
  echo "[foundry-shim] synced ${dst} from image" >&2
}
sync_template /opt/jupyter-ai/codex_config.toml "${HOME}/.codex/config.toml"
sync_template /opt/jupyter-ai/mcp_settings.json "${HOME}/.jupyter/mcp_settings.json"

DEFAULT_ENV="${FOUNDRY_SHIM_ENV:-/opt/conda/envs/default}"
BIND="${SHIM_BIND:-127.0.0.1:8080}"
HEALTH_URL="http://${BIND}/healthz"
LOG_FILE="${FOUNDRY_SHIM_LOG:-/tmp/foundry-shim.log}"

if [[ -z "${FOUNDRY_PROJECT_ENDPOINT:-}" ]]; then
  echo "[foundry-shim] FOUNDRY_PROJECT_ENDPOINT not set; skipping shim startup." >&2
  exit 0
fi

echo "[foundry-shim] launching on ${BIND} (logs: ${LOG_FILE})" >&2
# Ignore ~/.local user-site packages so openai/httpx/azure-ai-projects all
# resolve from the image env. A stale user-site 'openai' shadowing the image
# breaks AIProjectClient.get_openai_client() (the OpenAI client's base_url ends
# up unset -> "Request URL is missing an http(s):// protocol").
PYTHONNOUSERSITE=1 nohup "${DEFAULT_ENV}/bin/foundry-shim" >>"${LOG_FILE}" 2>&1 &

# Best-effort readiness probe; do not block pod startup if it is slow.
for _ in $(seq 1 15); do
  if curl -fsS "${HEALTH_URL}" >/dev/null 2>&1; then
    echo "[foundry-shim] healthy at ${HEALTH_URL}" >&2
    break
  fi
  sleep 1
done
