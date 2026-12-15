"""Server policy checks; requires a Core version with the remote contract."""
import runpy
from pathlib import Path

import pytest

pytest.importorskip("cli_agent.sandbox.protocol")
from cli_agent.sandbox.protocol import SCHEMA
from cli_agent.sandbox.runtime import SandboxError

DEMO = Path(__file__).resolve().parents[1] / "integrations/cli-agent-docker"
server = runpy.run_path(str(DEMO / "sandbox-executor/server.py"))
authorize = server["authorize_request"]
IMAGE = "sha256:" + "a" * 64


def request():
    return {
        "schema": SCHEMA, "profile": "python-offline",
        "argv": ["/usr/local/bin/python", "-B", "-u", "/work/main.py"],
        "network_enabled": False, "files": {"main.py": "eA=="},
        "limits": {"timeout_seconds": 60, "memory_mb": 512, "cpus": 1.0,
                   "pids": 64, "storage_mb": 64},
    }


def test_authorizes_server_owned_offline_profile():
    runtime, argv, files = authorize(request(), IMAGE)
    assert runtime.image == IMAGE and not runtime.network_enabled
    assert runtime.memory_mb == 512
    assert argv[-1] == "/work/main.py" and files == {"main.py": b"x"}


@pytest.mark.parametrize("change", ["network", "image", "profile", "command", "path", "memory", "missing-script"])
def test_rejects_unauthorized_execution(change):
    payload = request()
    if change == "network":
        payload["network_enabled"] = True
    elif change == "image":
        payload["image"] = IMAGE
    elif change == "profile":
        payload["profile"] = "other"
    elif change == "command":
        payload["argv"][0] = "/bin/sh"
    elif change == "path":
        payload["argv"][-1] = "/work/../etc/passwd"
    elif change == "memory":
        payload["limits"]["memory_mb"] = 1024
    else:
        payload["files"] = {}
    with pytest.raises(SandboxError):
        authorize(payload, IMAGE)


def test_authorizes_installed_offline_skill_script_snapshot():
    payload = request()
    payload["argv"] = ["/usr/local/bin/python", "-B", "-u",
                       "/work/skill/scripts/tt.py", "win-probability",
                       "--player", "1200", "--opponent", "1300"]
    payload["files"] = {"skill/scripts/tt.py": "eA==", "skill/SKILL.md": "eA=="}
    runtime, argv, files = authorize(payload, IMAGE)
    assert not runtime.network_enabled
    assert argv == payload["argv"]
    assert files == {"skill/scripts/tt.py": b"x", "skill/SKILL.md": b"x"}
