"""Expose a genuine Pydantic AI agent using FastA2A and A2A 1.0 JSON-RPC."""
import hmac
import os
from pathlib import Path

from fasta2a.pydantic_ai import agent_to_a2a
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from starlette.middleware import Middleware
from starlette.responses import JSONResponse


class RequireBearer:
    """Leave discovery public; authenticate all JSON-RPC methods."""

    def __init__(self, app, token: bytes):
        self.app = app
        self.authorization = b"Bearer " + token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST":
            values = [value for name, value in scope["headers"] if name == b"authorization"]
            if len(values) != 1 or not hmac.compare_digest(values[0], self.authorization):
                response = JSONResponse({"error": "Unauthorized"}, status_code=401,
                                        headers={"WWW-Authenticate": "Bearer"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def build_app(agent, token: bytes, *, url="https://pydantic-specialist:8443/"):
    if not token:
        raise ValueError("A2A bearer token required")
    app = agent_to_a2a(
        agent, name="Northtrail support specialist",
        description="Answers questions about the Northtrail warranty and repair process.",
        url=url, middleware=[Middleware(RequireBearer, token=token)],
    )
    # This FastA2A bridge does not expose these Card settings as arguments.
    # Set them before its first card request.
    app.default_input_modes = ["text/plain"]
    app.default_output_modes = ["text/plain"]
    app.security_schemes = {"bearer": {"http_auth_security_scheme": {"scheme": "Bearer"}}}
    app.security_requirements = [{"schemes": {"bearer": []}}]
    return app


def build_support_agent(model):
    # FastA2A supplies the incoming user message as message_history, which
    # suppresses newly generated system_prompt parts. Agent instructions
    # are included even when the caller provides history.
    return Agent(model, instructions=(
        "You answer questions about the fictional Northtrail support policy. "
        "NT-R28 Ridge 28: a 24-month warranty applies to manufacturing defects; "
        "normal wear and accidental damage are excluded. A seam torn at month 18 "
        "can be covered when inspection confirms a manufacturing defect. "
        "The customer must provide proof of purchase and contact support for inspection. "
        "Do not invent exceptions or additional terms."))


def create_app():
    model = OpenAIChatModel(
        os.environ["MODEL_NAME"],
        provider=OpenAIProvider(base_url="https://openrouter.ai/api/v1",
                                api_key=os.environ["OPENROUTER_API_KEY"]),
    )
    agent = build_support_agent(model)
    token = Path("/run/server/token.txt").read_bytes().strip()
    return build_app(agent, token)
