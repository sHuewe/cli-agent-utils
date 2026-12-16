#!/bin/bash
set -euo pipefail

agent_pid=
forwarder_pid=
runtime_config=
cleanup() {
    if [[ -n "$agent_pid" ]]; then kill "$agent_pid" 2>/dev/null || true; fi
    if [[ -n "$forwarder_pid" ]]; then kill "$forwarder_pid" 2>/dev/null || true; fi
    if [[ -n "$agent_pid" ]]; then wait "$agent_pid" 2>/dev/null || true; fi
    if [[ -n "$forwarder_pid" ]]; then wait "$forwarder_pid" 2>/dev/null || true; fi
    if [[ -n "$runtime_config" ]]; then rm -f -- "$runtime_config"; fi
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# Keep the mounted template read-only. Render a private per-process config.
runtime_config=$(mktemp /tmp/cli-agent-config.XXXXXXXX)
python /usr/local/bin/render-config.py /etc/cli-agent/config.toml "$runtime_config"

# Give the collector time to start before the first audited MCP connection.
# The probe verifies TLS and sends an empty OTLP request, not an audit event.
# Unavailability is non-fatal: the actual exporter is best effort.
python /usr/local/bin/wait-for-audit.py

# Run the official API service with a private file-based token handoff.
if [[ "${CLI_AGENT_DEMO_MODE:-web}" == api ]]; then
    python /usr/local/bin/start-api.py --config "$runtime_config" --workspace /workspace --port 8765 "$@" &
    agent_pid=$!
    wait "$agent_pid"
    exit
fi

# Preserve the original Host and Origin by forwarding raw TCP, not HTTP.
# The browser and the agent must use the same port (8765).
# Do not pass the model credential to socat.
env -u OPENROUTER_API_KEY socat TCP-LISTEN:8766,bind=0.0.0.0,reuseaddr,fork TCP:127.0.0.1:8765 &
forwarder_pid=$!

cli-agent --config "$runtime_config" --workspace /workspace \
    --with-web-ui --web-ui-port 8765 "$@" &
agent_pid=$!

# Stop the container if either essential process exits.
wait -n "$agent_pid" "$forwarder_pid"
