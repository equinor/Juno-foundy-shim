# Foundry Agent Shim — single-user image layer.
#
# Builds on a Nebari single-user base and installs the shim into the image's
# `default` conda env (where the Jupyter server / in-pod helpers run). Override
# BASE_IMAGE to match your Nebari version.
#
#   docker build -t myreg/foundry-shim:latest .
#
# Or install straight from the public GitHub repo without a local checkout:
#   docker build -t myreg/foundry-shim:latest \
#     --build-arg PIP_SOURCE="git+https://github.com/Juno/Juno-foundy-shim.git" .

ARG BASE_IMAGE=quay.io/nebari/nebari-jupyterlab:2024.11.1
FROM ${BASE_IMAGE}

# Path to the image's `default` conda env interpreter (Nebari server env).
ARG DEFAULT_ENV=/opt/conda/envs/default
# Default: install from the copied source tree ("."). Override to a git URL to
# pull straight from the public repo instead.
ARG PIP_SOURCE=.

# Nebari guards pip with require-virtualenv; relax it for this build step only.
ENV PIP_REQUIRE_VIRTUALENV=false

USER root
WORKDIR /opt/foundry-shim

# Copy source (ignored when PIP_SOURCE is a git URL, but harmless).
COPY pyproject.toml README.md ./
COPY src ./src

RUN "${DEFAULT_ENV}/bin/pip" install --no-cache-dir "${PIP_SOURCE}"

# Auto-start hook: Nebari/Jupyter runs every executable in /usr/local/bin/start-notebook.d
COPY deploy/start-notebook.d/10-foundry-shim.sh /usr/local/bin/start-notebook.d/10-foundry-shim.sh
RUN chmod +x /usr/local/bin/start-notebook.d/10-foundry-shim.sh

# Drop back to the unprivileged notebook user expected by the base image.
USER ${NB_UID:-1000}
