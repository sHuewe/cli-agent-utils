# cli-agent-utils

Independently installable MCP servers and reusable [cli-agent](https://github.com/sHuewe/cli-agent) flows.

This repository is a **monorepo, not a combined MCP distribution**. Each MCP server has its own `pyproject.toml`, dependencies, console entry points, tests, and security documentation.

## Contents

| Project | Python distribution | Executables |
| --- | --- | --- |
| [Docker Compose MCP](mcp/compose/README.md) | `cli-agent-compose-mcp` | `cli-agent-compose-mcp` |
| [Sandbox Code-Validator MCP](mcp/code-validator/README.md) | `cli-agent-code-validator-mcp` | `cli-agent-code-validator-mcp`, `cli-agent-dependency-cache` |
| [Agent Skills](skills/) | Not a Python package | Reusable skill scripts and guidance |
| [Flows](flow/) | Not a Python package | TOML workflows and prompts |

The legacy Python build/start validator and its `validate_python_project` tool have been **removed**. The Code-Validator supports Python tests and Java builds/tests but does not duplicate that legacy Python application-start functionality.

## Install one server only

From a checkout, install only the approved server into an isolated environment:

```bash
pipx install ./mcp/compose
# or
pipx install ./mcp/code-validator
```

From GitHub, pin a reviewed commit or tag:

```bash
pipx install "git+https://github.com/sHuewe/cli-agent-utils.git@<reviewed-ref>#subdirectory=mcp/compose"
pipx install "git+https://github.com/sHuewe/cli-agent-utils.git@<reviewed-ref>#subdirectory=mcp/code-validator"
```

Only the selected distribution and its declared dependencies are installed. The Git client may nevertheless **fetch the complete repository**. For strict enterprise artifact review, publish and approve each project's wheel separately. Software installation does not itself authorize running Docker or MCP tools.

The Compose executable is unchanged; the Test Validator executable was renamed to `cli-agent-code-validator-mcp` (the legacy `cli-agent-python-validator-mcp` remains removed). Its dependency-preparation command is now `cli-agent-dependency-cache` (previously `cli-agent-test-cache`); `prepare-python` must still run within WSL using Linux Python when applicable.

## Development

The root `pyproject.toml` defines an optional, non-installable **uv workspace**. It is not a metapackage that installs every MCP:

```bash
uv sync --all-packages
uv run --all-packages pytest mcp/
```

You can also develop and test each distribution without uv (run in separate virtual environments):

```bash
python -m pip install -e "./mcp/compose[dev]"
python -m pytest mcp/compose/tests
```

```bash
python -m pip install -e "./mcp/code-validator[dev]"
python -m pytest mcp/code-validator/tests
```

The GitHub Actions workflow tests each distribution in a **fresh, isolated** environment to catch missing or accidental cross-package dependencies.

## Workflows

`flow/` remains a collection of self-contained cli-agent flow-runner configurations and prompts, including `flow/okf/`. It is not a Python package and is not installed with an MCP server.

Source Knowledge, OKF v4 and RAG Golden Generator support a separate shared checkout via `cli-agent-flow run flow/.../flow.toml --flow-root /path/to/cli-agent-utils --workspace /path/to/project` (requires cli-agent PR #346). Project-specific parameters are passed with `--input`, `--input-json` or `--input-file`; generated data/checkpoints remain in the project workspace. See the respective READMEs for actual entry points and defaults. Older OKF flows retain their existing workspace-local configuration conventions.

See [architecture, packaging and migration](docs/architecture.md), the [Compose README](mcp/compose/README.md), the [Code-Validator documentation](mcp/code-validator/README.md), and the [Code-Validator Docker image guide](mcp/code-validator/docs/images.md).

## Integrations

- [Unified cli-agent Docker Compose demo](integrations/cli-agent-docker/README.md): native Web UI, assistant-ui via AG-UI, HTTPS MCP, skills, remote sandbox and security audit with one start command.
- [Google ADK A2A interoperability demo](integrations/google-adk-a2a/README.md): native remote-agent smoke test and general chat UI using cli-agent as a knowledge specialist.
- [Standalone cli-agent application (pip)](integrations/cli-agent-standalone/README.md): pip-installed dependencies using the local package index, dedicated virtual environment, separate workspace and Windows/Linux launchers without Docker.
- [Standalone cli-agent application (uv)](integrations/cli-agent-uv/README.md): shared lockfile and frozen installs, including a workflow for approved company package indexes.
- [Native cli-agent A2A interoperability demo](integrations/cli-agent-a2a/README.md): two cli-agent instances with native delegation and a trace-verified SDK smoke test.
- [Reusable three-agent A2A Compose template](integrations/cli-agent-a2a/compose-demo/README.md): native Web UI with two TLS-authenticated specialists; change the Agent Cards and workspaces to adapt the domain.
- [Pydantic AI ↔ cli-agent A2A Compose demos](integrations/pydantic-ai-a2a/README.md): cross-framework direct Message and Task interoperability in both directions.
