"""Deterministic, read-only demo tools for the local Compose integration."""
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings


mcp = FastMCP(
    "Demo",
    host="0.0.0.0",
    port=8001,
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["demo-mcp:8001", "demo-mcp"],
        allowed_origins=[],  # Native MCP clients only; reject browser origins.
    ),
)


@mcp.tool()
def add(a: int, b: int) -> int:
    """Add two integers and return their sum."""
    return a + b


@mcp.tool()
def get_demo_inventory() -> list[dict[str, str | int]]:
    """Return a fixed demonstration inventory with item names and quantities."""
    return [
        {"item": "Notebook", "quantity": 12},
        {"item": "Pen", "quantity": 30},
        {"item": "Folder", "quantity": 8},
    ]


if __name__ == "__main__":
    uvicorn.run(
        mcp.streamable_http_app(),
        host="0.0.0.0",
        port=8001,
        ssl_certfile="/certs/mcp.crt",
        ssl_keyfile="/certs/mcp.key",
        proxy_headers=False,
        server_header=False,
    )
