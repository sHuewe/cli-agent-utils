from pathlib import Path
import runpy
import stat
import tempfile
import tomllib

import pytest
import yaml

DEMO = Path(__file__).resolve().parents[1] / "integrations/cli-agent-a2a/compose-demo"
renderer = runpy.run_path(str(DEMO / "render-config.py"))
render = renderer["render"]
validate_admin_bindings = renderer["validate_admin_bindings"]
render_admin = renderer["render_admin"]
write_admin = renderer["write_admin"]


def load_toml(name):
    return tomllib.loads((DEMO / name).read_text(encoding="utf-8"))


def test_separate_bridge_networks_and_credentials():
    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert set(services) == {"cert-init", "config-init", "agent-a", "agent-b", "orchestrator", "agent-a-ui", "agent-b-ui"}
    cert_init = services["cert-init"]
    assert cert_init["network_mode"] == "none"
    assert set(cert_init["volumes"]) == {
        "caller-credentials:/caller", "agent-a-tls:/agent-a", "agent-b-tls:/agent-b"
    }
    caller = services["orchestrator"]
    assert caller["ports"] == ["127.0.0.1:8765:8766"]
    assert set(caller["networks"]) == {"agent-a-net", "agent-b-net"}
    assert "network_mode" not in caller
    assert "caller-credentials:/run/a2a:ro" in caller["volumes"]
    assert "./workspaces/orchestrator:/workspace:ro" in caller["volumes"]
    init = services["config-init"]
    assert init["network_mode"] == "none"
    assert init["read_only"]
    assert init["cap_drop"] == ["ALL"]
    assert set(init["environment"]) == {"AGENT_A_NAME", "AGENT_B_NAME"}
    assert set(init["volumes"]) == {
        "caller-admin:/out", "./admin-caller.toml:/opt/demo/admin-caller.toml:ro"
    }
    assert caller["depends_on"]["config-init"]["condition"] == "service_completed_successfully"
    assert "caller-admin:/etc/cli-agent:ro" in caller["volumes"]
    assert caller["read_only"]
    assert caller["environment"]["AGENT_A_NAME"] == "${AGENT_A_NAME:-agent-a}"
    assert caller["environment"]["AGENT_B_NAME"] == "${AGENT_B_NAME:-agent-b}"
    for specialist in ("agent-a", "agent-b"):
        server = services[specialist]
        assert server["command"] == [specialist]
        assert "AGENT_A_NAME" not in server["environment"]
        assert "AGENT_B_NAME" not in server["environment"]
        assert not any("caller-admin" in mount for mount in server["volumes"])
        assert server["healthcheck"]["test"][-1] == specialist
        assert f"./cards/{specialist}.toml:/etc/cli-agent/card.toml:ro" in server["volumes"]
        assert server["networks"] == [specialist + "-net"]
        assert "network_mode" not in server and "ports" not in server
        assert server["depends_on"]["cert-init"]["condition"] == "service_completed_successfully"
        assert caller["depends_on"][specialist]["condition"] == "service_healthy"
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


def render_admin_policy(agent_a_name="agent-a", agent_b_name="agent-b"):
    template = (DEMO / "admin-caller.toml").read_text(encoding="utf-8")
    return tomllib.loads(render_admin(template, agent_a_name, agent_b_name))


def test_policy_card_urls_and_distinct_domains():
    policy = render_admin_policy()
    assert policy["network"]["a2a_allowed_hosts"] == ["agent-a", "agent-b"]
    assert policy["sandbox"]["enabled"] is False
    specialist = load_toml("admin-specialist.toml")
    assert specialist["network"]["a2a_allowed_hosts"] == []
    assert specialist["sandbox"]["enabled"] is False
    config = tomllib.loads(render((DEMO / "caller.toml").read_text(encoding="utf-8"), "model"))
    assert [a["name"] for a in config["a2a_agents"]] == ["agent-a", "agent-b"]
    assert config["ui"]["title"] == "A2A Demo"
    assert len(config["a2a_agents"]) == len(policy["a2a"]["credentials"]) == len(
        policy["network"]["tls_trust"]
    ) == 2
    for host, entry, credential, trust in zip(
        ("agent-a", "agent-b"), config["a2a_agents"], policy["a2a"]["credentials"],
        policy["network"]["tls_trust"], strict=True
    ):
        assert credential["name"] == entry["name"]
        assert entry["card_url"] == f"https://{host}:8443/.well-known/agent-card.json"
        assert credential["url"] == f"https://{host}:8443/a2a"
        assert credential["from_env"]["authentication"]["bearer"] == host.upper().replace("-", "_") + "_A2A_TOKEN"
        assert trust == {"host": host, "ca_file": "/run/a2a/ca.pem", "include_default_cas": False}
        assert load_toml(f"cards/{host}.toml")["skills"]
    assert (DEMO / "workspaces/agent-a/catalog.md").is_file()
    assert (DEMO / "workspaces/agent-b/support-policy.md").is_file()
    assert not list((DEMO / "workspaces/orchestrator").glob("*.md"))
    for role in ("agent-a", "agent-b"):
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


