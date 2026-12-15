FROM docker:28-cli AS docker-cli
FROM python:3.13-slim
ARG CLI_AGENT_REQUIREMENT="shuewe-cli-agent[web] @ https://github.com/sHuewe/cli-agent/archive/23ebe007e7e215b4b8622522e6fa62b66f08d2fe.tar.gz"
COPY --from=docker-cli /usr/local/bin/docker /usr/bin/docker
RUN python -m pip install --no-cache-dir "${CLI_AGENT_REQUIREMENT}"
WORKDIR /app
COPY server.py healthcheck.py /app/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Rootful Docker socket access is privileged. Only this experimental
# service has the socket. Job containers use the Core's non-root isolation.
CMD ["python", "/app/server.py"]
