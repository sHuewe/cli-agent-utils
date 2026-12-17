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
docker compose up --build -d cli-specialist
docker compose run --rm --build pydantic-caller
docker compose down
```

Alternatively, use `docker compose up --build` for the whole stack and
stop it with Ctrl+C after the caller has printed its result. The two-command
variant above makes the caller's exit code available separately and avoids
stopping the stack when the certificate initializer exits.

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
docker compose up --build -d pydantic-specialist
docker compose run --rm --build cli-caller
docker compose down
```

The Pydantic AI specialist is exposed using `fasta2a.pydantic_ai.agent_to_a2a`.
The native cli-agent client discovers its card, sends `SendMessage`, accepts
the resulting `Task`, and extracts its completed text artifact (or polls
`GetTask` when the task is still pending). The specialist defines its
warranty policy using Pydantic AI's `instructions` parameter rather than
`system_prompt`, because FastA2A passes the incoming request as message history. Expected answer: conditional
coverage after 18 months, proof of purchase and inspection. The CLI A2A tool
`a2a__support__ask` is preapproved **by exact name** for this one-shot run.

## Version and security notes

- The cli-agent image installs the exact feature commit
  `f762b98b8f7f88579922c04a113e0ba431066586` from
  `feature/a2a-task-polling` ([Core PR #363](https://github.com/sHuewe/cli-agent/pull/363)). Override `CLI_AGENT_REQUIREMENT`
  once a compatible release is published. A PyPI 1.1.0rc7 installation does
  **not** contain the new Task handling.
- The Pydantic AI OpenAI-only distribution is pinned at 2.81.0. FastA2A is
  pinned to the source commit implementing A2A 1.0 and Task responses.
  Dependencies are listed in `requirements-pydantic.txt`.
- Inter-container A2A is HTTPS with DNS-SAN validation and a per-project
  private CA. Both specialists require a separate generated bearer token
  for JSON-RPC; discovery cards remain public within their Compose network.
  These examples are not hardened public services.
- TLS keys are mounted only into the server; the caller receives the CA
  and a demonstration token. Every container runs with a read-only root
  filesystem, without a Docker socket or host networking.
- The CLI A2A client enforces its normal admin host allowlist, trusted CA,
  tool approval, bounded responses and overall timeout. No remote tool
  approval is forwarded.
- FastA2A may block until its Task completes. The core unit tests separately
  cover pending states, `GetTask` polling, timeout, invalid artifact and
  remote failure. Both callers fail if their model does not successfully
  delegate. The Pydantic caller reports its direct Message response; the
  CLI caller verifies a successful A2A tool result in the metadata-only audit.
- These examples perform live model calls and incur model charges. Without
  a configured provider or if the model fails to call the tool, they do not
  demonstrate successful delegation.

For credential rotation, run `docker compose down -v` in the relevant
directory. This deletes only that Compose project's demonstration volumes.

## Automated smoke tests (no OpenRouter credits)

The CI validates both Compose configurations, builds their images and checks
the actual container network, public Card, certificate trust and bearer
authentication using a nonexistent task lookup (no model call).

The separate `protocol-smoke.py` executes the real FastA2A worker with
Pydantic AI's deterministic TestModel via ASGI and exercises the native
cli-agent client against completed and pending Tasks. It also executes
a Pydantic AI tool against the real native CLI A2A server with a deterministic
answer callback. To run it locally:

```sh
cd integrations/pydantic-ai-a2a
python -m pip install -r requirements-pydantic.txt "shuewe-cli-agent[a2a] @ git+https://github.com/sHuewe/cli-agent.git@f762b98b8f7f88579922c04a113e0ba431066586"
python protocol-smoke.py
```

This verifies the actual protocol and tool integration, not the quality of
answers from a live OpenRouter model. The live Compose runs above remain
the full model-driven examples.
