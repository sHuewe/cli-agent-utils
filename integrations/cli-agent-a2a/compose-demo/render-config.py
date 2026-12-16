"""Render model and caller aliases safely without embedding any secret."""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path


def validate_aliases(agent_a_name: str, agent_b_name: str) -> None:
    for variable, name in (("AGENT_A_NAME", agent_a_name), ("AGENT_B_NAME", agent_b_name)):
        # Match the Core's A2A agent identifier contract.
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name):
            raise ValueError(f"{variable} must be a lowercase ASCII tool identifier (1-40 characters).")
    if agent_a_name == agent_b_name:
        raise ValueError("AGENT_A_NAME and AGENT_B_NAME must be different.")


def render(template: str, model_name: str, agent_a_name: str = "agent-a",
           agent_b_name: str = "agent-b") -> str:
    if not model_name.strip() or any(ord(c) < 32 or ord(c) == 127 for c in model_name):
        raise ValueError("MODEL_NAME must be nonempty and single-line.")
    placeholder = '"${MODEL_NAME}"'
    if template.count(placeholder) != 1:
        raise ValueError("Expected exactly one MODEL_NAME placeholder.")
    aliases = {
        '"${AGENT_A_NAME}"': agent_a_name,
        '"${AGENT_B_NAME}"': agent_b_name,
    }
    is_caller = any(marker in template for marker in aliases)
    result = template
    if is_caller:
        validate_aliases(agent_a_name, agent_b_name)
        for marker, name in aliases.items():
            if result.count(marker) != 1:
                raise ValueError(f"Expected exactly one {marker} placeholder.")
            result = result.replace(marker, json.dumps(name))
    result = result.replace(placeholder, json.dumps(model_name, ensure_ascii=False))
    config = tomllib.loads(result)
    if config["model"]["model"] != model_name:
        raise ValueError("Invalid rendered model name.")
    if is_caller and [entry["name"] for entry in config["a2a_agents"]] != [agent_a_name, agent_b_name]:
        raise ValueError("Invalid rendered A2A names.")
    return result


def validate_admin_bindings(config: dict, policy: dict) -> None:
    """Fail startup if the read-only policy does not bind aliases to their fixed peers."""
    expected = []
    for host, entry in zip(("agent-a", "agent-b"), config["a2a_agents"], strict=True):
        expected.append({
            "name": entry["name"],
            "url": f"https://{host}:8443/a2a",
            "from_env": {"authentication": {"bearer": host.upper().replace("-", "_") + "_A2A_TOKEN"}},
        })
    if policy["a2a"]["credentials"] != expected:
        raise ValueError("A2A alias bindings in the mounted admin policy do not match the caller config.")


if __name__ == "__main__":
    template, destination = map(Path, sys.argv[1:])
    result = render(template.read_text(encoding="utf-8"), os.environ["MODEL_NAME"],
                    os.environ.get("AGENT_A_NAME", "agent-a"),
                    os.environ.get("AGENT_B_NAME", "agent-b"))
    config = tomllib.loads(result)
    if "a2a_agents" in config:
        policy = tomllib.loads(Path("/etc/cli-agent/admin_config.toml").read_text(encoding="utf-8"))
        validate_admin_bindings(config, policy)
    destination.write_text(result, encoding="utf-8")
