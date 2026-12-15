# Native cli-agent Web UI in Docker Compose (experimental)

Single-user local smoke test of the embedded Web UI on Docker's normal bridge
network. No host networking, no Docker socket, no nested Docker and no sandbox.
The agent still binds to 127.0.0.1:8765. A second container provides a small
Streamable HTTP MCP server over HTTPS at https://demo-mcp:8001/mcp.
All services have independent network namespaces on the Compose bridge.
A separate OpenTelemetry Collector receives security audit records via HTTPS.
A one-shot offline initialization service generates a shared demo CA and
separate server certificates and private keys.

```text
Browser http://127.0.0.1:8765
  -> Docker published port 127.0.0.1:8765:8766
  -> socat 0.0.0.0:8766 (raw TCP)
  -> cli-agent 127.0.0.1:8765
       -> Demo MCP https://demo-mcp:8001/mcp
       -> Audit Collector https://audit-collector:4318/v1/logs
```

The `cli-agent` service owns the UI port mapping. It starts after the MCP
server passes a hostname-verifying TLS health check. The agent's
administrator-configured host-specific trust rule permits the demo CA only
for `demo-mcp`, using exclusive CA trust. The collector continues to use its
dedicated audit CA configuration.

No workspace or OpenRouter credential is passed to the MCP service. Neither
the MCP nor the collector port is published to the host. The MCP server
keeps DNS-rebinding protection enabled, accepts only the expected Host
header and rejects browser Origin headers. HTTPS authenticates the server,
not the client; only trusted containers belong on this demo bridge.

The HTTP Host and Origin are not rewritten. Use **127.0.0.1**, not localhost,
and keep the host port equal to the agent port (8765). The existing browser
token and tab lease are still required.

## Start

From this directory, create the workspace (or set WORKSPACE_DIR to an existing
directory), and supply your own OpenRouter key. On Windows CMD:

```cmd
mkdir workspace
copy .env.example .env
notepad .env
docker compose up --build
```

On Linux/macOS:

```sh
mkdir -p workspace
cp .env.example .env
# Edit .env and set OPENROUTER_API_KEY, or export it in the shell.
docker compose up --build
```

The process runs as UID/GID 10001. On Linux, ensure the selected workspace
is readable and writable by that identity (e.g. for a newly created dedicated
demo workspace: `sudo chown 10001:10001 workspace`). Do not recursively change
ownership of an existing project. Docker Desktop bind-mount permissions depend
on the host sharing configuration. The workspace mount is writable for
session persistence; the agent's built-in OS tool is read-only by default.
Change the Compose command to ["--with-os-write"] only if explicitly desired.

Open http://127.0.0.1:8765/ in your host browser and use the access token printed
by cli-agent. Alternatively append #token=<printed-token> to that URL.
The automatic browser launch inside the container is not relied on.
Stop with Ctrl+C / `docker compose down`.

### Upgrade from the shared-network demo

The old audit-only CA signing key was deliberately discarded. To issue both
server certificates, rotate the three demo TLS volumes once:

```cmd
docker compose down --remove-orphans -v
docker compose up --build
```

This removes the old initialization container and certificate material, not
the host workspace or `.env`. Use the same Compose project name as before.

## Windows checkout troubleshooting

If a container reports `exec /usr/local/bin/generate-demo-certs: no such file or directory`
(or the same error for `start-cli-agent`), a CRLF shell-script shebang
may be the cause. The demo's Git attributes enforce LF for shell scripts,
and both Dockerfiles normalize line endings and check shell syntax during
the build, even when the checkout uses CRLF. After updating the repository:

```cmd
docker compose down
docker compose up --build
```

There is no need to remove the certificate volumes for this error.

## Demo MCP

The standalone Python server in `demo-mcp/` uses the official MCP SDK
(FastMCP, Streamable HTTP, stateless mode). It is started automatically by
`docker compose up --build` and provides two deterministic tools:

