"""End-to-end check of the cli-agent SDK orchestrator and a running A2A server.

Requires a caller model, the native A2A client branch, and the server started
as described in README.md. No peer HTTP request is implemented in this script.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from cli_agent.sdk import AgentBuilder

TOOL_NAME = "a2a__authmanager__ask"
DEFAULT_QUESTION = (
    "Ask the AuthManager agent for its deployment identifier. "
    "Report the answer it returns."
)


async def smoke(args: argparse.Namespace) -> int:
    async def approve(name: str, arguments: dict) -> bool:
        # Deliberate, exact approval for this synthetic fixture's external
        # delegation; never grant a blanket approval on a real workspace.
        return name == TOOL_NAME

    agent = (
        AgentBuilder()
        .with_admin_config(path=args.admin)
        .with_project_config(path=args.config, workspace=args.workspace,
                             tool_allowlist=(TOOL_NAME,), approval_callback=approve)
        .build()
    )
    async with agent:
        result = await agent.ask(args.question)
        print(result.answer)
        delegated = any(
            call.name == TOOL_NAME and call.status == "success"
            for call in result.tool_calls
        )
        if not delegated:
            print("FAIL: no successful native A2A delegation was recorded.")
            return 1
        if args.expect not in result.answer:
            print("FAIL: expected fixture identifier missing from the final answer.")
            return 1
        print("PASS: native A2A delegation and expected remote answer.")
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="Caller config with A2A entry")
    parser.add_argument("--admin", type=Path, required=True, help="Caller admin host allowlist and optional credential binding")
    parser.add_argument("--workspace", type=Path, required=True, help="Separate empty caller workspace")
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--expect", default="NOVA-417")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(smoke(args)))


if __name__ == "__main__":
    main()
