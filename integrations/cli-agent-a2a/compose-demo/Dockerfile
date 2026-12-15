FROM alpine:3.22 AS cert-init
RUN apk add --no-cache openssl
COPY generate-certs.sh /usr/local/bin/generate-certs
RUN sed -i 's/\r$//' /usr/local/bin/generate-certs \
    && chmod 0755 /usr/local/bin/generate-certs \
    && /bin/sh -n /usr/local/bin/generate-certs
ENTRYPOINT ["/usr/local/bin/generate-certs"]

FROM python:3.13-slim AS agent
ARG CORE_REF=df14e1565950acb0f7821f2e447d14fb6cc5789a
# The A2A client is not yet in the published release. Pin the reviewed source
# snapshot; a later commit/tag can be selected explicitly for development.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git socat ca-certificates \
    && python -m pip install --no-cache-dir "shuewe-cli-agent[web,a2a] @ git+https://github.com/sHuewe/cli-agent.git@${CORE_REF}" \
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
