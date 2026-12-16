"""Exercise both real A2A implementations without a network or paid LLM."""
import asyncio
import json
import os
from pathlib import Path
from unittest.mock import patch

import httpx
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.messages import ModelRequest, ModelResponse, SystemPromptPart, TextPart

from cli_agent.interfaces.a2a_server import create_app, load_card
from cli_agent.runtime.a2a_client import A2AClient
from cli_agent.security.network_policy import NetworkConfig
from cli_agent.settings.a2a_config import A2AAgentConfig, A2ACredential
from pydantic_caller import request_catalog
from pydantic_server import build_app, build_support_agent

TOKEN = "demo-test-token"
SUPPORT = "https://pydantic-specialist:8443/"
CATALOG = "https://cli-specialist:8443/a2a"
CARD_PATH = "/.well-known/agent-card.json"
ANSWER = "Northtrail smoke test answer"


async def cli_to_pydantic(*, pending: bool):
    captured_instructions = []

    def reply(messages, info):
        system_parts = [
            part.content for message in messages if isinstance(message, ModelRequest)
            for part in message.parts if isinstance(part, SystemPromptPart)
        ]
        captured_instructions.append("\n".join([info.instructions or "", *system_parts]))
        return ModelResponse(parts=[TextPart(ANSWER)])

    app = build_app(build_support_agent(FunctionModel(reply)), TOKEN.encode())
    real_client = httpx.AsyncClient
    requests = []

    async def record(request):
        if request.method == "POST":
            body = json.loads(request.content)
            requests.append(body["method"])
            assert request.headers["authorization"] == "Bearer " + TOKEN
            if pending and body["method"] == "SendMessage":
                # Exercise the actual FastA2A nonblocking Task/GetTask wire
                # profile. Production cli-agent leaves SendMessage blocking
                # for compatibility with its own Message-returning server.
                body["params"]["configuration"] = {"returnImmediately": True}
                request.stream = httpx.ByteStream(json.dumps(body).encode())
                # ASGITransport uses the stream, not the cached request.content.
                request.headers["content-length"] = str(len(json.dumps(body).encode()))

    def factory(**kwargs):
        return real_client(**kwargs, transport=httpx.ASGITransport(app=app),
                           event_hooks={"request": [record]})

    async with app.router.lifespan_context(app):
        async with real_client(transport=httpx.ASGITransport(app=app)) as peer:
            card = await peer.get(SUPPORT.rstrip("/") + CARD_PATH)
            assert card.status_code == 200 and card.json()["defaultOutputModes"] == ["text/plain"]
            denied = await peer.post(SUPPORT, json={})
            assert denied.status_code == 401
        selected = A2AAgentConfig("support", SUPPORT.rstrip("/") + CARD_PATH, timeout_seconds=10)
        identity = A2ACredential("support", SUPPORT, "SMOKE_A2A_TOKEN")
        with patch.dict(os.environ, {"SMOKE_A2A_TOKEN": TOKEN}), patch(
                "cli_agent.runtime.a2a_client.httpx.AsyncClient", factory):
            client = A2AClient(selected, identity, NetworkConfig(a2a_allowed_hosts=("pydantic-specialist",)))
            await client.discover()
            assert await client.ask({"message": "Test the support agent"}) == ANSWER
    # Check what actually arrives at the model, not just what the Agent
    # stores. FastA2A supplies the initial question as message_history.
    assert captured_instructions, "The support model was not called"
    for instructions in captured_instructions:
        assert "24-month warranty applies to manufacturing defects" in instructions
        assert "normal wear and accidental damage are excluded" in instructions
        assert "inspection confirms a manufacturing defect" in instructions
        assert "proof of purchase" in instructions
    assert requests[0] == "SendMessage" and requests.count("SendMessage") == 1
    assert ("GetTask" in requests) == pending
    print("cli-agent -> FastA2A/Pydantic AI:", ", ".join(requests))


async def pydantic_to_cli():
    captured = []

    async def answer(question):
        captured.append(question)
        return ANSWER

    app = create_app(load_card(Path(__file__).parent / "config/cards/catalog.toml", CATALOG),
                     TOKEN.encode(), answer)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
        agent = Agent(TestModel(call_tools="all"))
        received = []

        @agent.tool_plain
        async def ask_catalog(question: str) -> str:
            result = await request_catalog(client, TOKEN, question, url=CATALOG,
                                           card_url=CATALOG.rsplit("/", 1)[0] + CARD_PATH)
            received.append(result)
            return result

        await agent.run("Delegate to the catalog specialist.")
    assert captured and received == [ANSWER]
    print("Pydantic AI tool -> native cli-agent server: direct Message")


async def main():
    await cli_to_pydantic(pending=False)
    await cli_to_pydantic(pending=True)
    await pydantic_to_cli()


if __name__ == "__main__":
    asyncio.run(main())
