"""Native ADK A2A client, restricted to one explicitly trusted endpoint."""
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent


def make_client() -> tuple[httpx.AsyncClient, str]:
    origin = os.environ.get("A2A_ORIGIN", "http://127.0.0.1:8443").rstrip("/")
    parsed = urlsplit(origin)
    if (
        parsed.scheme not in {"http", "https"}
        or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1"})
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("A2A_ORIGIN must be an HTTPS origin or an HTTP literal loopback origin without a path.")
    card_url = origin + "/.well-known/agent-card.json"
    endpoint = httpx.URL(origin + "/a2a")
    token = Path(os.environ["A2A_TOKEN_FILE"]).read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("Empty A2A token file.")
    tls = (ssl.create_default_context(cafile=os.environ.get("A2A_CA_FILE"))
           if parsed.scheme == "https" else True)

    async def restrict_request(request: httpx.Request) -> None:
        # Even if the discovered card advertises a different destination, never
        # forward credentials or prompts to it. Do not repair A2A wire messages:
        # incompatibilities should surface in the integration test.
        if request.method == "GET" and request.url == httpx.URL(card_url):
            return
        if request.method == "POST" and request.url.copy_with(query=None) == endpoint:
            request.headers["Authorization"] = "Bearer " + token
            return
        raise RuntimeError("Unexpected A2A destination or HTTP method.")

    client = httpx.AsyncClient(
        verify=tls,
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(650.0, connect=10.0),
        event_hooks={"request": [restrict_request]},
    )
    return client, card_url


def make_remote(client: httpx.AsyncClient, card_url: str) -> RemoteA2aAgent:
    return RemoteA2aAgent(
        name="authmanager_knowledge",
        description="Remote specialist for AuthManager architecture, usage and configuration. "
        "Delegate AuthManager-specific questions to this agent.",
        agent_card=card_url,
        httpx_client=client,
        timeout=650.0,
        # This is ADK's legacy converter path, NOT A2A 0.3. Avoid the
        # ADK-specific extension because cli-agent implements plain A2A 1.0.
        use_legacy=True,
    )
