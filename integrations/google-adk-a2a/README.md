# Google ADK → cli-agent A2A interoperability demo

Experimental integration with the published cli-agent `1.1.0rc7` release candidate
([A2A implementation PR #359](https://github.com/sHuewe/cli-agent/pull/359)). The caller uses Google's native
`RemoteA2aAgent` with the official A2A Python SDK 1.x; there is no hand-built
JSON-RPC client, MCP proxy or dependency on cli-agent's Python internals.

Two modes:
- `smoke.py`: run the remote agent directly through an ADK runner, no
  orchestrator API key needed. The cli-agent server still needs its own model.
- `adk web`: a real general chat agent decides when to delegate to the
  cli-agent specialist. Its model is accessed through OpenRouter via LiteLLM.

## 1. Start the server (separate environment)

Use Python 3.13 or a supported Python version. In the separate server environment
install `python -m pip install "shuewe-cli-agent[a2a]==1.1.0rc7"` (add rag extra if needed).
No cli-agent source checkout is required. Use an existing working cli-agent
model config. See [server docs](https://github.com/sHuewe/cli-agent/blob/v1.1.0rc7/docs/a2a-server.md).
Do not reuse the ADK environment for this installation.

For local testing, use the explicit loopback-only HTTP mode. Generate a
dedicated bearer token outside the served workspace and knowledge/context
directories. Run from this integration directory (PowerShell):

```powershell
New-Item -ItemType Directory -Force .private
python -c "import secrets; from pathlib import Path; Path('.private/token.txt').write_text(secrets.token_hex(32), encoding='utf-8')"
```

With the server environment activated (replace the config path):

```powershell
cli-agent-a2a-server `
  --config "C:\path\to\cli-agent-config.toml" `
  --card agent-card.toml `
  --workspace fixture `
  --with-os-read --add-file-context README.md `
  --host 127.0.0.1 --port 8443 `
  --allow-insecure-localhost `
  --token-file .private/token.txt
```

No certificate is required for this mode. HTTP is restricted to the literal
loopback IP and is not encrypted. Never expose this listener through a tunnel
or proxy. Keep the token private and protect it with OS permissions.

For HTTPS instead, omit `--allow-insecure-localhost`, provide
`--tls-cert` and `--tls-key` and configure the client with an HTTPS origin and
a trusted CA or server certificate (see server docs). Network endpoints require
HTTPS. The bearer token is required in both modes.

Use a dedicated config without unrelated knowledge/MCP/skills for the fixture.
For real AuthManager questions change the workspace and config to your actual
project and configured OKF knowledge. Remove or adapt the README context if
appropriate. Start with read-only permissions. Add exact tool preapprovals
only when necessary; no write access or blanket auto-approval is required.
The sample card is descriptive only and does not grant capabilities.

## 2. Install the independent ADK client

In a second terminal, from `integrations/google-adk-a2a`:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:A2A_ORIGIN = "http://127.0.0.1:8443"
$env:A2A_TOKEN_FILE = (Resolve-Path .private/token.txt).Path
```

On POSIX use `source .venv/bin/activate` and
`export A2A_ORIGIN=http://127.0.0.1:8443`,
`export A2A_TOKEN_FILE="$PWD/.private/token.txt"`.
For HTTPS set `A2A_ORIGIN` to the HTTPS origin and, for a private CA or
self-signed certificate, `A2A_CA_FILE` to the trusted certificate path.
Certificate verification is never disabled. The HTTP client rejects redirects,
ignores proxy env variables and only sends credentials to the configured endpoint.
Cleartext origins other than the literal loopback addresses are rejected.

## 3. Direct interoperability smoke test

```sh
python smoke.py "What is the deployment identifier of this AuthManager fixture?" --expect NOVA-417
```

The expected value is intentionally not present in the question. This checks
card discovery, transport, bearer auth, A2A SDK request/response conversion and
remote answer delivery. The optional expected substring additionally checks
the fixture's knowledge; it is not a full semantic benchmark. A protocol
failure or absent expected text produces a nonzero exit status.

## 4. Real chat agent (ADK web UI)

The general chat agent uses OpenRouter through LiteLLM by default. LiteLLM
is included in `requirements.txt`; neither a Gemini key nor Google Cloud
credentials are required. The server continues to use its own cli-agent
model configuration independently.

Set `OPENROUTER_API_KEY` securely in the client environment (do not commit it
or put it in the server workspace). The default model is
`openai/gpt-oss-120b`. Override with any available OpenRouter model ID that
supports tool calling, for example:

```sh
export ADK_MODEL=openai/gpt-oss-120b
```

PowerShell: `$env:ADK_MODEL = 'openai/gpt-oss-120b'`. The code adds the
LiteLLM `openrouter/` prefix automatically; an already prefixed ID is also
accepted. Set the API key before starting the UI.

```sh
adk web --host 127.0.0.1 --port 8000 .
```

Open http://127.0.0.1:8000, select `authmanager_chat` and try independent
fresh sessions:
1. "What is 6 times 7?" — local response, no remote agent needed.
2. "What is the deployment identifier of this AuthManager fixture?" —
   delegation to `authmanager_knowledge`, expect NOVA-417.
3. "Which endpoint verifies a session in AuthManager?" — expect
   /session/verify.
4. With the actual AuthManager knowledge configured, ask a technical
   question and verify the source references.

Inspect the ADK event trace and cli-agent server logs to confirm actual
delegation, not just a plausible answer. Start a new UI session for each
case; ADK can transfer subsequent turns to a previously selected subagent.

## Scope / limitations

The server implements only A2A 1.0 blocking text messages (no task or context
IDs, streaming, extensions or remote tool approval). ADK's legacy conversion
path is selected specifically to avoid the ADK-specific extension; the
installed A2A SDK is still 1.x. No protocol translation is performed. If the
native SDK sends unsupported fields or cannot consume a direct Message
response, report that as an interoperability finding rather than rewriting the
wire payload. The test intentionally does not send local secrets or project
contents to the orchestrator other than the delegated text and answer; select
approved model providers for confidential knowledge.

This is a manual integration example, not part of the utils root dependency
set or regular offline CI. Dependency installation, a live model-backed run
and browser delegation must be verified in the target environment.
