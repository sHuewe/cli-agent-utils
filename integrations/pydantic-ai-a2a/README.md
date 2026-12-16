# Pydantic AI ↔ cli-agent: A2A interoperability

Two independent Compose projects exercise **real LLM agents** over **A2A 1.0
JSON-RPC**, not merely HTTP requests to a mock server. They use fictional
Northtrail product and warranty data. Choose one direction at a time.

| Compose project | Caller | Remote specialist | Wire result |
| --- | --- | --- | --- |
| [pydantic-to-cli](pydantic-to-cli/) | Pydantic AI with an A2A tool | native cli-agent A2A server | direct Message |
| [cli-to-pydantic](cli-to-pydantic/) | native cli-agent A2A client | Pydantic AI exposed via FastA2A | Task with text artifacts |

Both need Docker Compose v2, network access to PyPI/GitHub at image build time,
and an OpenRouter API key for actual LLM calls. The default model is
`openai/gpt-oss-120b` (it needs tool-calling support for the coordinators).
No host Python install, source checkout of cli-agent, or manual admin config
is required. Each demo creates its **own** CA and ephemeral TLS server key,
and its A2A service is not published to the host.

## Demo 1: Pydantic AI calls cli-agent

```sh
cd integrations/pydantic-ai-a2a/pydantic-to-cli
cp .env.example .env            # Windows CMD: copy .env.example .env
# Set OPENROUTER_API_KEY in .env
docker compose up --build --abort-on-container-exit --exit-code-from pydantic-caller
docker compose down
```

The Pydantic AI orchestrator has a typed `ask_catalog(question)` tool.
The tool discovers the cli-agent's standard Agent Card and sends `SendMessage`
with `ROLE_USER`. The specialist reads its read-only catalog workspace,
returns a direct `ROLE_AGENT` message, and the Pydantic agent summarizes it.
Expected product: **NT-R28 Ridge 28, 28 L, EUR 89, 0.92 kg**.
The caller uses HTTPX as an explicit A2A client to demonstrate that
Pydantic AI is not coupled to cli-agent or its SDK.

## Demo 2: cli-agent calls Pydantic AI / FastA2A

```sh
cd integrations/pydantic-ai-a2a/cli-to-pydantic
cp .env.example .env
# Set OPENROUTER_API_KEY in .env
docker compose up --build --abort-on-container-exit --exit-code-from cli-caller
docker compose down
```

The Pydantic AI specialist is exposed using `fasta2a.pydantic_ai.agent_to_a2a`.
The native cli-agent client discovers its card, sends `SendMessage`, accepts
the resulting `Task`, and extracts its completed text artifact (or polls
`GetTask` when the task is still pending). Expected answer: conditional
coverage after 18 months, proof of purchase and inspection. The CLI A2A tool
`a2a__support__ask` is preapproved **by exact name** for this one-shot run.

## Version and security notes

- The cli-agent image installs the **feature/a2a-task-polling** branch by
  default while this change is under review. Override `CLI_AGENT_REQUIREMENT`
  once a compatible release is published. A PyPI 1.1.0rc7 installation does
  **not** contain the new Task handling.
- The Pydantic AI dependency is pinned at 2.81.0. FastA2A is pinned to the
  inspected source commit implementing A2A 1.0, text modes and Task responses.
- Inter-container A2A is HTTPS with DNS-SAN validation and a per-project
  private CA. Only the cli-agent specialist requires a bearer token. The
  Pydantic specialist intentionally accepts unauthenticated callers on its
  isolated Compose bridge network; never expose or reuse this demo as a
  public service.
- TLS keys are mounted only into the server; the caller receives the CA
  and a demonstration token. Every container runs with a read-only root
  filesystem, without a Docker socket or host networking.
- The CLI A2A client enforces its normal admin host allowlist, trusted CA,
  tool approval, bounded responses and overall timeout. No remote tool
  approval is forwarded.
- FastA2A may block until its Task completes. The core unit tests separately
  cover pending states, `GetTask` polling, timeout, invalid artifact and
  remote failure; the live Compose project proves Task-envelope interoperability.
- These examples perform live model calls and incur model charges. Without
  a configured provider or if the model fails to call the tool, they do not
  demonstrate successful delegation.

For credential rotation, run `docker compose down -v` in the relevant
directory. This deletes only that Compose project's demonstration volumes.
