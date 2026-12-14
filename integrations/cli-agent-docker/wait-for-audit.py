"""Best-effort demo startup probe, using the configured audit TLS trust."""
import time
import tomllib

import httpx

from cli_agent.security.audit_remote import RemoteAuditConfig, _client


def main() -> None:
    with open("/etc/cli-agent/admin_config.toml", "rb") as handle:
        remote = tomllib.load(handle).get("security_audit", {}).get("remote", {})
    config = RemoteAuditConfig(**remote)
    if not config.enabled:
        return
    deadline = time.monotonic() + 15
    with _client(config) as client:
        while time.monotonic() < deadline:
            try:
                # Empty OTLP request: no synthetic security record.
                with client.stream("POST", config.endpoint, json={}, timeout=2) as response:
                    if response.status_code == 200:
                        print("Audit collector HTTPS probe succeeded.", flush=True)
                        return
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
    print("Audit collector not ready; proceeding with best-effort export.", flush=True)


if __name__ == "__main__":
    main()
