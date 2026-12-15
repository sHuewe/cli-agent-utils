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

    policy = tomllib.loads((DEMO / "admin_config.sandbox.toml").read_text(encoding="utf-8"))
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
    policy = tomllib.loads((DEMO / "admin_config.sandbox.toml").read_text(encoding="utf-8"))["sandbox"]
    assert policy["skills"]["table-tennis"] == "python"
    assert policy["runtimes"]["python"]["profile"] == "python"
    assert policy["code_interpreter"] == "python"
    assert policy["network_enabled_skills"] == ["table-tennis"]
    executor = compose["services"]["sandbox-executor"]
    assert all("/opt/cli-agent-utils/skills" not in str(v) for v in executor["volumes"])


def test_unified_compose_frontends_and_token_boundary():
    import yaml

    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    web, api, ui = (services[name] for name in ("cli-agent", "cli-agent-api", "assistant-ui"))
    assert not (DEMO / "compose.sandbox.yaml").exists()
    assert not (DEMO.parent / "assistant-ui-ag-ui" / "compose.yaml").exists()
    assert api["ports"] == ["127.0.0.1:3000:3000"]
    assert ui["network_mode"] == "service:cli-agent-api"
    assert "ports" not in ui and "networks" not in ui
    assert ui["depends_on"]["cli-agent-api"]["condition"] == "service_healthy"
    assert api["environment"]["CLI_AGENT_DEMO_MODE"] == "api"
    assert ui["environment"]["CLI_AGENT_API_TOKEN_FILE"] == "/run/cli-agent-api/token"
    assert "OPENROUTER_API_KEY" not in ui["environment"]
    assert "api-auth:/run/cli-agent-api:ro" in ui["volumes"]
    assert "api-auth:/run/cli-agent-api" in api["volumes"]
    assert "api-auth:/api-auth" in services["cert-init"]["volumes"]
    assert not any("api-auth:" in str(v) for v in web["volumes"])
    assert web["build"] == api["build"]
    assert web["build"]["args"]["CLI_AGENT_REQUIREMENT"] == services["sandbox-executor"]["build"]["args"]["CLI_AGENT_REQUIREMENT"]
    for agent in (web, api):
        assert agent["depends_on"]["sandbox-executor"]["condition"] == "service_healthy"
        assert agent["build"]["args"]["ADMIN_CONFIG_FILE"] == "admin_config.sandbox.toml"
        assert any(isinstance(v, dict) and v.get("target") == "/opt/cli-agent-utils/skills" and v["read_only"]
                   for v in agent["volumes"])
    workspace = lambda agent: next(v["source"] for v in agent["volumes"] if isinstance(v, dict) and v["target"] == "/workspace")
    assert workspace(web) != workspace(api)
    assert [name for name, service in services.items() if any("docker.sock" in str(v) for v in service.get("volumes", []))] == ["sandbox-executor"]
    assert compose["networks"]["sandbox-net"]["internal"] is True


def test_api_token_atomic_rotation(tmp_path):
    import os
    import stat

    publish = runpy.run_path(str(DEMO / "start-api.py"))["publish_token"]
    token = tmp_path / "token"
    publish("first", token)
    publish("second", token)
    assert token.read_text(encoding="ascii") == "second"
    if os.name == "posix":
        assert stat.S_IMODE(token.stat().st_mode) == 0o640
    assert list(tmp_path.iterdir()) == [token]
