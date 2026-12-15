# Native cli-agent → cli-agent A2A demo

Use two cli-agent instances, one general caller and one AuthManager knowledge
specialist. The caller's model invokes `a2a__authmanager__ask` directly; no MCP
proxy or Google ADK is required. The server independently handles knowledge and
local access, and returns a direct A2A 1.0 Message. Both instances use their
own model configuration.

Install the [experimental client branch](https://github.com/sHuewe/cli-agent/tree/feature/a2a-client-v1)
in a Python environment, including the server extra:

    python -m pip install -e ".[a2a]"

Run the install in the cli-agent checkout, not in this utils checkout.
The examples below use PowerShell and the same synthetic knowledge fixture
as the [Google ADK demo](../google-adk-a2a/README.md). Run from this directory.
Use actual absolute locations for the example config/workspace placeholders.

## 1. Start the specialist

Generate a dedicated high-entropy token file in a private directory outside
both workspaces and outside the repository. Protect it with OS permissions.
For example (PowerShell):

```powershell
$privateDir = Join-Path $env:LOCALAPPDATA "cli-agent-a2a-demo"
New-Item -ItemType Directory -Force $privateDir
$tokenFile = Join-Path $privateDir "token.txt"
python -c "import secrets,sys; from pathlib import Path; Path(sys.argv[1]).write_text(secrets.token_hex(32), encoding='ascii')" $tokenFile

cli-agent-a2a-server `
  --config "C:\path\to\specialist-config.toml" `
  --card ../google-adk-a2a/agent-card.toml `
  --workspace ../google-adk-a2a/fixture `
  --with-os-read --add-file-context README.md `
  --host 127.0.0.1 --port 8443 --allow-insecure-localhost `
  --token-file $tokenFile
```

The server uses the ordinary system admin policy and its own working model
config. No write permission or external tools are necessary. Check that the
specialist config has no unrelated A2A agent selection (avoid delegation
cycles) and does not include unrelated MCP servers or skills.

The explicit loopback HTTP mode is only for local testing. For real deployments
use HTTPS, trusted certificate(s), and the exact HTTPS URLs on both sides.
Do not expose an HTTP loopback listener externally.

## 2. Configure the caller

In another terminal, copy an existing working caller model config to a
separate file and append [client-a2a.example.toml](client-a2a.example.toml).
Merge [admin-a2a.example.toml](admin-a2a.example.toml) into your machine-wide
admin config, retaining existing model/MCP/web policy. Alternatively, for
the SDK smoke test only, merge it into a separate SDK admin policy file.
Never store the token value in either file.

Set this environment variable only in the caller's process environment:

```powershell
$env:AUTHMANAGER_A2A_TOKEN = (Get-Content -Raw (Join-Path $env:LOCALAPPDATA "cli-agent-a2a-demo/token.txt")).Trim()
```

Create a separate, empty caller workspace that cannot see the specialist's
fixture. Do not copy the deployment identifier into its system prompt,
context, or question. From that workspace run the normal interactive CLI:

```powershell
cli-agent --config "C:\path\to\caller-config.toml"
```

Ask: "Ask the AuthManager agent for its deployment identifier."
Approve the exact external A2A call when prompted. The caller should report
NOVA-417, which only appears in the remote fixture, not the question.

For a noninteractive one-shot call, use
`--approve-tool a2a__authmanager__ask` (this grants all arguments to this
exact peer for the current process). Do not use blanket approval.

## 3. SDK smoke test

Run this script from the integration directory with the cli-agent environment
active, the same caller bearer environment variable, and server still running:

```powershell
python smoke.py `
  --config "C:\path\to\caller-config.toml" `
  --admin "C:\ProgramData\cli-agent\admin_config.toml" `
  --workspace "C:\path\to\empty-caller-workspace"
```

Unlike checking the final answer alone, the smoke test requires the caller's
structured tool trace to record a successful native A2A tool invocation as
well as the expected answer. It exits nonzero on failure. The default expected
identifier is NOVA-417. The caller receives approval only for the exact demo
A2A tool and its Flow/SDK allowlist suppresses other tools. This is a manual
live-model integration test, not a hermetic semantic benchmark. The core
repository has separate deterministic protocol/approval tests.

After testing, stop the server, remove the caller environment variable, and
delete or securely store the token file.
