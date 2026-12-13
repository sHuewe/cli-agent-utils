"""Deterministic, read-only inventory and citation checks for cli-agent reviews.

Invoked only by trusted Flow subprocess/validator steps, never by model tools.
The source snapshot digest is not a Git signature or proof of the asserted SHA.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tomllib

ROOTS = ("src", "tests", "scripts", ".github", "docs", "examples")
ROOT_FILES = ("pyproject.toml", "uv.lock", "README.md", "README.de.md",
              "SECURITY.md", "config.example.toml", "admin_config.example.toml",
              ".coveragerc", ".coveragerc.audit", ".gitignore", "LICENSE",
              "CHANGELOG.md")
EXTENSIONS = {".py", ".md", ".txt", ".toml", ".json", ".yml", ".yaml",
              ".ps1", ".sh", ".js", ".mjs", ".ts", ".html", ".css", ".lock",
              ".ini", ".cfg", ".xml", ".svg"}
SKIP_DIRS = {"__pycache__", ".git", ".cli-agent", ".venv", "venv",
             ".pytest_cache", "node_modules", "dist", "build", "security-review"}
PRIOR_REPORTS = {"docs/security-review-followup.md", "docs/security-review-followup.de.md"}
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_SNAPSHOT_BYTES = 128 * 1024 * 1024
MAX_FILES = 10000

# Deliberately specific to cli-agent. These are entry points, not proof of
# reachability or restrictions on reading related source in another domain.
DOMAINS = (
    ("a-policy-network", "Administrative policy, credentials and network",
     ("src/cli_agent/settings/admin_config.py", "src/cli_agent/settings/config.py",
      "src/cli_agent/settings/project_config.py", "src/cli_agent/security/",
      "src/cli_agent/models/", "src/cli_agent/platform/execution.py",
      "src/cli_agent/context/web_context.py", "admin_config.example.toml"),
     ("admin", "network", "tls", "credential", "config", "web_context"),
     "Trace mandatory policy through CLI/API/Flow and SDK trust boundaries; "
     "look for credential disclosure, allowlist or redirect/proxy bypass, TLS downgrade, "
     "unsafe localhost assumptions, embedding and Vision transport exceptions."),
    ("b-tools-runtime", "MCP, tool dispatch, permissions and agent runtime",
     ("src/cli_agent/runtime/agent_tool_calls.py", "src/cli_agent/runtime/agent_mcp.py",
      "src/cli_agent/runtime/agent_loop.py", "src/cli_agent/runtime/agent_conversation.py",
      "src/cli_agent/runtime/planning.py", "src/cli_agent/state/",
      "src/cli_agent/security/mcp", "src/cli_agent/sdk/"),
     ("mcp", "tool", "permission", "sub_run", "agent_loop", "evidence", "planning"),
     "Trace hostile model and untrusted MCP instructions/results through dispatch, "
     "schema guards, identity/contract-bound approvals, collisions, delegation, "
     "capability and budget inheritance, evidence/context poisoning and session resets. "
     "Separate misuse of permitted tools from bypass of enforced boundaries."),
    ("c-skills-sandbox", "Skills, sandbox execution and typed bindings",
     ("src/cli_agent/runtime/skills.py", "src/cli_agent/runtime/sandbox_tools.py",
      "src/cli_agent/settings/skill_bindings.py", "src/cli_agent/settings/sandbox_config.py",
      "src/cli_agent/sandbox/", "src/cli_agent/state/sub_runs.py",
      "src/cli_agent/platform/", "src/cli_agent/workflows/"),
     ("skill", "sandbox", "binding", "sub_run", "docker"),
     "Trace installed scripts vs generated code, offline/online approvals, per-skill "
     "and per-binding identities, argv translation, artifact/context inputs, archive "
     "extraction, Docker/WSL executable and image trust, resource limits, cleanup and "
     "delegated capabilities; look for indirect generated-code or network access."),
    ("d-files-flow", "Filesystem, artifacts, Knowledge and Flow Runner",
     ("src/cli_agent/security/filesystem_security.py", "src/cli_agent/platform/workspace_access.py",
      "src/cli_agent/context/file_context.py", "src/cli_agent/data/",
      "src/cli_agent/okf_mcp_server/", "src/cli_agent/context/agent_knowledge.py",
      "src/cli_agent/workflows/"),
     ("filesystem", "workspace", "artifact", "flow", "checkpoint", "okf", "data"),
     "Trace traversal, symlink/junction/hardlink, Windows path alias and TOCTOU defenses; "
     "protected inputs and outputs, dynamic Flow Root/input resolution, checkpoint "
     "integrity and freshness, trusted Python/validator steps and deterministic "
     "operations, output labels and data/Knowledge boundary interactions."),
    ("e-interfaces-logging", "API, Web UI, SDK, sessions and observability",
     ("src/cli_agent/interfaces/", "src/cli_agent/sdk/",
      "src/cli_agent/platform/telemetry.py", "src/cli_agent/security/audit.py",
      "src/cli_agent/runtime/context_dumps.py", "src/cli_agent/runtime/agent_conversation.py",
      "src/cli_agent/settings/output_labels.py", "src/cli_agent/state/"),
     ("api", "ag_ui", "agui", "web_ui", "session", "telemetry", "audit", "log"),
     "Trace localhost authentication, origin/CSRF/reconnect and lease checks, "
     "AG-UI frontend tool handoff, run/resume and session isolation, host SDK trust, "
     "configuration customization, telemetry opt-in, metadata audit coverage, "
     "diagnostics/retention and sensitive output exposure."),
    ("f-supply-chain", "Supply chain, CI and release evidence",
     (".github/workflows/", "scripts/", "pyproject.toml", "uv.lock", "SECURITY.md",
      "docs/ci-release.md", "docs/security-audit.md"),
     ("security", "coverage", "audit", "release", "sandbox"),
     "Trace required checks and fail-open cases, workflow permissions, action pinning, "
     "dependency profiles and advisory-only optional RAG, package/SBOM/checksum "
     "identity, attestation and publish gates, evidence integrity and test limitations. "
     "Do not claim current CVE absence or successful CI solely from workflow definitions."),
)
CROSS_FOCUS = (
    "Independently trace interactions among policy, dispatch, Skills, sandbox, Flow, "
    "filesystem, SDK, AG-UI, logging and release gates. Re-read the cited code, "
    "including callers and countermeasures, for every critical/high domain candidate. "
    "Probe at least three cross-domain chains: (1) untrusted model/MCP to delegated "
    "skill or sandbox, (2) Flow/input/checkpoint/artifact to protected workspace or "
    "host code, (3) API/session/tool approval or telemetry to network/data exposure. "
    "Report new cross-domain candidates separately, and explicit verdicts for the "
    "required prior candidates."
)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def excluded(relative):
    return (any(part in SKIP_DIRS for part in PurePosixPath(relative).parts)
            or relative in PRIOR_REPORTS
            or relative == "docs/security-report-ki"
            or relative.startswith("docs/security-report-ki/"))


def plain_stat(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise ValueError(f"Link/reparse point in selected snapshot: {path.name}")
    return info


def read_regular(path):
    info = plain_stat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Non-regular or hard-linked source: {path.name}")
    if info.st_size > MAX_FILE_BYTES:
        raise ValueError(f"Selected source exceeds size limit: {path.name}")
    data = path.read_bytes()
    if len(data) != info.st_size:
        raise ValueError(f"Source changed while reading: {path.name}")
    return data


def source_paths(root):
    for name in ROOT_FILES:
        p = root / name
        if p.exists() or p.is_symlink():
            yield p
    for name in ROOTS:
        start = root / name
        if not (start.exists() or start.is_symlink()):
            continue
        if not stat.S_ISDIR(plain_stat(start).st_mode):
            raise ValueError(f"Expected directory: {name}")
        def on_error(error):
            raise error
        for parent, dirs, files in os.walk(start, followlinks=False, onerror=on_error):
            base = Path(parent)
            dirs[:] = sorted(d for d in dirs if not excluded((base / d).relative_to(root).as_posix()))
            for d in dirs:
                if not stat.S_ISDIR(plain_stat(base / d).st_mode):
                    raise ValueError(f"Non-directory in snapshot: {d}")
            for name in sorted(files):
                p = base / name
                rel = p.relative_to(root).as_posix()
                if not excluded(rel) and p.suffix.lower() in EXTENSIONS:
                    yield p


def snapshot(root):
    root = Path(root).resolve()
    # Do not silently run this repository-specific review on an unrelated project.
    project = tomllib.loads(read_regular(root / "pyproject.toml").decode("utf-8"))
    if project.get("project", {}).get("name") != "cli-agent":
        raise ValueError("This flow requires a cli-agent source snapshot.")
    if not (root / "src/cli_agent/runtime/agent_tool_calls.py").is_file():
        raise ValueError("Missing cli-agent runtime; use the complete source snapshot.")
    inventory = {}
    total = 0
    for path in source_paths(root):
        data = read_regular(path)
        total += len(data)
        if total > MAX_SNAPSHOT_BYTES or len(inventory) >= MAX_FILES:
            raise ValueError("Selected source inventory exceeds review limits.")
        rel = path.relative_to(root).as_posix()
        inventory[rel] = {"sha256": hashlib.sha256(data).hexdigest(),
                          "bytes": len(data)}
    return digest(inventory), inventory


def contract_digest():
    folder = Path(__file__).resolve().parent
    paths = [folder / "review.py", folder / "flow.toml", folder / "system.md"]
    paths += sorted((folder / "prompts").glob("*.md"))
    paths += sorted((folder / "schemas").glob("*.json"))
    return digest({p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in paths})


def check_inputs(inputs):
    if not isinstance(inputs, dict):
        raise ValueError("Expected root inputs.")
    revision = inputs.get("revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
        raise ValueError("revision must be the full 40-character Git commit SHA.")
    run = inputs.get("run_id")
    if not isinstance(run, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", run):
        raise ValueError("run_id must be a short ASCII identifier, not a path.")
    model = inputs.get("model_label")
    if not isinstance(model, str) or not model.strip() or len(model) > 160 or not model.isprintable():
        raise ValueError("model_label must be a printable model/configuration identifier.")
    if inputs.get("language") not in {"de", "en"}:
        raise ValueError("language must be de or en.")
    return {"revision": revision.lower(), "run_id": run, "model_label": model,
            "language": inputs["language"]}


def match_entries(paths, hints):
    entries = []
    for hint in hints:
        matches = [p for p in paths if p == hint or (
            not Path(hint).suffix and p.startswith(hint)
        )]
        # Include exact paths and a bounded list of module candidates per prefix.
        entries.extend(matches[:12])
    return list(dict.fromkeys(entries))[:60]


def inventory_task(root, inputs):
    inputs = check_inputs(inputs)
    source_hash, files = snapshot(root)
    contract = contract_digest()
    common = {"snapshot_sha256": source_hash, "revision": inputs["revision"],
              "model_label": inputs["model_label"], "file_count": len(files)}
    identity = digest({"source": source_hash, "contract": contract, "inputs": inputs})
    paths = sorted(files)
    tasks = []
    for domain_id, title, hints, keywords, focus in DOMAINS:
        test_hints = [p for p in paths if p.startswith("tests/")
                      and any(word in p.lower() for word in keywords)]
        tasks.append({**common, "domain_id": domain_id, "title": title,
                      "focus": focus, "entry_points": match_entries(paths, hints),
                      "test_hints": test_hints[:35], "key": f"{domain_id}-{identity[:24]}"})
    cross = {**common, "domain_id": "cross", "title": "Cross-domain review",
             "focus": CROSS_FOCUS, "key": f"cross-input-{identity[:24]}",
             "domains": [{"domain_id": t["domain_id"], "key": t["key"]} for t in tasks]}
    return {**common, "run_id": inputs["run_id"], "contract_sha256": contract,
            "files": files, "domains": tasks, "cross_tasks": [cross]}


def reports_by_id(reports, task):
    if not isinstance(reports, list):
        raise ValueError("Missing domain report collection.")
    expected = [d["domain_id"] for d in task["domains"]]
    if [r.get("domain_id") for r in reports] != expected:
        raise ValueError("Domain reports do not match the ordered inventory.")
    if any(r.get("snapshot_sha256") != task["snapshot_sha256"] for r in reports):
        raise ValueError("Domain report snapshot mismatch.")
    candidates = {}
    for report in reports:
        for finding in report["findings"]:
            fid = finding["finding_id"]
            if fid in candidates or not fid.startswith(report["domain_id"] + "-"):
                raise ValueError("Duplicate or mismatched domain finding ID.")
            candidates[fid] = finding
    return candidates


def prepare_cross(root, envelope):
    task = envelope["item"]
    reports = envelope["inputs"]["reviews"]
    current_hash, _ = snapshot(root)
    if current_hash != task["snapshot_sha256"]:
        raise ValueError("Source snapshot changed; start a fresh review.")
    reports_by_id(reports, task)
    return {**task, "input_key": task["key"],
            "key": "cross-" + digest({"task": task, "reports": reports})[:24]}


def validate_reference(root, files, reference):
    path = reference["path"]
    # Look up only exact inventory keys, never arbitrary model-selected host paths.
    if path not in files:
        raise ValueError(f"Citation is outside the selected source inventory: {path[:180]}")
    data = read_regular(root / path)
    if hashlib.sha256(data).hexdigest() != files[path]["sha256"]:
        raise ValueError("Cited source changed during validation.")
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        lines = data.decode("iso-8859-1").splitlines()
    start, end = reference["start_line"], reference["end_line"]
    if (type(start) is not int or type(end) is not int or
            not 1 <= start <= end <= len(lines) or end - start >= 400):
        raise ValueError(f"Invalid inclusive citation range: {path}:{start}-{end}")
    if reference["quote"] not in "\n".join(lines[start - 1:end]):
        raise ValueError(f"Quote not present at cited lines: {path}:{start}-{end}")


def validate_report(root, envelope, cross=False):
    root = Path(root).resolve()
    task = envelope["item"]["output"] if cross else envelope["item"]
    output = envelope["output"]
    source_hash, files = snapshot(root)
    if source_hash != task["snapshot_sha256"]:
        raise ValueError("Source snapshot changed; start a fresh review.")
    if output["snapshot_sha256"] != source_hash or output["domain_id"] != task["domain_id"]:
        raise ValueError("Report domain or snapshot mismatch.")
    if output["scope_status"] == "reviewed_selected_paths" and not output["coverage"]:
        raise ValueError("Reviewed paths require concrete coverage references.")
    if output["scope_status"] != "reviewed_selected_paths" and not output["gaps"]:
        raise ValueError("Partial/blocked reviews must describe gaps.")
    for reference in output["coverage"]:
        validate_reference(root, files, reference)
    seen = set()
    for finding in output["findings"]:
        fid = finding["finding_id"]
        if not fid.startswith(task["domain_id"] + "-") or fid in seen:
            raise ValueError("Finding IDs must be unique and prefixed by domain_id.")
        seen.add(fid)
        for reference in finding["code_refs"]:
            validate_reference(root, files, reference)
    if cross:
        reports = envelope["inputs"]["reviews"]
        candidates = reports_by_id(reports, task)
        if task["key"] != "cross-" + digest({
            "task": {**{k: v for k, v in task.items() if k != "input_key"}, "key": task["input_key"]},
            "reports": reports,
        })[:24]:
            raise ValueError("Cross-review task does not match the domain reports.")
        rechecked = set()
        for result in output["rechecks"]:
            fid = result["finding_id"]
            if fid not in candidates or fid in rechecked:
                raise ValueError("Unknown or duplicate recheck finding ID.")
            rechecked.add(fid)
            if result["verdict"] != "inconclusive" and not result["code_refs"]:
                raise ValueError("A supported/not_supported verdict needs code references.")
            for reference in result["code_refs"]:
                validate_reference(root, files, reference)
        required = {fid for fid, f in candidates.items() if f["severity"] in {"critical", "high"}}
        if not required <= rechecked:
            raise ValueError("Every critical/high domain finding needs a cross-review verdict.")
    return {"valid": True}


def main():
    mode, = sys.argv[1:]
    envelope = json.load(sys.stdin)
    root = Path.cwd()
    if mode == "inventory":
        result = inventory_task(root, envelope["flow_input"])
    elif mode == "prepare-cross":
        result = prepare_cross(root, envelope)
    elif mode in {"validate", "validate-cross"}:
        try:
            result = validate_report(root, envelope, cross=mode == "validate-cross")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            result = {"valid": False, "error": str(exc)[:1500] or "Invalid review result."}
    else:
        raise ValueError("Unknown review operation.")
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
