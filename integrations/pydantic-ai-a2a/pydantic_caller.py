"""Real Pydantic AI agent delegates a Northtrail catalog question to cli-agent via A2A."""
import asyncio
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
        return await request_catalog(client, token, question)


async def request_catalog(client, token: str, question: str, *, url=URL, card_url=CARD_URL) -> str:
    card_response = await client.get(card_url)
    card_response.raise_for_status()
    card = card_response.json()
    if not any(it.get("url") == url and it.get("protocolVersion") == "1.0"
               and it.get("protocolBinding") == "JSONRPC"
               for it in card["supportedInterfaces"]):
        raise RuntimeError("The Agent Card does not advertise the expected A2A endpoint")
    request_id = str(uuid.uuid4())
    reply = await client.post(url, headers={"A2A-Version": "1.0",
                                            "Authorization": "Bearer " + token},
                              json={"jsonrpc": "2.0", "id": request_id,
                                    "method": "SendMessage", "params": {"message": {
                                        "messageId": str(uuid.uuid4()), "role": "ROLE_USER",
                                        "parts": [{"text": question}]}}})
    reply.raise_for_status()
    payload = reply.json()
    if payload.get("jsonrpc") != "2.0" or payload.get("id") != request_id or "error" in payload:
        raise RuntimeError("A2A call failed")
    result = payload.get("result", {})
    # The cli-agent server deliberately returns direct Messages.
    message = result.get("message", {})
    if message.get("role") != "ROLE_AGENT":
        raise RuntimeError("Expected a direct cli-agent Message")
    parts = message.get("parts", [])
    if not parts or any(not isinstance(p.get("text"), str) for p in parts):
        raise RuntimeError("Expected text parts from cli-agent")
    answer = "\n".join(p["text"] for p in parts)
    if not answer.strip() or token in answer:
        raise RuntimeError("Empty or invalid A2A response")
    print("A2A: received direct Message from cli-agent", flush=True)
    return answer

async def main():
    model = OpenAIChatModel(
        os.environ["MODEL_NAME"],
        provider=OpenAIProvider(base_url="https://openrouter.ai/api/v1",
                                api_key=os.environ["OPENROUTER_API_KEY"]),
    )
    agent = Agent(model, system_prompt=(
        "You are a coordinator, not a catalog expert. Always call ask_catalog "
        "to obtain the Northtrail product facts; do not invent product data."))
    delegated = False

    @agent.tool_plain
    async def ask_catalog(question: str) -> str:
        """Ask the remote cli-agent catalog specialist via A2A 1.0 JSON-RPC."""
        nonlocal delegated
        answer = await ask_cli_agent(question)
        delegated = True
        return answer

    result = await agent.run(
        "Ask the catalog agent: Which Northtrail backpack has at least 25 L "
        "capacity and costs less than 100 EUR? Give its product ID, price and weight.")
    if not delegated:
        raise RuntimeError("The model did not successfully call the remote agent")
    print("Pydantic AI -> cli-agent A2A:\n" + str(result.output), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
