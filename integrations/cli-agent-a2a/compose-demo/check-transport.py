"""Verify TLS, native discovery and distinct bearer bindings without LLM calls."""
import asyncio
import os
import tomllib
from pathlib import Path

import httpx

from cli_agent.runtime.a2a_client import A2AClient
from cli_agent.security.tls import create_tls_context
from cli_agent.settings.admin_config import load_admin_config
from cli_agent.settings.a2a_config import A2AAgentConfig, resolve_a2a_agents


async def main():
    admin = load_admin_config()
    tokens = {
        name: Path(f"/run/a2a/{name}.token").read_text(encoding="ascii").strip()
        for name in ("agent-a", "agent-b")
    }
    assert tokens["agent-a"] != tokens["agent-b"]
    assert not Path("/run/a2a/server.key").exists()
    config = tomllib.loads(Path("/home/agent/a2a-caller.toml").read_text(encoding="utf-8"))
    selected = tuple(A2AAgentConfig(**entry) for entry in config["a2a_agents"])
    expected = (
        ("agent-a", os.environ.get("AGENT_A_NAME", "agent-a"), "AGENT_A_A2A_TOKEN"),
        ("agent-b", os.environ.get("AGENT_B_NAME", "agent-b"), "AGENT_B_A2A_TOKEN"),
    )
    peers = resolve_a2a_agents(selected, admin.a2a_credentials, admin.network)
    for (host, alias, token_env), (selection, credential) in zip(expected, peers, strict=True):
        assert selection.name == alias
        assert selection.tool_name == f"a2a__{alias}__ask"
        assert selection.card_url == f"https://{host}:8443/.well-known/agent-card.json"
        assert credential is not None
        assert credential.name == alias
        assert credential.url == f"https://{host}:8443/a2a"
        assert credential.bearer_token_env == token_env
        os.environ[token_env] = tokens[host]
        peer = A2AClient(selection, credential, admin.network)
        await peer.discover()
        assert peer.description and peer.endpoint_url == credential.url
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {}}
        tls = create_tls_context(credential.url, admin.network.tls_trust)
        async with httpx.AsyncClient(verify=tls, trust_env=False, timeout=5) as client:
            headers = {"A2A-Version": "1.0"}
            response = await client.post(credential.url, json=rpc, headers=headers)
            assert response.status_code == 401
            wrong = tokens["agent-b" if host == "agent-a" else "agent-a"]
            response = await client.post(credential.url, json=rpc,
                                         headers={**headers, "Authorization": "Bearer " + wrong})
            assert response.status_code == 401
            response = await client.post(credential.url, json=rpc,
                                         headers={**headers, "Authorization": "Bearer " + tokens[host]})
            response.raise_for_status()
            assert response.json()["result"]["tasks"] == []
        print(f"PASS: {selection.tool_name} -> {host}: TLS, discovery, bearer isolation and RPC")
    print("Both A2A peers passed; no model requests were made.")


if __name__ == "__main__":
    asyncio.run(main())
