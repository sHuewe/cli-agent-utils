# Native cli-agent Web UI in Docker Compose (experimental)

Single-user local smoke test of the embedded Web UI on Docker's normal bridge
network. No host networking, no Docker socket, no nested Docker and no sandbox.
The agent still binds to 127.0.0.1:8765. A second container provides a small
Streamable HTTP MCP server on 127.0.0.1:8001. Both containers share the
MCP service's network namespace on the Compose bridge (not the host network).
A separate OpenTelemetry Collector receives security audit records via HTTPS.
A one-shot offline initialization service generates the demo TLS certificates.

```text
Browser http://127.0.0.1:8765
  -> Docker published port 127.0.0.1:8765:8766
  -> socat 0.0.0.0:8766 (raw TCP)
  -> cli-agent 127.0.0.1:8765
       -> Demo MCP http://127.0.0.1:8001/mcp
       -> Audit Collector https://audit-collector:4318/v1/logs
```

The `demo-mcp` service owns the shared network namespace and therefore
declares the UI port mapping. `cli-agent` uses
`network_mode: "service:demo-mcp"` and starts only after the MCP listener
passes its health check. This avoids changing cli-agent's deliberate policy
that unencrypted HTTP is accepted only for loopback hosts. A regular
service-name URL such as http://demo-mcp:8001/mcp would be rejected even
with an admin host allowlist. Independent network namespaces would require
HTTPS and a trusted server certificate for the MCP endpoint.

Only network isolation is shared; the containers have separate filesystems,
users and process namespaces. No workspace or OpenRouter credential is
passed to the MCP service. The MCP port is not published to the host.
Treat the two services as mutually trusted for network access.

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

## Windows checkout troubleshooting

If a container reports `exec /usr/local/bin/generate-audit-certs: no such file or directory`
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
If recreating the namespace-owning service, recreate both containers
together (e.g. `docker compose down`, then `docker compose up --build`).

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

`audit-cert-init` generates a dedicated CA and a server certificate with
DNS SAN `audit-collector` (valid for 365 days). It runs without a network,
writes the public CA into the `audit-ca` named volume and the collector
certificate and private key into the separate `audit-server-tls` volume.
The temporary CA signing key is not retained. The collector runs as a
non-root user and its key is readable only by that identity; cli-agent
mounts only the public CA read-only. No certificates or keys are committed.
Existing valid material is reused on subsequent starts. Invalid, missing
or expired material in a partially populated volume fails closed.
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
  endpoints still require HTTPS. The demo HTTP MCP is permitted via the loopback host allowlist; other
  MCP hosts and web access, sandbox and telemetry are disabled. Rebuild
  after editing the admin policy. The remote audit exporter is enabled
  with its existing dedicated `security_audit.remote.ca_file` option.
- `WORKSPACE_DIR`: host directory mounted at /workspace.
- `CLI_AGENT_REQUIREMENT`: optional build override for an explicitly pinned
  PyPI version. The default is `shuewe-cli-agent[web]==1.1.0rc3`, which
  includes the fixed UI port and the host-scoped TLS trust feature. No Git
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
boundary. The two containers also share loopback access; this example is not
an isolation boundary between mutually untrusted services. No Docker build,
end-to-end MCP call, live OpenRouter request or real collector ingestion has
been validated here.
