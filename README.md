# Juno-foundy-shim

A small **loopback OpenAI-compatible HTTP shim** that lets an in-pod AI agent
(Codex, Claude Code, Gemini CLI, Goose, OpenCode, …) talk to an **Azure Foundry
_agent_** (a managed `model + instructions + tools` resource) instead of a bare
model deployment.

It accepts standard `/v1/responses` (and optional `/v1/chat/completions`) calls
on `127.0.0.1` and translates them into a Foundry **`agent_reference`** call via
the project endpoint, holding and refreshing the Entra token so the client only
needs a static loopback key.

> Config (endpoints, agent names, keys) lives in a git-ignored `.env` file, so
> this repo can be published publicly. See [`.env.example`](.env.example).

## Why a shim?

A Foundry agent is not "a model with a system prompt"; it is addressed through
the **project endpoint** plus an `agent_reference` body extension that vanilla
OpenAI clients cannot express. The shim is pure translation and adds **no**
execution surface of its own.

## Layout

| Path | Purpose |
| --- | --- |
| [src/foundry_shim/config.py](src/foundry_shim/config.py) | Env-var configuration + inbound key auth |
| [src/foundry_shim/foundry.py](src/foundry_shim/foundry.py) | Foundry client; injects `agent_reference`, maps `model` → agent |
| [src/foundry_shim/app.py](src/foundry_shim/app.py) | FastAPI app: `/v1/responses`, `/v1/chat/completions`, `/healthz` |
| [src/foundry_shim/server.py](src/foundry_shim/server.py) | `foundry-shim` console entry point (uvicorn) |
| [deploy/start-notebook.d/10-foundry-shim.sh](deploy/start-notebook.d/10-foundry-shim.sh) | Auto-start hook for the single-user pod |
| [Dockerfile](Dockerfile) | Installs the shim into the Nebari image's `default` env |

## Configuration

All settings come from environment variables (a local `.env` for dev; Nebari
`extraEnv` + `secretKeyRef` in production).

| Variable | Required | Description |
| --- | --- | --- |
| `FOUNDRY_PROJECT_ENDPOINT` | yes | `https://<res>.services.ai.azure.com/api/projects/<proj>` |
| `FOUNDRY_AGENT_NAME` | one of these | Pinned agent name |
| `FOUNDRY_AGENT_MAP` | one of these | JSON map of incoming `model` → agent name |
| `SHIM_BIND` | no (`127.0.0.1:8080`) | Loopback bind address — keep on `127.0.0.1` |
| `SHIM_API_KEY` | yes* | Static bearer key the client must present |
| `SHIM_TRUST_LOOPBACK` | yes* | `true` to accept unauthenticated loopback instead of a key |
| `FOUNDRY_TOKEN_SCOPE` | no | Entra scope (default `https://ai.azure.com/.default`) |
| `FOUNDRY_API_VERSION` | no | Pin the Foundry/OpenAI API version if needed |
| `SHIM_ENABLE_CHAT_COMPLETIONS` | no (`true`) | Expose `/v1/chat/completions` too |
| `SHIM_LOG_LEVEL` | no (`INFO`) | Log level |

\* Set either `SHIM_API_KEY` (recommended) or `SHIM_TRUST_LOOPBACK=true`.

## Run locally

```powershell
python -m pip install -e ".[dev]"
Copy-Item .env.example .env   # then edit .env
foundry-shim
```

Health check: `curl http://127.0.0.1:8080/healthz`

Tests (no Azure access required — the Foundry client is mocked):

```powershell
python -m pytest -q
```

## Build the image

The Dockerfile layers onto a Nebari single-user base and installs into
`/opt/conda/envs/default`:

```powershell
docker build -t myreg/foundry-shim:latest .
```

Pull source straight from the public repo instead of a local checkout:

```powershell
docker build -t myreg/foundry-shim:latest `
  --build-arg PIP_SOURCE="git+https://github.com/Juno/Juno-foundy-shim.git" .
```

Then point `default_images.jupyterlab` at the image and inject config via
`jupyterhub.overrides.singleuser.extraEnv` (+ `secretKeyRef` for `SHIM_API_KEY`
and any Azure credentials). The start hook launches the shim with the pod.

## Wire a client (Codex example)

```toml
model_provider = "foundry-agent"
model          = "my-agent"            # mapped to agent_reference.name
[model_providers.foundry-agent]
base_url = "http://127.0.0.1:8080/v1"
wire_api = "responses"
env_key  = "FOUNDRY_SHIM_KEY"          # must equal SHIM_API_KEY
```

Any runtime works as long as it supports a custom OpenAI `base_url`, the
Responses (or Chat) wire protocol, and a bearer key header.

## Design notes

- **Loopback only.** Binds to `127.0.0.1`; never exposed off-pod.
- **Shim owns the token.** `DefaultAzureCredential` (workload identity preferred)
  mints and refreshes the Entra token; the client sends a static key.
- **No new execution surface.** The shim only translates. If "no-execute" is a
  requirement, do **not** attach `code_interpreter` (or other code-running tools)
  to the Foundry agent definition.
- **Preview churn.** `agent_reference` is an Azure preview extension; pin SDK
  versions and re-verify on upgrades.

### Verify before production

- Confirm the `agent_reference` body shape is accepted by the **target Foundry
  API version** (capture a working `responses.create(...)` first).
- Confirm `DefaultAzureCredential` can mint `https://ai.azure.com/.default` in the
  pod (workload/managed identity).
- Decide stateless vs conversation-backed responses (v1 here is stateless).