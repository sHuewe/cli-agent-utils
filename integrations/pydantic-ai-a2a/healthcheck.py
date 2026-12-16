"""Verify the A2A Agent Card over TLS, including its DNS identity."""
import os
import ssl
import urllib.request

host = os.environ["TLS_HOST"]
context = ssl.create_default_context(cafile="/run/server/ca.pem")
url = f"https://{host}:8443/.well-known/agent-card.json"
with urllib.request.urlopen(url, context=context, timeout=4) as response:
    if response.status != 200 or b"supportedInterfaces" not in response.read(128 * 1024):
        raise RuntimeError("A2A Agent Card unavailable")
