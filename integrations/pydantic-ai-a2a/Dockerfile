ARG A2A_BASE_IMAGE_PREFIX=docker.io/library
FROM ${A2A_BASE_IMAGE_PREFIX}/alpine:3.22 AS cert-init
RUN apk add --no-cache openssl
COPY certs.sh /usr/local/bin/demo-certs
RUN sed -i 's/\r$//' /usr/local/bin/demo-certs && chmod 0755 /usr/local/bin/demo-certs
ENTRYPOINT ["/usr/local/bin/demo-certs"]

FROM ${A2A_BASE_IMAGE_PREFIX}/python:3.13-slim AS cli
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[a2a] @ git+https://github.com/sHuewe/cli-agent.git@f762b98b8f7f88579922c04a113e0ba431066586"
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}" \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 10001 agent && useradd -u 10001 -g 10001 -m agent \
    && mkdir -p /opt/demo /etc/cli-agent /workspace \
    && chown -R 10001:10001 /workspace
COPY config/ /opt/demo/config/
COPY render-config.py healthcheck.py run-cli-caller.py check-transport.py /opt/demo/
ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER 10001
WORKDIR /workspace

FROM ${A2A_BASE_IMAGE_PREFIX}/python:3.13-slim AS pydantic
# Pin the inspected FastA2A implementation: A2A 1.0 JSON-RPC is required.
COPY requirements-pydantic.txt /tmp/requirements-pydantic.txt
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && python -m pip install --no-cache-dir -r /tmp/requirements-pydantic.txt \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 10001 agent && useradd -u 10001 -g 10001 -m agent
COPY pydantic_caller.py pydantic_server.py healthcheck.py check-transport.py /opt/demo/
ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER 10001
WORKDIR /opt/demo
