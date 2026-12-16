FROM alpine:3.22 AS cert-init
RUN apk add --no-cache openssl
COPY certs.sh /usr/local/bin/demo-certs
RUN sed -i 's/\r$//' /usr/local/bin/demo-certs && chmod 0755 /usr/local/bin/demo-certs
ENTRYPOINT ["/usr/local/bin/demo-certs"]

FROM python:3.13-slim AS cli
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[a2a] @ git+https://github.com/sHuewe/cli-agent.git@feature/a2a-task-polling"
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}" \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 10001 agent && useradd -u 10001 -g 10001 -m agent \
    && mkdir -p /opt/demo /etc/cli-agent /workspace \
    && chown -R 10001:10001 /workspace
COPY config/ /opt/demo/config/
COPY render-config.py healthcheck.py /opt/demo/
ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER 10001
WORKDIR /workspace

FROM python:3.13-slim AS pydantic
# Pin the inspected FastA2A implementation: A2A 1.0 JSON-RPC is required.
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && python -m pip install --no-cache-dir "pydantic-ai==2.81.0" \
      "fasta2a @ git+https://github.com/datalayer/fasta2a.git@69856eecdf7347dfbac0adf4f4324679a9eb7646" \
      "uvicorn==0.38.0" "httpx==0.28.1" \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 10001 agent && useradd -u 10001 -g 10001 -m agent
COPY pydantic-caller.py pydantic-server.py healthcheck.py /opt/demo/
ENV PYTHONUNBUFFERED=1 HOME=/home/agent
USER 10001
WORKDIR /opt/demo