| Tool | Purpose |
| --- | --- |
| `add` | Add two integers |
| `get_demo_inventory` | Return a small fixed inventory as structured data |

Try these prompts in the Web UI:

- "Use the demo MCP server to add 17 and 25."
- "Use the demo MCP inventory tool and summarize the available items."

Approve the tool call if prompted. No automatic MCP approvals are configured.
Check `docker compose logs -f demo-mcp` for MCP requests.
The server uses Uvicorn TLS directly; no separate proxy or shared network
namespace is needed.

## Remote security audit

The official OpenTelemetry Collector (version pinned in Compose) accepts
OTLP/HTTP JSON on its internal HTTPS endpoint at
`https://audit-collector:4318/v1/logs`. Its debug exporter prints the
received records, including the original compact audit JSON in the log
body. No collector port is published. No tracing extra or OTEL environment
variables are required; regular telemetry remains disabled.

```sh
docker compose logs -f audit-collector
```

Try an approved and a denied demo MCP tool call in the UI. Compare the
collector output (scope `cli-agent.security-audit`, service `cli-agent`)
with the local audit events in `docker compose logs cli-agent`. Look for
connection, approval and tool execution outcomes, runtime ID and sequence
number. These are metadata-only security events, not prompts or tool outputs.

To test a collector outage while the agent is running:

```sh
docker compose stop audit-collector
# Invoke a demo MCP tool in the UI; the agent should keep working.
docker compose logs cli-agent
docker compose start audit-collector
# Invoke another tool to check that new events arrive.
```

The sender uses best-effort delivery: failed batches are not retried, and
records may be lost. Local stderr output is independent. A startup probe
sends an empty OTLP request over verified HTTPS before the agent launches;
it warns and proceeds if the collector is unavailable. The probe is not an
audit event and does not guarantee delivery.

### Demo TLS

`cert-init` (built from the existing `audit-certs/` directory) generates a
dedicated CA and two server certificates, with DNS SANs `audit-collector`
and `demo-mcp` (valid for 365 days). It runs without a network and writes
the public CA into `audit-ca`. Each server receives only its own private
key and certificate through `audit-server-tls` or `mcp-server-tls`, mounted
read-only and readable by the corresponding non-root service UID. The agent
and MCP TLS health check receive the public CA read-only. The temporary CA
signing key is not retained. Existing valid material is reused; missing,
mismatched or expired certificate material fails closed.
To rotate the demo certificates, stop the entire stack and remove its named
volumes (only demo TLS material in this Compose project):

```sh
docker compose down -v
docker compose up --build
```

The mounted workspace is a host bind mount and is not removed by this command.
Do not reuse the demo CA or certificates in production. This test collector
has no client authentication or durable log storage; only attach trusted
containers to the Compose network. Docker logs follow the local logging
driver's retention policy. Production requires authenticated ingestion,
restricted network access, retention and monitoring.

## Configuration

- `MODEL_NAME`: OpenAI-compatible model identifier (default `openai/gpt-oss-120b`).
- `MODEL_URL`: OpenAI-compatible API base URL (default
  `https://openrouter.ai/api/v1`).
- `config.toml`: read-only configuration template. The entrypoint renders
  both environment values into a private temporary TOML file at startup;
  no image rebuild is required when changing them. The API key remains in
  OPENROUTER_API_KEY, not in the generated file. Project configuration
  can still apply as in normal CLI use.
- `admin_config.toml`: root-owned policy baked into the image, allows only
  openrouter.ai for the model endpoint and the selected credential variable.
  To use a different model host, explicitly update both
  `network.model_allowed_hosts` and the matching `[[model.credentials]]`
  host in this file, then rebuild the image. Only supply a key intended for
  that provider in OPENROUTER_API_KEY. The environment URL does not grant
  network or credential permissions automatically. Non-loopback model
  endpoints still require HTTPS. The demo HTTPS MCP is permitted via the exact host allowlist and an exclusive
  `[[network.tls_trust]]` rule for `demo-mcp`; other MCP hosts and web access,
  sandbox and telemetry are disabled. Rebuild
  after editing the admin policy. The remote audit exporter is enabled
  with its existing dedicated `security_audit.remote.ca_file` option.
