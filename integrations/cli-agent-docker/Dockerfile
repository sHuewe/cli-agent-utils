FROM python:3.13-slim

# Temporary source pin until a PyPI release contains --web-ui-port (PR #353).
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[web] @ git+https://github.com/sHuewe/cli-agent.git@82803b742af424a70e98fa482b443e4dc781483c"
RUN apt-get update \
    && apt-get install -y --no-install-recommends git socat ca-certificates \
    && python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}" \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --create-home agent \
    && install -d -o root -g root -m 0755 /etc/cli-agent \
    && install -d -o agent -g agent -m 0755 /workspace

COPY --chown=0:0 admin_config.toml /etc/cli-agent/admin_config.toml
COPY --chown=0:0 entrypoint.sh /usr/local/bin/start-cli-agent
COPY --chown=0:0 wait-for-audit.py /usr/local/bin/wait-for-audit.py
RUN chmod 0644 /etc/cli-agent/admin_config.toml \
    && chmod 0755 /usr/local/bin/start-cli-agent

ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER agent
WORKDIR /workspace
ENTRYPOINT ["/usr/local/bin/start-cli-agent"]
