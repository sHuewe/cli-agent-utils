"""Run cli-agent and require an audited successful A2A delegation."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

env = dict(os.environ, SUPPORT_A2A_TOKEN=Path("/run/caller/token.txt").read_text(
    encoding="ascii").strip())
subprocess.run([sys.executable, "/opt/demo/render-config.py",
                "/opt/demo/config/cli-caller.toml", "/tmp/config.toml"], check=True)
result = subprocess.run(
    ["cli-agent", "--config", "/tmp/config.toml", "--workspace", "/workspace",
     "--approve-tool", "a2a__support__ask",
     "Ask the Northtrail support agent whether a seam torn at month 18 for NT-R28 "
     "is covered. Include the required next steps."],
    env=env, stderr=subprocess.PIPE, text=True,
)
sys.stderr.write(result.stderr)
if result.returncode:
    sys.exit(result.returncode)
expected_hash = hashlib.sha256(b"a2a__support__ask").hexdigest()
for line in result.stderr.splitlines():
    try:
        record = json.loads(line)
    except ValueError:
        continue
    if (isinstance(record, dict) and record.get("schema") == "cli-agent.security-audit.v1"
            and record.get("event") == "tool_result" and record.get("outcome") == "success"
            and record.get("identifier_sha256") == expected_hash):
        print("A2A: received completed text from Pydantic AI", flush=True)
        break
else:
    raise SystemExit("The model did not successfully call the remote A2A agent")
