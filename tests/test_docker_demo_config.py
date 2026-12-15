from pathlib import Path
import runpy
import tomllib

import pytest

DEMO = Path(__file__).resolve().parents[1] / "integrations/cli-agent-docker"
render = runpy.run_path(str(DEMO / "render-config.py"))["render_config"]


def test_model_environment_values_render_into_config():
    template = (DEMO / "config.toml").read_text(encoding="utf-8")
    config = tomllib.loads(render(template, "provider/custom-model", "https://example.org/v1"))
    assert config["model"]["model"] == "provider/custom-model"
    assert config["model"]["base_url"] == "https://example.org/v1"
    assert config["model"]["api_key_env"] == "OPENROUTER_API_KEY"
    assert config["mcp_servers"][0]["url"] == "https://demo-mcp:8001/mcp"


def test_model_environment_values_are_not_reinterpreted_as_toml():
    template = (DEMO / "config.toml").read_text(encoding="utf-8")
    name = 'model" # comment \\ literal ${MODEL_URL}'
    config = tomllib.loads(render(template, name, "https://openrouter.ai/api/v1"))
    assert config["model"]["model"] == name


@pytest.mark.parametrize("name,url", [
    ("", "https://example.org/v1"),
    ("model", ""),
    ("model\n[network]", "https://example.org/v1"),
])
def test_invalid_environment_values_are_rejected(name, url):
    template = (DEMO / "config.toml").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        render(template, name, url)


def test_missing_placeholder_is_rejected():
    with pytest.raises(ValueError, match="placeholder"):
        render('[model]\nmodel = "fixed"\nbase_url = "${MODEL_URL}"\n',
               "model", "https://example.org/v1")


def test_demo_tls_network_and_admin_policy():
    import yaml

    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    agent = services["cli-agent"]
    mcp = services["demo-mcp"]
    collector = services["audit-collector"]
    init = services["cert-init"]
    assert "network_mode" not in agent and "network_mode" not in mcp
    assert agent["ports"] == ["127.0.0.1:8765:8766"]
    assert "ports" not in mcp and "ports" not in collector
    assert init["network_mode"] == "none"
    assert "mcp-server-tls:/mcp" in init["volumes"]
    assert "mcp-server-tls:/certs:ro" in mcp["volumes"]
    assert "audit-server-tls:/certs:ro" in collector["volumes"]
    assert not any(isinstance(v, str) and "server-tls:" in v for v in agent["volumes"])
    assert "audit-ca:/etc/cli-agent/certs:ro" in agent["volumes"]
    assert "audit-ca:/ca:ro" in mcp["volumes"]
    assert mcp["depends_on"]["cert-init"]["condition"] == "service_completed_successfully"
    assert agent["depends_on"]["demo-mcp"]["condition"] == "service_healthy"

    policy = tomllib.loads((DEMO / "admin_config.toml").read_text(encoding="utf-8"))
    assert policy["network"]["mcp_allowed_hosts"] == ["demo-mcp"]
    assert policy["network"]["tls_trust"] == [{
        "host": "demo-mcp",
        "ca_file": "/etc/cli-agent/certs/demo-ca.pem",
        "include_default_cas": False,
    }]
    assert policy["security_audit"]["remote"]["ca_file"] == "/etc/cli-agent/certs/demo-ca.pem"


def test_repository_skills_read_only_mount_and_network_mapping():
    import yaml

    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    agent = compose["services"]["cli-agent"]
    config = tomllib.loads(render((DEMO / "config.toml").read_text(encoding="utf-8"),
                                  "model", "https://openrouter.ai/api/v1"))
    assert config["skills"]["enabled"] is True
    assert config["skills"]["paths"] == ["/opt/cli-agent-utils/skills"]
    mount = next(v for v in agent["volumes"] if isinstance(v, dict)
                 and v["target"] == config["skills"]["paths"][0])
    assert mount["type"] == "bind" and mount["read_only"] is True
    assert mount["bind"]["create_host_path"] is False
    assert (DEMO / mount["source"] / "table-tennis" / "SKILL.md").is_file()
    ordinary = tomllib.loads((DEMO / "admin_config.toml").read_text(encoding="utf-8"))
    assert not ordinary.get("sandbox", {}).get("enabled", False)
    policy = tomllib.loads((DEMO / "admin_config.sandbox.toml").read_text(encoding="utf-8"))["sandbox"]
    assert policy["skills"]["table-tennis"] == "python"
    assert policy["runtimes"]["python"]["profile"] == "python"
    assert policy["code_interpreter"] == "python"
    assert policy["network_enabled_skills"] == ["table-tennis"]
    overlay = yaml.safe_load((DEMO / "compose.sandbox.yaml").read_text(encoding="utf-8"))
    executor = overlay["services"]["sandbox-executor"]
    assert all("/opt/cli-agent-utils/skills" not in str(v) for v in executor["volumes"])
