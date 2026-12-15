"""Verify TLS, native discovery and distinct bearer bindings without LLM calls."""
import asyncio
import os
from pathlib import Path

import httpx

from cli_agent.runtime.a2a_client import A2AClient
from cli_agent.security.tls import create_tls_context
from cli_agent.settings.admin_config import load_admin_config
from cli_agent.settings.a2a_config import A2AAgentConfig, resolve_a2a_agents


async def main():
    admin = load_admin_config()
    tokens = {
        name: Path(f"/run/a2a/{name}-agent.token").read_text(encoding="ascii").strip()
        for name in ("catalog", "support")
    }
    assert tokens["catalog"] != tokens["support"]
    assert not Path("/run/a2a/server.key").exists()
    selected = tuple(A2AAgentConfig(name, f"https://{name}-agent:8443/.well-known/agent-card.json")
                     for name in tokens)
    for selection, credential in resolve_a2a_agents(selected, admin.a2a_credentials, admin.network):
        assert credential is not None
        os.environ[credential.bearer_token_env] = tokens[selection.name]
        peer = A2AClient(selection, credential, admin.network)
        await peer.discover()
        assert peer.description and peer.endpoint_url == credential.url
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {}}
        tls = create_tls_context(credential.url, admin.network.tls_trust)
        async with httpx.AsyncClient(verify=tls, trust_env=False, timeout=5) as client:
            headers = {"A2A-Version": "1.0"}
            response = await client.post(credential.url, json=rpc, headers=headers)
            assert response.status_code == 401
            wrong = tokens["support" if selection.name == "catalog" else "catalog"]
            response = await client.post(credential.url, json=rpc,
                                         headers={**headers, "Authorization": "Bearer " + wrong})
            assert response.status_code == 401
            response = await client.post(credential.url, json=rpc,
                                         headers={**headers, "Authorization": "Bearer " + tokens[selection.name]})
            response.raise_for_status()
            assert response.json()["result"]["tasks"] == []
        print(f"PASS: {selection.name} TLS, discovery, bearer isolation and RPC")
    print("Both A2A peers passed; no model requests were made.")


if __name__ == "__main__":
    asyncio.run(main())
