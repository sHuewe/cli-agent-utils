"""Real Pydantic AI agent delegates a Northtrail catalog question to cli-agent via A2A."""
import asyncio
import json
import os
import ssl
import uuid
from pathlib import Path

import httpx
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

URL = "https://cli-specialist:8443/a2a"
CARD_URL = "https://cli-specialist:8443/.well-known/agent-card.json"


async def ask_cli_agent(question: str) -> str:
    tls = ssl.create_default_context(cafile="/run/caller/ca.pem")
    token = Path("/run/caller/token.txt").read_text(encoding="ascii").strip()
    async with httpx.AsyncClient(verify=tls, trust_env=False, follow_redirects=False,
                                 timeout=300) as client:
        card_response = await client.get(CARD_URL)
        card_response.raise_for_status()
        card = card_response.json()
        assert any(it.get("url") == URL and it.get("protocolVersion") == "1.0"
                   and it.get("protocolBinding") == "JSONRPC"
                   for it in card["supportedInterfaces"])
        request_id = str(uuid.uuid4())
        reply = await client.post(URL, headers={"A2A-Version": "1.0",
                                                "Authorization": "Bearer " + token},
                                  json={"jsonrpc": "2.0", "id": request_id,
                                        "method": "SendMessage", "params": {"message": {
                                            "messageId": str(uuid.uuid4()), "role": "ROLE_USER",
                                            "parts": [{"text": question}]}}})
        reply.raise_for_status()
        payload = reply.json()
        if payload.get("id") != request_id or "error" in payload:
            raise RuntimeError("A2A call failed")
        result = payload.get("result", {})
        # The cli-agent server deliberately returns direct Messages.
        message = result.get("message", {})
        if message.get("role") != "ROLE_AGENT":
            raise RuntimeError("Expected a direct cli-agent Message")
        return "\n".join(p["text"] for p in message["parts"])


async def main():
    model = OpenAIChatModel(
        os.environ["MODEL_NAME"],
        provider=OpenAIProvider(base_url="https://openrouter.ai/api/v1",
                                api_key=os.environ["OPENROUTER_API_KEY"]),
    )
    agent = Agent(model, system_prompt=(
        "You are a coordinator, not a catalog expert. Always call ask_catalog "
        "to obtain the Northtrail product facts; do not invent product data."))
    agent.tool_plain(ask_catalog)
    result = await agent.run(
        "Ask the catalog agent: Which Northtrail backpack has at least 25 L "
        "capacity and costs less than 100 EUR? Give its product ID, price and weight.")
    print("Pydantic AI -> cli-agent A2A:\n" + str(result.output), flush=True)


async def ask_catalog(question: str) -> str:
    """Ask the remote cli-agent catalog specialist via A2A 1.0 JSON-RPC."""
    return await ask_cli_agent(question)


if __name__ == "__main__":
    asyncio.run(main())
