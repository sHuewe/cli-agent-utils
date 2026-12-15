"""Experimental, authenticated Python sandbox executor.

Only this service has a Docker socket. The job containers never do.
The server owns the profile, image selection and maximum resource limits.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from cli_agent.sandbox.protocol import (
    MAX_WIRE_BYTES, SCHEMA, decode_files, parse_wire, result_payload,
    validate_argv, wire_json,
)
from cli_agent.sandbox.runtime import DockerBackend, SandboxError, SandboxRuntime, safe_relative_path
from cli_agent.settings.sandbox_config import RuntimeConfig

PROFILE = "python"
# Preserve the original strictly offline profile for existing clients.
PROFILE_NETWORK_MODES = {PROFILE: (False, True), "python-offline": (False,)}
IMAGE_TAG = "python:3.13-slim"
INTERPRETER = "/usr/local/bin/python"
LIMITS = {"timeout_seconds": (1, 60), "memory_mb": (64, 512),
          "cpus": (0.1, 1.0), "pids": (8, 64), "storage_mb": (16, 64)}


def authorize_request(value: dict, image_id: str):
    if (set(value) != {"schema", "profile", "argv", "files", "network_enabled", "limits"}
            or value["schema"] != SCHEMA
            or not isinstance(value["profile"], str)
            or value["profile"] not in PROFILE_NETWORK_MODES
            or type(value["network_enabled"]) is not bool
            or value["network_enabled"] not in PROFILE_NETWORK_MODES[value["profile"]]):
        raise SandboxError("Unsupported sandbox execution policy.")
    limits = value["limits"]
    if not isinstance(limits, dict) or set(limits) != set(LIMITS):
        raise SandboxError("Invalid resource limits.")
    for key, (low, high) in LIMITS.items():
        limit = limits[key]
        allowed = (int, float) if key == "cpus" else (int,)
        if type(limit) not in allowed or not low <= limit <= high:
            raise SandboxError("Resource request exceeds server profile.")
    argv = validate_argv(value["argv"])
    if (len(argv) < 4 or argv[:3] != [INTERPRETER, "-B", "-u"]
            or not argv[3].startswith("/work/") or len(argv[4:]) > 64
            or any(len(arg) > 4096 for arg in argv[4:])):
        raise SandboxError("Unsupported interpreter command.")
    script = safe_relative_path(argv[3][len("/work/"):])
    if script != "main.py" and not script.startswith("skill/scripts/"):
        raise SandboxError("Unsupported script location.")
    # Defense in depth: generated source is always offline. The authenticated
    # cli-agent is trusted to enforce installed-script provenance and approval;
    # a path prefix alone cannot establish that the submitted bytes are trusted.
    if value["network_enabled"] and not script.startswith("skill/scripts/"):
        raise SandboxError("Network access requires an installed skill script.")
    files = decode_files(value["files"])
    if script not in files:
        raise SandboxError("Script missing from explicit inputs.")
    runtime = RuntimeConfig(name=value["profile"], image=image_id,
                            network_enabled=value["network_enabled"], **limits)
    return runtime, argv, files


@asynccontextmanager
async def lifespan(app):
    token = Path("/auth/token").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise RuntimeError("Invalid executor authentication configuration.")
    backend = DockerBackend("/usr/bin/docker")
    inspected = await asyncio.wait_for(
        backend.command("image", "inspect", IMAGE_TAG, limit=1_000_000), timeout=15,
    )
    if inspected.code:
        raise RuntimeError("Approved runtime image is missing.")
    image = json.loads(inspected.stdout)
    if not isinstance(image, list) or len(image) != 1:
        raise RuntimeError("Unexpected image metadata.")
    image_id = image[0]["Id"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise RuntimeError("Invalid runtime image ID.")
    if image[0].get("Os") != "linux" or (image[0].get("Config") or {}).get("Volumes"):
        raise RuntimeError("Unsupported runtime image.")
    app.state.token = token.encode("ascii")
    app.state.image_id = image_id
    app.state.runtime = SandboxRuntime(backend)
    app.state.busy = False
    yield


def denied(status: int, message: str):
    return JSONResponse({"error": message}, status_code=status)


async def health(_request):
    return JSONResponse({"status": "ready"})


async def execute(request: Request):
    # A browser is never an authorized client. TLS authenticates the
    # server, while the separate secret authenticates the agent.
    if request.headers.get("host") not in {"sandbox-executor", "sandbox-executor:8443"} or "origin" in request.headers:
        return denied(403, "Disallowed request.")
    auth = request.headers.get("authorization", "")
    try:
        authorized = hmac.compare_digest(auth.encode("ascii"), b"Bearer " + request.app.state.token)
    except UnicodeError:
        authorized = False
    if not authorized:
        return denied(401, "Authentication required.")
    if (request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"
            or request.headers.get("content-encoding", "identity").lower() != "identity"):
        return denied(415, "Unsupported message format.")
    if request.app.state.busy:
        return denied(429, "Executor busy.")
    # No await between checking and setting the process-local single job slot.
    request.app.state.busy = True
    try:
        async def read_body():
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > MAX_WIRE_BYTES:
                    raise SandboxError("Request exceeds quota.")
                raw.extend(chunk)
            return bytes(raw)

        try:
            raw = await asyncio.wait_for(read_body(), timeout=20)
            runtime, argv, files = authorize_request(parse_wire(raw), request.app.state.image_id)
        except (SandboxError, TimeoutError, ValueError):
            return denied(400, "Invalid sandbox request.")
        # The existing Docker runtime owns the timeout, inspection and cleanup.
        # Starlette does not cancel this handler on ordinary HTTP disconnect.
        try:
            result = await request.app.state.runtime.execute(runtime, argv, files)
            payload = wire_json(result_payload(result))
        except Exception:
            # Never include code, paths, credentials or Docker errors in replies.
            return denied(502, "Sandbox execution failed.")
        return Response(payload, media_type="application/json")
    finally:
        request.app.state.busy = False


app = Starlette(routes=[
    Route("/health", health, methods=["GET"]),
    Route("/v1/execute", execute, methods=["POST"]),
], lifespan=lifespan)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8443,
                ssl_certfile="/certs/server.crt", ssl_keyfile="/certs/server.key",
                proxy_headers=False, server_header=False, access_log=False,
                limit_concurrency=8, timeout_keep_alive=5, timeout_graceful_shutdown=80)
