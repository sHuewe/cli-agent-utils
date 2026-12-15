"""Verify the actual TLS listener using the demo CA and service hostname."""
import socket
import ssl

context = ssl.create_default_context(cafile="/ca/demo-ca.pem")
context.minimum_version = ssl.TLSVersion.TLSv1_2
with socket.create_connection(("127.0.0.1", 8001), timeout=2) as raw:
    with context.wrap_socket(raw, server_hostname="demo-mcp"):
        pass
