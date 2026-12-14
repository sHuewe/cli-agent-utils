"""Deterministic, read-only demo tools for the local Compose integration."""
from mcp.server.fastmcp import FastMCP


mcp = FastMCP(
    "Demo",
    host="127.0.0.1",
    port=8001,
    stateless_http=True,
    json_response=True,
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
    mcp.run(transport="streamable-http")
