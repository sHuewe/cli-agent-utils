"""Static contracts for the two independent cross-framework A2A demos."""
from pathlib import Path
import runpy
import tomllib

import pytest
import yaml

DEMO = Path(__file__).resolve().parents[1] / "integrations/pydantic-ai-a2a"
render = runpy.run_path(str(DEMO / "render-config.py"))["render"]


@pytest.mark.parametrize(("direction", "specialist", "caller"), [
    ("cli-to-pydantic", "pydantic-specialist", "cli-caller"),
    ("pydantic-to-cli", "cli-specialist", "pydantic-caller"),
])
def test_isolated_compose_project(direction, specialist, caller):
    compose = yaml.safe_load((DEMO / direction / "compose.yaml").read_text())
    services = compose["services"]
    assert set(services) == {"cert-init", specialist, caller}
    assert services["cert-init"]["network_mode"] == "none"
    assert services["cert-init"]["environment"]["TLS_HOST"] == specialist
    assert services[specialist]["depends_on"]["cert-init"]["condition"] == "service_completed_successfully"
    assert services[caller]["depends_on"][specialist]["condition"] == "service_healthy"
    for service in (specialist, caller):
        config = services[service]
        assert config["networks"] == ["a2a"] and config["read_only"]
        assert "ports" not in config and "network_mode" not in config
        assert "docker.sock" not in str(config)
    assert "server-credentials:/run/server:ro" in services[specialist]["volumes"]
    assert "caller-credentials:/run/caller:ro" in services[caller]["volumes"]
    assert not any("server-credentials" in mount for mount in services[caller]["volumes"])
    assert not any("caller-credentials" in mount for mount in services[specialist]["volumes"])
    assert compose["networks"]["a2a"]["driver"] == "bridge"
    assert "**/.env" in (DEMO / ".dockerignore").read_text()


def test_caller_config_and_credential_binding():
    policy = tomllib.loads((DEMO / "config/admin-caller.toml").read_text())
    peer = tomllib.loads(render((DEMO / "config/cli-caller.toml").read_text(), 'model/"demo"'))
    credential, = policy["a2a"]["credentials"]
    assert credential["name"] == peer["a2a_agents"][0]["name"] == "support"
    assert credential["url"] == "https://pydantic-specialist:8443/"
    assert peer["a2a_agents"][0]["card_url"] == credential["url"] + ".well-known/agent-card.json"
    assert credential["from_env"]["authentication"]["bearer"] == "SUPPORT_A2A_TOKEN"
    assert policy["network"]["a2a_allowed_hosts"] == ["pydantic-specialist"]
    trust, = policy["network"]["tls_trust"]
    assert trust == {"host": "pydantic-specialist", "ca_file": "/run/caller/ca.pem",
                     "include_default_cas": False}
    assert not policy["sandbox"]["enabled"]
    assert peer["model"]["model"] == 'model/"demo"'
    with pytest.raises(ValueError):
        render((DEMO / "config/cli-caller.toml").read_text(), "bad\nmodel")
