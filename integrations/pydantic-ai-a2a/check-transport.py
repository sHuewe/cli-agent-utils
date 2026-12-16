"""Compose network/TLS/auth smoke test that never calls a model."""
import os
import ssl
from pathlib import Path

import httpx

host = os.environ["PEER_HOST"]
url = f"https://{host}:8443" + ("/a2a" if host == "cli-specialist" else "/")
token = Path("/run/caller/token.txt").read_text(encoding="ascii").strip()
tls = ssl.create_default_context(cafile="/run/caller/ca.pem")
with httpx.Client(verify=tls, timeout=10, trust_env=False, follow_redirects=False) as client:
    card = client.get(f"https://{host}:8443/.well-known/agent-card.json")
    card.raise_for_status()
    assert any(interface["url"] == url and interface["protocolVersion"] == "1.0"
               and interface["protocolBinding"] == "JSONRPC"
               for interface in card.json()["supportedInterfaces"])
    payload = {"jsonrpc": "2.0", "id": "smoke-test", "method": "GetTask",
               "params": {"id": "nonexistent-smoke-test-task"}}
    headers = {"A2A-Version": "1.0"}
    assert client.post(url, json=payload, headers=headers).status_code == 401
    headers["Authorization"] = "Bearer " + token
    response = client.post(url, json=payload, headers=headers)
    response.raise_for_status()
    assert response.json()["id"] == payload["id"]
    assert response.json()["error"]["code"] == -32001
print(f"Verified A2A 1.0 HTTPS and bearer authentication for {host}.")