def test_infrastructure_is_independent_of_sample_domain():
    for name in (
        "Dockerfile", "compose.yaml", "generate-certs.sh", "start.sh",
        "caller.toml", "specialist.toml", "admin-caller.toml",
        "admin-specialist.toml", "healthcheck.py", "check-transport.py",
    ):
        source = (DEMO / name).read_text(encoding="utf-8").lower()
        assert "catalog" not in source, name
        assert "northtrail" not in source, name
        assert "support-agent" not in source, name
    # The sample domain remains present only in the cards and workspaces.
    assert "Catalog" in load_toml("cards/agent-a.toml")["agent"]["name"]
    assert "Support" in load_toml("cards/agent-b.toml")["agent"]["name"]


def test_base_image_prefix_is_configurable_for_both_build_stages():
    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    expected = "${A2A_BASE_IMAGE_PREFIX:-docker.io/library}"
    for service in compose["services"].values():
        assert service["build"]["args"]["A2A_BASE_IMAGE_PREFIX"] == expected
    dockerfile = (DEMO / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.startswith("ARG A2A_BASE_IMAGE_PREFIX=docker.io/library\n")
    assert "FROM ${A2A_BASE_IMAGE_PREFIX}/alpine:3.22 AS cert-init" in dockerfile
    assert "FROM ${A2A_BASE_IMAGE_PREFIX}/python:3.13-slim AS agent" in dockerfile


def test_custom_aliases_only_change_tool_identity():
    template = (DEMO / "caller.toml").read_text(encoding="utf-8")
    # Include swapped technical names to ensure URL/token binding stays slot-based.
    for agent_a_name, agent_b_name in (("requirements", "architecture"), ("agent-b", "agent-a")):
        policy = render_admin_policy(agent_a_name, agent_b_name)
        config = tomllib.loads(render(template, "model", agent_a_name, agent_b_name))
        assert policy["network"] == render_admin_policy()["network"]
        validate_admin_bindings(config, policy)
        with pytest.raises(ValueError):
            validate_admin_bindings(config, render_admin_policy())
        for host, name, entry, credential in zip(
            ("agent-a", "agent-b"), (agent_a_name, agent_b_name),
            config["a2a_agents"], policy["a2a"]["credentials"], strict=True
        ):
            assert entry["name"] == credential["name"] == name
            assert entry["card_url"] == f"https://{host}:8443/.well-known/agent-card.json"
            assert credential["url"] == f"https://{host}:8443/a2a"
            assert credential["from_env"]["authentication"]["bearer"] == host.upper().replace("-", "_") + "_A2A_TOKEN"


def test_invalid_or_duplicate_aliases_are_rejected():
    template = (DEMO / "caller.toml").read_text(encoding="utf-8")
    for a, b in (("same", "same"), ("Uppercase", "other"), ("1agent", "other"),
                 ("agent with space", "other"), ("a" * 41, "other"),
                 ('a"\\n[network]', "other"), ("valid", "")):
        with pytest.raises(ValueError):
            render(template, "model", a, b)
        with pytest.raises(ValueError):
            render_admin((DEMO / "admin-caller.toml").read_text(encoding="utf-8"), a, b)
    # Model values containing placeholder-like text are not rewritten.
    name = '${AGENT_A_NAME}'
    config = tomllib.loads(render(template, name, "requirements", "architecture"))
    assert config["model"]["model"] == name


def test_admin_policy_is_reused_and_atomically_replaced():
    template = (DEMO / "admin-caller.toml").read_text(encoding="utf-8")
    default = render_admin(template, "agent-a", "agent-b")
    customized = render_admin(template, "requirements", "architecture")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "admin_config.toml"
        write_admin(path, default)
        assert path.read_text(encoding="utf-8") == default
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
        first = path.stat()
        write_admin(path, default)
        assert path.stat().st_ino == first.st_ino
        assert path.stat().st_mtime_ns == first.st_mtime_ns
        write_admin(path, customized)
        assert path.read_text(encoding="utf-8") == customized
        assert stat.S_IMODE(path.stat().st_mode) == 0o444
        assert list(Path(directory).iterdir()) == [path]


def test_debug_uis_use_same_read_only_workspaces_and_are_isolated():
    compose = yaml.safe_load((DEMO / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert {name for name, service in services.items() if service.get("profiles")} == {
        "agent-a-ui", "agent-b-ui"
    }
    for role, port in (("agent-a", 8767), ("agent-b", 8768)):
        ui_name = role + "-ui"
        ui = services[ui_name]
        server = services[role]
        assert ui["profiles"] == ["debug"]
        assert ui["command"] == [ui_name]
        assert ui["ports"] == [f"127.0.0.1:{port}:8766"]
        assert ui["networks"] == [ui_name + "-net"]
        assert not any(ui_name + "-net" in service.get("networks", [])
                       for name, service in services.items() if name != ui_name)
        workspace = f"./workspaces/{role}:/workspace:ro"
        policy = "./admin-specialist.toml:/etc/cli-agent/admin_config.toml:ro"
        assert workspace in server["volumes"] and policy in server["volumes"]
        assert set(ui["volumes"]) == {workspace, policy}
        assert ui["read_only"]
        assert ui["tmpfs"] == server["tmpfs"]
        assert ui["cap_drop"] == server["cap_drop"] == ["ALL"]
        assert ui["image"] == server["image"]
        assert ui["build"] == server["build"]
        assert ui["environment"] == server["environment"]
        assert ui["healthcheck"]["test"][-1] == ui_name
        assert "depends_on" not in ui
    script = (DEMO / "start.sh").read_text(encoding="utf-8")
    assert "ui_args=(--with-os-read --approve-tool os__read_file --approve-tool os__list_files)" in script
    assert '--web-ui-port "$ui_port" "${ui_args[@]}"' in script
