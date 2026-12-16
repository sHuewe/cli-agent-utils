#!/bin/bash
set -euo pipefail
umask 077

role=${1:?Specify orchestrator, catalog or support}
runtime_config=$(mktemp /tmp/a2a-config.XXXXXXXX)
case "$role" in
    catalog|support)
        python /opt/demo/render-config.py /opt/demo/specialist.toml "$runtime_config"
        exec cli-agent-a2a-server \
            --config "$runtime_config" --workspace /workspace \
            --card /etc/cli-agent/card.toml --with-os-read \
            --approve-tool os__read_file --approve-tool os__list_files \
            --host 0.0.0.0 --port 8443 \
            --public-url "https://$role-agent:8443/a2a" \
            --tls-cert /run/a2a/server.crt --tls-key /run/a2a/server.key \
            --token-file /run/a2a/token.txt
        ;;
    orchestrator)
        python /opt/demo/render-config.py /opt/demo/caller.toml "$runtime_config"
        export CATALOG_A2A_TOKEN="$(cat /run/a2a/catalog-agent.token)"
        export SUPPORT_A2A_TOKEN="$(cat /run/a2a/support-agent.token)"
        ;;
    *)
        echo "Unknown demo role" >&2
        exit 2
        ;;
esac

agent_pid=
relay_pid=
cleanup() {
    if [[ -n "$agent_pid" ]]; then kill "$agent_pid" 2>/dev/null || true; fi
    if [[ -n "$relay_pid" ]]; then kill "$relay_pid" 2>/dev/null || true; fi
    if [[ -n "$agent_pid" ]]; then wait "$agent_pid" 2>/dev/null || true; fi
    if [[ -n "$relay_pid" ]]; then wait "$relay_pid" 2>/dev/null || true; fi
    rm -f -- "$runtime_config"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# Relay only the native UI on the host's loopback; preserve Host and Origin.
# No model or A2A credential is passed to the relay.
env -u OPENROUTER_API_KEY -u CATALOG_A2A_TOKEN -u SUPPORT_A2A_TOKEN \
    socat TCP-LISTEN:8766,bind=0.0.0.0,reuseaddr,fork TCP:127.0.0.1:8765 &
relay_pid=$!
cli-agent --config "$runtime_config" --workspace /workspace \
    --with-web-ui --web-ui-port 8765 &
agent_pid=$!
wait -n "$agent_pid" "$relay_pid"
