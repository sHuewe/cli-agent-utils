from pathlib import Path
import runpy
import tomllib

import pytest
import yaml

DEMO = Path(__file__).resolve().parents[1] / "integrations/cli-agent-a2a/compose-demo"
render = runpy.run_path(str(DEMO / "render-config.py"))["render"]


def load_toml(name):
    return tomllib.loads((DEMO / name).read_text(encoding="utf-8"))


def test_separate_bridge_networks_and_credentials():
    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert set(services) == {"cert-init", "catalog-agent", "support-agent", "orchestrator"}
    assert services["cert-init"]["network_mode"] == "none"
    caller = services["orchestrator"]
    assert caller["ports"] == ["127.0.0.1:8765:8766"]
    assert set(caller["networks"]) == {"catalog-net", "support-net"}
    assert "network_mode" not in caller
    assert "caller-credentials:/run/a2a:ro" in caller["volumes"]
    assert "./workspaces/orchestrator:/workspace:ro" in caller["volumes"]
    for specialist in ("catalog", "support"):
        server = services[specialist + "-agent"]
        assert server["networks"] == [specialist + "-net"]
        assert "network_mode" not in server and "ports" not in server
        assert server["depends_on"]["cert-init"]["condition"] == "service_completed_successfully"
        assert caller["depends_on"][specialist + "-agent"]["condition"] == "service_healthy"
        assert specialist + "-tls:/run/a2a:ro" in server["volumes"]
        assert "./workspaces/" + specialist + ":/workspace:ro" in server["volumes"]
        assert not any("caller-credentials" in mount for mount in server["volumes"])
        assert not any(specialist + "-tls" in mount for mount in caller["volumes"])
    assert all(network["driver"] == "bridge" for network in compose["networks"].values())
    assert "docker.sock" not in str(compose)
    assert "sandbox-executor" not in services


def test_published_core_requirement_matches_other_demo_and_defaults():
    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    requirement = compose["x-agent"]["build"]["args"]["CLI_AGENT_REQUIREMENT"]
    standalone_requirement, = (
        DEMO.parents[1] / "cli-agent-standalone/requirements.txt"
    ).read_text(encoding="utf-8").splitlines()
    uv_config = tomllib.loads(
        (DEMO.parents[1] / "cli-agent-uv/pyproject.toml").read_text(encoding="utf-8")
    )
    assert uv_config["project"]["dependencies"] == [standalone_requirement]
    package, version = standalone_requirement.rsplit("==", 1)
    assert package == "shuewe-cli-agent[web]"
    expected = f"shuewe-cli-agent[web,a2a]=={version}"
    assert requirement == "${CLI_AGENT_REQUIREMENT:-" + expected + "}"
    assert f'ARG CLI_AGENT_REQUIREMENT="{expected}"' in (
        DEMO / "Dockerfile"
    ).read_text(encoding="utf-8")
    assert f"# CLI_AGENT_REQUIREMENT={expected}" in (
        DEMO / ".env.example"
    ).read_text(encoding="utf-8")


def test_policy_card_urls_and_distinct_domains():
    policy = load_toml("admin-caller.toml")
    assert policy["network"]["a2a_allowed_hosts"] == ["catalog-agent", "support-agent"]
    assert policy["sandbox"]["enabled"] is False
    specialist = load_toml("admin-specialist.toml")
    assert specialist["network"]["a2a_allowed_hosts"] == []
    assert specialist["sandbox"]["enabled"] is False
    config = tomllib.loads(render((DEMO / "caller.toml").read_text(encoding="utf-8"), "model"))
    assert [a["name"] for a in config["a2a_agents"]] == ["catalog", "support"]
    assert len(policy["a2a"]["credentials"]) == 2
    for entry, credential, trust in zip(config["a2a_agents"], policy["a2a"]["credentials"],
                                        policy["network"]["tls_trust"]):
        host = entry["name"] + "-agent"
        assert credential["name"] == entry["name"]
        assert entry["card_url"] == f"https://{host}:8443/.well-known/agent-card.json"
        assert credential["url"] == f"https://{host}:8443/a2a"
        assert credential["from_env"]["authentication"]["bearer"] == entry["name"].upper() + "_A2A_TOKEN"
        assert trust == {"host": host, "ca_file": "/run/a2a/ca.pem", "include_default_cas": False}
        assert load_toml(f"cards/{entry['name']}.toml")["skills"]
    assert (DEMO / "workspaces/catalog/catalog.md").is_file()
    assert (DEMO / "workspaces/support/support-policy.md").is_file()
    assert not list((DEMO / "workspaces/orchestrator").glob("*.md"))
    for role in ("catalog", "support"):
        assert load_toml(f"workspaces/{role}/.cli-agent/project.toml")["agent"]["system_prompt"] == "system.md"
    caller_workspace = DEMO / "workspaces/orchestrator"
    assert caller_workspace.is_dir()
    assert not (caller_workspace / ".cli-agent/project.toml").exists()
    assert not (caller_workspace / ".cli-agent/system.md").exists()
    assert not config.get("agent", {}).get("system_prompt")


def test_model_name_rendering_is_literal():
    template = (DEMO / "caller.toml").read_text(encoding="utf-8")
    name = 'provider/model" # literal'
    assert tomllib.loads(render(template, name))["model"]["model"] == name
    with pytest.raises(ValueError):
        render(template, "model\n[network]")
