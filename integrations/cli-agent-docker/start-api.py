"""Start the pinned Core API without exposing its service token in logs."""
from __future__ import annotations

import os
import sys
import tempfile
import urllib.request
from pathlib import Path

TOKEN_FILE = Path("/run/cli-agent-api/token")


def publish_token(token: str, target: Path = TOKEN_FILE) -> None:
    # Private initial mode; then group-read only and atomic replacement.
    # A previous service process's token must not be used by a new API.
    with tempfile.NamedTemporaryFile(mode="w", encoding="ascii",
                                     dir=target.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(token)
            handle.flush()
            os.fchmod(handle.fileno(), 0o640)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def healthcheck() -> None:
    token = TOKEN_FILE.read_text(encoding="ascii").strip()
    request = urllib.request.Request(
        "http://127.0.0.1:8765/health",
        headers={"Authorization": f"Bearer {token}"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=3) as response:
        if response.status != 200:
            raise SystemExit(1)


def main() -> None:
    if sys.argv[1:] == ["--healthcheck"]:
        healthcheck()
        return
    import uvicorn
    from cli_agent.interfaces.agent_api import API_HOST, build_parser, build_service, create_app

    args = build_parser().parse_args()
    TOKEN_FILE.unlink(missing_ok=True)
    service = build_service(args)
    publish_token(service.token)
    try:
        uvicorn.run(create_app(service), host=API_HOST, port=args.port,
                    proxy_headers=False, access_log=False, server_header=False)
    finally:
        TOKEN_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
