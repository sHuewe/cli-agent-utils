# Native cli-agent Web UI in Docker Compose (experimental)

Single-user local smoke test of the embedded Web UI on Docker's normal bridge
network. No host networking, no Docker socket, no nested Docker and no sandbox.
The agent still binds to 127.0.0.1:8765 inside the container.

```text
Browser http://127.0.0.1:8765
  -> Docker published port 127.0.0.1:8765:8766
  -> socat 0.0.0.0:8766 (raw TCP)
  -> cli-agent 127.0.0.1:8765
```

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

## Configuration

- `config.toml`: OpenAI-compatible OpenRouter endpoint, model
  `openai/gpt-oss-120b` (change as needed), key from OPENROUTER_API_KEY.
  Mounted read-only. Project configuration can still apply as in normal CLI use.
- `admin_config.toml`: root-owned policy baked into the image, allows only
  openrouter.ai for the model endpoint and the selected credential variable.
  External MCP/web access, sandbox and telemetry are disabled. Rebuild after
  editing the admin policy.
- `WORKSPACE_DIR`: host directory mounted at /workspace.
- `CLI_AGENT_REQUIREMENT`: optional build override. The current default pins
  the reviewed source commit of PR #353 (fixed UI port). Published 1.1.0rc1
  does not contain that flag. Once a later release includes it, set this to
  `shuewe-cli-agent[web]==<version>` and rebuild.

The API key is injected at runtime, never passed to the image build. .env and
workspace are excluded from Git and the build context. Treat .env, container
inspection access and token-bearing logs as sensitive. Do not expose the port
to other hosts. Other containers on the same reachable bridge can reach the
socat listener; do not attach untrusted containers to this project's network.
Use a recent Docker Engine (28+ for the localhost publishing fix).

This is a demo, not an approved multi-user or remote deployment. It does not
change cli-agent's security model. The forwarder intentionally exposes a
container-internal TCP listener, so the Docker network is part of the trust
boundary. No Docker build or live OpenRouter request has been validated here.
