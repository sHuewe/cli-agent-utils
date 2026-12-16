# Reusable three-agent A2A Docker Compose demo

Three independent cli-agent containers demonstrate native A2A delegation, with
no sandbox, Docker socket, ADK, external MCP service, or shared network
namespace. The example uses fictional Northtrail data.

- **orchestrator**: native Web UI, general coordinator; no OS workspace tools.
- **agent-a**: first specialist (example: product prices, capacity, weight and features).
- **agent-b**: second specialist (example: warranty, returns, repair and service policies).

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
By default, the orchestrator UI is the only port published to the host.
A2A server ports are not published. If port 8765 is already in use, stop the other Web UI demo first
(the native UI expects its advertised port).

The Dockerfile installs the published `shuewe-cli-agent[web,a2a]==1.1.0rc7`
from PyPI, including both native A2A interfaces. No source checkout is needed.
To use a later compatible release, set `CLI_AGENT_REQUIREMENT` in .env to an
explicitly pinned package requirement with both extras and rebuild. The previous
`CORE_REF` override is no longer used. The images require package-index access
at build time and the agents need access to the model API.

The default base images are Docker Official Images on Docker Hub. If Docker
Hub is rate-limited or a corporate mirror is required, set
`A2A_BASE_IMAGE_PREFIX` to the trusted registry/repository prefix in `.env`
(e.g. `public.ecr.aws/docker/library`, used by CI). Both stages retain their
original Alpine and Python version tags. No override is needed normally.

## Optional specialist Web UIs (debug profile)

For direct tests of each specialist, start the demo with the debug profile:

```cmd
docker compose --profile debug up --build -d
```

| Service | Web UI | Workspace (read-only) |
| --- | --- | --- |
| `orchestrator` | http://127.0.0.1:8765/ | `workspaces/orchestrator/` |
| `agent-a-ui` | http://127.0.0.1:8767/ | `workspaces/agent-a/` |
| `agent-b-ui` | http://127.0.0.1:8768/ | `workspaces/agent-b/` |

Obtain each UI's own Web-UI Access Token from its logs:

```cmd
docker compose --profile debug logs orchestrator agent-a-ui agent-b-ui
```

Each optional UI is another native cli-agent instance, with the same specialist
configuration, admin policy, read-only OS tools and exact same bind-mounted
workspace as its corresponding A2A server. The knowledge files and
`.cli-agent/project.toml` / system prompt are not copied. Edit the host
workspace to change both instances; restart the relevant services if a
configuration or system prompt was already loaded.

The UI instances have independent conversation histories. They do not expose
or inspect active A2A sessions, do not mount A2A credentials, and use separate
bridge networks. As in the orchestrator, the UI itself listens on loopback
inside its container and is exposed only on the host's loopback at its
advertised port. The native UI may reject `localhost` as a Host header; use
the exact 127.0.0.1 addresses above.

The default `docker compose up -d` does not start the debug services. To stop
only the debug services, keeping the rest of the demo running:

```cmd
docker compose --profile debug stop agent-a-ui agent-b-ui
```

## Adapt this demo to your domain

Copy this entire directory into your project. The Docker and A2A infrastructure
uses fixed technical identities `agent-a` and `agent-b`; these are independent
of the names and skills exposed by the Agent Cards.

| File or directory | What to customize |
| --- | --- |
| `cards/agent-a.toml`, `cards/agent-b.toml` | Domain-specific agent names, descriptions, skills and examples |
| `workspaces/agent-a/`, `workspaces/agent-b/` | Domain-specific knowledge files and `.cli-agent/system.md` instructions |
| `workspaces/orchestrator/` | Optional coordinator-specific context; empty by default |
| `.env` | Model, API key and optional A2A tool aliases |

Replace the example knowledge and make the specialist system prompts refer to
the new files. Keep the workspace-local `.cli-agent/project.toml` if you want to
load those prompts. The general orchestrator discovers capabilities from the
Agent Cards. To give the tools domain-specific names, set the optional aliases
in `.env`, for example:

```dotenv
AGENT_A_NAME=requirements
AGENT_B_NAME=architecture
```

This produces `a2a__requirements__ask` and `a2a__architecture__ask`. Names
must be distinct, start with a lowercase ASCII letter, and contain only
lowercase ASCII letters, digits, underscores or hyphens (1–40 characters).
The defaults when unset or empty are `agent-a` and `agent-b`; `.env.example`
sets `catalog` and `support` for the supplied example. The Agent Cards'
display names and the fixed Docker DNS names, certificate SANs and token
files are independent of these aliases.

After changing aliases, run `docker compose up -d` to apply the new configuration
(no rebuild or certificate rotation required). Compose may also recreate the
specialists. To change only the orchestrator while already-running specialists
continue uninterrupted, run:

```cmd
docker compose run --rm --no-deps config-init
docker compose up -d --no-deps orchestrator
```

The offline
one-shot `config-init` service validates the aliases, renders the admin policy
from `admin-caller.toml`, and publishes it to a dedicated named volume mounted
read-only in the orchestrator. The startup script renders the user config and
verifies the admin bindings before starting cli-agent. The init service has
no access to the model API key or A2A credentials. The aliases change the exact tool approval names.

No infrastructure edits or machine-wide admin policy are needed to change
the domain. There is deliberately no dynamic agent-count configuration.

For a different model provider, see the model and admin policy notes above.
Adjust this README's example questions for your own domain.

If you have the previous version of this demo with `catalog-agent` and
`support-agent`, first run `docker compose down -v` **with the old Compose
file**, before switching to the new version. This deletes the old demo TLS
credentials and tokens; the read-only example workspaces are unaffected.
The new DNS identities need newly generated certificates.

## Example questions (Northtrail fixture)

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
certificates with DNS SANs `agent-a` and `agent-b`. It also
generates independent bearer tokens. Only the public CA and respective
tokens are mounted in the orchestrator; each specialist receives only
its own leaf key, certificate, CA and token. No CA signing key persists.
The native client checks the host allowlist, validates the HTTPS Agent
Cards and uses exact endpoint-bound `a2a.credentials` entries.

The Web UI uses the existing localhost-only raw TCP relay and its own
browser access token; the browser-to-local-UI link is HTTP, while **both
A2A connections and model API calls use HTTPS**. Do not expose this demo
to the public Internet. All long-running agent containers, including the optional debug UIs, run as
an unprivileged user with read-only root filesystems. The two offline init services write only to their
respective named volumes. No sandbox executor is started.

To verify TLS, discovery, rejected anonymous/wrong-peer token requests and
authenticated JSON-RPC without spending model tokens:

```cmd
docker compose exec -T orchestrator python /opt/demo/check-transport.py
```

This checks transport, not LLM delegation quality. Use the example questions
for a live end-to-end test.

```cmd
docker compose --profile debug down
```

Ordinary restarts reuse valid generated credentials. If cert-init finds
incomplete, mismatched or expired credentials, it fails rather than silently
replacing credentials while another service may still be using them. To rotate the CA,
certificates and tokens, stop the stack and remove its named volumes
(explicitly destructive to these demo credentials and the generated admin policy):

```cmd
docker compose --profile debug down -v
docker compose up --build -d
```
