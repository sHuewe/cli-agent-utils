# Three-agent A2A Docker Compose demo

Three independent cli-agent containers demonstrate native A2A delegation, with
no sandbox, Docker socket, ADK, external MCP service, or shared network
namespace. The example uses fictional Northtrail data.

- **orchestrator**: native Web UI, general coordinator; no OS workspace tools.
- **catalog-agent**: product prices, capacity, weight and features.
- **support-agent**: warranty, returns, repair and service policies.

Each specialist has its own read-only workspace and `--with-os-read`. The
only explicitly preapproved local tools are `os__read_file` and
`os__list_files`. The caller cannot read either specialist's files and must
delegate via native A2A tools. Caller approvals remain interactive. The
orchestrator has no project-specific system prompt: it discovers the
specialists through their Agent Cards and uses the generic coordination
instruction built into the Core runtime. The example call sequence below
is an expected outcome, not a hard-coded orchestration rule.

## Start (Windows CMD or shell)

Use Docker Desktop or Docker Engine with Compose v2. From this directory:

```cmd
copy .env.example .env
```

Set `OPENROUTER_API_KEY` in .env (or export it in your shell). The default
model is openai/gpt-oss-120b; change MODEL_NAME to another OpenRouter model
that supports tool calls if desired. All three use that model independently.
The model endpoint and admin credential policy are intentionally fixed to
OpenRouter. For another provider, explicitly edit the model templates and
the corresponding administrator host and credential policies.

```cmd
docker compose up --build -d
docker compose logs orchestrator
```

Open http://127.0.0.1:8765/ and enter the Web-UI Access Token printed in the
orchestrator log (or use http://127.0.0.1:8765/#token=YOUR_TOKEN).
The UI is the only port published to the host. A2A server ports are not
published. If port 8765 is already in use, stop the other Web UI demo first
(the native UI expects its advertised port).

The Dockerfile installs the published `shuewe-cli-agent[web,a2a]==1.1.0rc7`
from PyPI, including both native A2A interfaces. No source checkout is needed.
To use a later compatible release, set `CLI_AGENT_REQUIREMENT` in .env to an
explicitly pinned package requirement with both extras and rebuild. The previous
`CORE_REF` override is no longer used. The images require package-index access
at build time and the agents need access to the model API.

## Example questions

1. **Catalog only:** Welche Rucksäcke kosten weniger als 100 Euro und wie
   viel wiegen sie? Expected: Ridge 18 and Ridge 28.
2. **Support only:** Wie lange gilt die Garantie für NT-T35 und wie leite
   ich eine Reparatur ein? Expected: 36 months and the support process.
3. **Both agents:** Ich suche einen Rucksack mit mindestens 25 Litern für
   unter 100 Euro. Ist nach 18 Monaten eine bei normalem Gebrauch gerissene
   Naht von der Garantie abgedeckt?

   The catalog returns NT-R28, Ridge 28, 28 L, EUR 89. The coordinator
   delegates the specific product ID and case to support, which returns
   the 24-month warranty and conditional manufacturing-defect coverage,
   subject to proof of purchase and inspection. Approve both A2A calls
   in the UI and inspect the tool trace to verify actual delegation.

All product and policy data are invented. The demo is not a real retailer
or legal advice.

## Security and transport

Two ordinary Docker bridge networks connect the orchestrator independently
to the respective specialist. No host networking and no
`network_mode: service:...`. Specialists have no shared network with one
another. Each can reach the external model provider. A one-shot offline
`cert-init` service creates an ephemeral demo CA and individual leaf
certificates with DNS SANs catalog-agent and support-agent. It also
generates independent bearer tokens. Only the public CA and respective
tokens are mounted in the orchestrator; each specialist receives only
its own leaf key, certificate, CA and token. No CA signing key persists.
The native client checks the host allowlist, validates the HTTPS Agent
Cards and uses exact endpoint-bound `a2a.credentials` entries.

The Web UI uses the existing localhost-only raw TCP relay and its own
browser access token; the browser-to-local-UI link is HTTP, while **both
A2A connections and model API calls use HTTPS**. Do not expose this demo
to the public Internet. The containers run as an unprivileged user with
read-only root filesystems. No sandbox executor is started.

To verify TLS, discovery, rejected anonymous/wrong-peer token requests and
authenticated JSON-RPC without spending model tokens:

```cmd
docker compose exec -T orchestrator python /opt/demo/check-transport.py
```

This checks transport, not LLM delegation quality. Use the example questions
for a live end-to-end test.

```cmd
docker compose down
```

Ordinary restarts reuse valid generated credentials. To rotate the CA,
certificates and tokens, stop the stack and remove its named volumes
(explicitly destructive to these demo credentials):

```cmd
docker compose down -v
docker compose up --build -d
```