- `WORKSPACE_DIR`: host directory mounted at /workspace.
- The repository `skills/` directory is bind-mounted read-only at
  `/opt/cli-agent-utils/skills` in the agent service. The mounted config
  enables skill discovery from that path. Skills are activated as needed;
  the ordinary Compose stack does not authorize sandbox script execution.
- `CLI_AGENT_REQUIREMENT`: optional build override for an explicitly pinned
  PyPI version. The default is `shuewe-cli-agent[web]==1.1.0rc5`, which
  includes the fixed UI port, host-scoped TLS trust, manual token entry and
  the Web UI/API security-audit initialization fix. No Git
  checkout or source installation is required. Remove any previous Git-based
  override from your shell or `.env` before rebuilding. To select a later
  published version, set `CLI_AGENT_REQUIREMENT=shuewe-cli-agent[web]==<version>`
  and run `docker compose up --build`.

For example, set the following in `.env` and recreate the agent container:

```dotenv
MODEL_NAME=openai/gpt-oss-120b
MODEL_URL=https://openrouter.ai/api/v1
```

```sh
docker compose up -d
```

Changing these values on the same permitted host does not require
`--build`. A different host requires the explicit administrative changes
described above and `docker compose up --build -d`.

The API key is injected at runtime, never passed to the image build. .env and
workspace are excluded from Git and the build context. Treat .env, container
inspection access and token-bearing logs as sensitive. Do not expose the port
to other hosts. Other containers on the same reachable bridge can reach the
socat listener; do not attach untrusted containers to this project's network.
Use a recent Docker Engine (28+ for the localhost publishing fix).

This is a demo, not an approved multi-user or remote deployment. It does not
change cli-agent's security model. The forwarder intentionally exposes a
container-internal TCP listener, so the Docker network is part of the trust
boundary. Independent network namespaces do not make a shared bridge safe
for untrusted services. This HTTPS MCP revision has not been validated with
a full Docker build and end-to-end MCP call.

## Optional remote Python sandbox (experimental)

The normal Compose setup remains unchanged (sandbox disabled, no Docker
socket). To enable the experimental HTTPS sandbox executor, use the additional
Compose file. Both the agent and executor install the same published PyPI
version, `shuewe-cli-agent[web]==1.1.0rc5`, which includes remote sandbox
support. To select a later compatible version, set
`SANDBOX_CLI_AGENT_REQUIREMENT=shuewe-cli-agent[web]==<published-version>`
in .env and rebuild both images. Remove any previous source archive override.
No Git installation is required; the ordinary demo also installs RC5 from PyPI.

```cmd
docker compose down
docker compose -f compose.yaml -f compose.sandbox.yaml up --build
```

The existing MCP/collector certificates and workspace remain intact. A separate
one-shot initializer creates a sandbox-only CA, server keypair and random
bearer token; these are stored in three additional named volumes. The agent
receives only the CA and bearer read-only, not the server private key.
The executor uses an internal Compose network shared only with the agent.
There is no published executor port, no API key or workspace mount and no
Docker socket in the agent.

**Important:** the executor itself receives the host Docker socket
(`/var/run/docker.sock`) and runs with daemon access equivalent to full
control of that daemon. Do not run this demo on a sensitive host. Docker
Desktop must use Linux containers and expose its usual Linux daemon socket
to containers. This is not Docker-in-Docker; each job is a fresh sibling
container on the existing daemon. A read-only socket bind would not make
daemon access read-only. Compromise of the executor can compromise the
daemon; this is not a production or multi-tenant deployment.

