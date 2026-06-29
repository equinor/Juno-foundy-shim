# syntax=docker/dockerfile:1.6
#
# Combined Nebari JupyterLab image — Jupyter AI 3.x + Codex ACP persona + MCP
# tools, PLUS the Foundry Agent Shim (auto-started in-pod helper).
#
# Architecture:
#   Jupyter AI 3.x (orchestrator, in the image's `default` conda env)
#     |-- ACP agent persona ........... the "brain" that drives the chat
#     +-- MCP tool servers:
#          |-- jupyter-server-mcp ...... local: edit notebooks/files, run cells
#          +-- Foundry MCP Server ...... remote/cloud: Foundry KBs + agents
#   Foundry Agent Shim .................. local helper, auto-started loopback :8080
#
# Build (BuildKit required) from the REPO ROOT (installs the shim from the
# local source tree):
#   DOCKER_BUILDKIT=1 docker build -t <registry>/juno-lab:latest .
#
# Or push to ACR (server-side build) from the repo root:
#   az acr build --registry junoreg --image juno-lab:2026.6.29.1 .
#
# Install the shim straight from git instead of the local tree:
#   az acr build --registry junoreg --image juno-lab:2026.6.29.1 \
#     --build-arg PIP_SOURCE="git+https://github.com/equinor/Juno-foundy-shim.git" .
#
FROM quay.io/nebari/nebari-jupyterlab:2025.10.1

USER root
ARG NB_USER=1000

# ---------------------------------------------------------------------------
# 0) Build-time guards
# ---------------------------------------------------------------------------
# The Nebari base env guards pip with require-virtualenv; relax it for the build.
ENV PIP_REQUIRE_VIRTUALENV=false

# The conda env the Jupyter SERVER (and Jupyter AI + the shim) runs in.
ARG SERVER_ENV=default
ENV SERVER_PY=/opt/conda/envs/${SERVER_ENV}/bin/python

# ---------------------------------------------------------------------------
# 1) Jupyter AI 3.x orchestrator + local MCP notebook/file tools
# ---------------------------------------------------------------------------
RUN ${SERVER_PY} -m pip install --no-cache-dir \
        "jupyter-ai>=3,<4" \
        "jupyter-server-mcp"

# ---------------------------------------------------------------------------
# 2) ACP agent (the persona "brain") + Node.js for its adapter
# ---------------------------------------------------------------------------
RUN conda install -n ${SERVER_ENV} -y nodejs && conda clean -afy
RUN /opt/conda/envs/${SERVER_ENV}/bin/npm install -g \
        @openai/codex \
        @agentclientprotocol/codex-acp

# ---------------------------------------------------------------------------
# 3) Default MCP + Codex config templates
# ---------------------------------------------------------------------------
COPY mcp_settings.json /opt/jupyter-ai/mcp_settings.json
COPY .codex/config.toml /opt/jupyter-ai/codex_config.toml

# ---------------------------------------------------------------------------
# 4) Foundry Agent Shim — install into the `default` env from local source
# ---------------------------------------------------------------------------
ARG PIP_SOURCE=.
WORKDIR /opt/foundry-shim
COPY pyproject.toml README.md ./
COPY src ./src
RUN ${SERVER_PY} -m pip install --no-cache-dir "${PIP_SOURCE}"

# Auto-start hook: Nebari/Jupyter runs every executable in start-notebook.d.
COPY deploy/start-notebook.d/10-foundry-shim.sh /usr/local/bin/start-notebook.d/10-foundry-shim.sh
RUN chmod +x /usr/local/bin/start-notebook.d/10-foundry-shim.sh

# ---------------------------------------------------------------------------
# 5) Build-time sanity check (fails the build early if the env is wrong)
# ---------------------------------------------------------------------------
RUN ${SERVER_PY} -c "import jupyter_ai; print('jupyter_ai', jupyter_ai.__version__)" \
 && /opt/conda/envs/${SERVER_ENV}/bin/codex --version

# ---------------------------------------------------------------------------
# Drop back to the unprivileged user Nebari expects
# ---------------------------------------------------------------------------
ENV PIP_REQUIRE_VIRTUALENV=true
USER ${NB_USER:-jovyan}
