FROM python:3.13-slim

# Install the published, explicitly pinned PyPI distribution.
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[web]==1.1.0rc5"
RUN apt-get update \
    && apt-get install -y --no-install-recommends socat ca-certificates \
    && python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}" \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --create-home agent \
    && install -d -o root -g root -m 0755 /etc/cli-agent \
    && install -d -o agent -g agent -m 0755 /workspace

ARG ADMIN_CONFIG_FILE=admin_config.sandbox.toml
COPY --chown=0:0 ${ADMIN_CONFIG_FILE} /etc/cli-agent/admin_config.toml
COPY --chown=0:0 entrypoint.sh /usr/local/bin/start-cli-agent
COPY --chown=0:0 wait-for-audit.py /usr/local/bin/wait-for-audit.py
COPY --chown=0:0 render-config.py /usr/local/bin/render-config.py
COPY --chown=0:0 start-api.py /usr/local/bin/start-api.py
RUN chmod 0644 /etc/cli-agent/admin_config.toml \
    && sed -i 's/\r$//' /usr/local/bin/start-cli-agent \
    && chmod 0755 /usr/local/bin/start-cli-agent \
    && /bin/bash -n /usr/local/bin/start-cli-agent

ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER agent
WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/start-cli-agent"]