The server resolves its own preloaded `python:3.13-slim` tag to an immutable
local image ID at startup. Client-supplied image IDs, extra Docker flags and
unsupported interpreters are rejected. The `python` profile supports offline
and Docker bridge networking; the old `python-offline` profile remains
strictly offline. Both use the same image and limits: at most one concurrent
execution, 60 seconds, 512 MB RAM, one CPU, 64 PIDs and 64 MB per tmpfs mount.
The Core's existing Docker isolation and cleanup are reused (non-root,
read-only root, no host mounts, bounded TAR transfer). Standard library
Python only; no extra dependencies.

Skill mapping and per-skill network authorization live exclusively in the
cli-agent's baked-in `admin_config.sandbox.toml`, just as for local Docker:

```toml
[sandbox]
enabled = true
backend = "remote"
code_interpreter = "python"
network_enabled_skills = ["table-tennis"]

[sandbox.skills]
table-tennis = "python"
```

The existing `sandbox.runtimes.python` maps to the executor's `python` profile.
This snippet is illustrative; do not replace the other required config tables.
The cli-agent requires exact-tool approval for network-enabled installed
script calls (including offline calculations for that skill) and disallows
generated code for the network-enabled skill. General generated Python
remains offline. Remove the skill from `network_enabled_skills` and rebuild
the agent to return it to offline execution without changing the mapping.

The executor validates the requested network mode against its profile policy
and rejects network-enabled generated main.py executions. It does not maintain
a second skill allowlist. It trusts the authenticated cli-agent for installed
script provenance and approvals; a script path is not a proof of provenance.
Keep its bearer credential private. Docker bridge networking is not a
destination allowlist: enabled scripts can access reachable external and
internal hosts. The agent's model/MCP/web allowlists do not govern that
traffic; use external egress restrictions as appropriate.

Skill files are read-only in the agent; the executor receives a bounded
skill snapshot per call, not the host bind mount. Additional skills are
discoverable from the mount but need an explicit administrator runtime mapping
and, if necessary, a network grant. Offline describes the job, not the
HTTPS transfer from the agent.

Try in the Web UI: "Use agent__execute_code with Python to calculate
sum(range(1001)) and save the result to /output/result.txt. Publish the
artifact for download." The expected number is 500500. Observe the service
and security logs with:

```cmd
docker compose -f compose.yaml -f compose.sandbox.yaml logs -f sandbox-executor cli-agent audit-collector
```

To exercise an installed skill, ask in a fresh session: "Aktiviere den
Skill table-tennis und berechne mit dessen installiertem Skript die
Siegwahrscheinlichkeit für TTR 1200 gegen 1300." Check the tool trace for
`skill__table-tennis__execute_script` (or its configured typed binding, if
one is configured), with `scripts/tt.py` and the `win-probability` command.
The expected probability is about 17.73 percent. Approve the installed-script
tool when prompted; the network grant is per skill, not per subcommand.
Then try "Aktiviere table-tennis und suche mit dem installierten Skript den
Verein FC Pech in myTT." Approve the call and inspect its actual tool result.
Live access depends on Docker networking and the external service.
Verify separately that a general agent__execute_code HTTPS request fails
because its job remains offline.
Keep the checked-out skill tree free of local caches, hidden files or links
that the Core rejects when creating the skill snapshot.

The overlay builds a separate agent image using `admin_config.sandbox.toml`.
If using a custom model host, apply your administrative allowlist changes to
that file as well. Project settings and model environment variables still work.
To stop the experiment (preserve the certificates):

```cmd
docker compose -f compose.yaml -f compose.sandbox.yaml down --remove-orphans
```

To rotate only sandbox certificates/authentication, stop the stack first,
then remove the three project-prefixed sandbox volumes (default project name
cli-agent-docker):

```cmd
docker volume rm cli-agent-docker_sandbox-ca cli-agent-docker_sandbox-server-tls cli-agent-docker_sandbox-auth
```

Do not remove the ordinary audit or MCP TLS volumes for this migration.
The new executor has not been validated with an actual Docker daemon in this PR.
