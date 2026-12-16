"""Check readiness without sending any model request."""
import ssl
import sys

import httpx

role = sys.argv[1]
ui_ports = {"orchestrator": 8765, "agent-a-ui": 8767, "agent-b-ui": 8768}
if role in ui_ports:
    with httpx.Client(trust_env=False, timeout=3) as client:
        response = client.get(f"http://127.0.0.1:{ui_ports[role]}/")
        response.raise_for_status()
else:
    origin = f"https://{role}:8443"
    tls = ssl.create_default_context(cafile="/run/a2a/ca.pem")
    with httpx.Client(verify=tls, trust_env=False, timeout=3) as client:
        response = client.get(origin + "/.well-known/agent-card.json")
        response.raise_for_status()
        assert response.json()["supportedInterfaces"][0]["url"] == origin + "/a2a"
