ARG A2A_BASE_IMAGE_PREFIX=docker.io/library
FROM ${A2A_BASE_IMAGE_PREFIX}/alpine:3.22 AS cert-init
RUN apk add --no-cache openssl
COPY generate-certs.sh /usr/local/bin/generate-certs
RUN sed -i 's/\r$//' /usr/local/bin/generate-certs \
    && chmod 0755 /usr/local/bin/generate-certs \
    && /bin/sh -n /usr/local/bin/generate-certs
ENTRYPOINT ["/usr/local/bin/generate-certs"]

FROM ${A2A_BASE_IMAGE_PREFIX}/python:3.13-slim AS agent
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[web,a2a]==1.1.0rc7"
# Both native A2A endpoints and the Web UI are in the published release.
RUN apt-get update \
    && apt-get install -y --no-install-recommends socat ca-certificates \
    && python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}" \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 agent \
    && useradd --uid 10001 --gid 10001 --create-home agent \
    && install -d -o root -g root -m 0755 /etc/cli-agent /opt/demo \
    && install -d -o agent -g agent -m 0755 /workspace
COPY start.sh /opt/demo/start.sh
COPY render-config.py healthcheck.py check-transport.py /opt/demo/
COPY caller.toml specialist.toml /opt/demo/
RUN sed -i 's/\r$//' /opt/demo/start.sh \
    && chmod 0755 /opt/demo/start.sh \
    && /bin/bash -n /opt/demo/start.sh
ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER agent
WORKDIR /workspace
ENTRYPOINT ["/opt/demo/start.sh"]
