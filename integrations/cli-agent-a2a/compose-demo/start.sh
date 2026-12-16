#!/bin/bash
set -euo pipefail
umask 077

role=${1:?Specify orchestrator, agent-a, agent-b, agent-a-ui or agent-b-ui}
ui_args=()
case "$role" in
    agent-a|agent-b)
        runtime_config=$(mktemp /tmp/a2a-config.XXXXXXXX)
        python /opt/demo/render-config.py /opt/demo/specialist.toml "$runtime_config"
        exec cli-agent-a2a-server \
            --config "$runtime_config" --workspace /workspace \
            --card /etc/cli-agent/card.toml --with-os-read \
            --approve-tool os__read_file --approve-tool os__list_files \
            --host 0.0.0.0 --port 8443 \
            --public-url "https://$role:8443/a2a" \
            --tls-cert /run/a2a/server.crt --tls-key /run/a2a/server.key \
            --token-file /run/a2a/token.txt
        ;;
    agent-a-ui|agent-b-ui)
        runtime_config=$(mktemp /tmp/a2a-config.XXXXXXXX)
        python /opt/demo/render-config.py /opt/demo/specialist.toml "$runtime_config"
        # Same workspace tools and preapprovals as the corresponding A2A server.
        ui_args=(--with-os-read --approve-tool os__read_file --approve-tool os__list_files)
        if [[ "$role" == agent-a-ui ]]; then ui_port=8767; else ui_port=8768; fi
        ;;
    orchestrator)
        ui_port=8765
        # Private tmpfs; the transport smoke checks the actual runtime config.
        runtime_config=/home/agent/a2a-caller.toml
        python /opt/demo/render-config.py /opt/demo/caller.toml "$runtime_config"
        export AGENT_A_A2A_TOKEN="$(cat /run/a2a/agent-a.token)"
        export AGENT_B_A2A_TOKEN="$(cat /run/a2a/agent-b.token)"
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
env -u OPENROUTER_API_KEY -u AGENT_A_A2A_TOKEN -u AGENT_B_A2A_TOKEN \
    socat TCP-LISTEN:8766,bind=0.0.0.0,reuseaddr,fork "TCP:127.0.0.1:$ui_port" &
relay_pid=$!
cli-agent --config "$runtime_config" --workspace /workspace \
    --with-web-ui --web-ui-port "$ui_port" "${ui_args[@]}" &
agent_pid=$!
wait -n "$agent_pid" "$relay_pid"
