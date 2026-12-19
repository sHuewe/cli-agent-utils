"""Build a text-only snapshot from local Git objects; no checkout, tools or network."""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parent
COMMON = [
    "pyproject.toml", "admin_config.example.toml", "config.example.toml", ".github/workflows/**",
    "scripts/setup-admin-config.ps1", "SECURITY.md",
    *("docs/" + name + ".md" for name in (
        "architecture", "data-flow", "pydantic-ai-integration", "security", "security-controls",
        "security-audit", "v1.2.0-secure-components", "deployment", "output-labels", "debug-trace", "telemetry",
    )),
]
PROFILES = {
    "architecture": ["src/**"],
    "pydantic": ["src/cli_agent/native/**", "src/cli_agent/runtime/**", "src/cli_agent/models/**",
                 "src/cli_agent/security/**", "src/cli_agent/settings/**", "src/cli_agent/state/**",
                 "src/cli_agent/platform/execution.py", "src/cli_agent/platform/workspace*.py",
                 "src/cli_agent/platform/os*.py", "src/cli_agent/sandbox/**",
                 "src/cli_agent/platform/telemetry.py", "src/cli_agent/platform/logging_setup.py",
                 "tests/contracts/test_native_runtime.py", "tests/contracts/test_workspace_security.py",
                 "tests/contracts/test_external_mcp.py", "tests/contracts/test_network_and_audit.py",
                 "tests/contracts/test_knowledge_and_delegation.py", "tests/test_native*.py",
                 "tests/test_secure_native_workspace.py", "tests/test_reusable_native_components.py",
                 "tests/test_sandbox_runtime.py", "tests/test_skills.py"],
    "filesystem": ["src/cli_agent/security/**", "src/cli_agent/native/workspace.py",
                   "src/cli_agent/platform/**", "src/cli_agent/settings/**", "src/cli_agent/workflows/flow_filesystem*.py",
                   "src/cli_agent/runtime/agent_tool_calls.py", "src/cli_agent/runtime/agent_mcp.py",
                   "tests/contracts/test_workspace_security.py", "tests/test_*workspace*.py",
                   "tests/test_*filesystem*.py", "tests/test_os*.py"],
    "network": ["src/cli_agent/native/**", "src/cli_agent/security/**", "src/cli_agent/models/**",
                "src/cli_agent/runtime/agent_mcp.py", "src/cli_agent/runtime/agent_tool_calls.py",
                "src/cli_agent/runtime/a2a_client.py", "src/cli_agent/interfaces/a2a_server.py",
                "src/cli_agent/settings/**", "src/cli_agent/platform/execution.py", "src/cli_agent/context/**",
                "tests/contracts/test_network_and_audit.py", "tests/contracts/test_a2a_security.py",
                "tests/contracts/test_external_mcp.py", "tests/test_*mcp*guard*.py", "tests/test_network_policy.py",
                "tests/test_tls.py", "tests/test_native_provider_transport.py"],
    "sandbox": ["src/cli_agent/sandbox/**", "src/cli_agent/runtime/sandbox_tools.py", "src/cli_agent/runtime/skills.py",
                "src/cli_agent/native/sandbox.py", "src/cli_agent/native/skill_snapshots.py",
                "src/cli_agent/settings/**", "src/cli_agent/platform/execution.py",
                "src/cli_agent/platform/workspace*.py", "src/cli_agent/security/**",
                "src/cli_agent/workflows/flow_skill.py", "tests/test_*sandbox*.py", "tests/test_skills.py",
                "tests/test_reusable_native_components.py"],
    "interfaces": ["src/cli_agent/interfaces/**", "src/cli_agent/sdk/**", "src/cli_agent/workflows/**",
                   "src/cli_agent/security/**", "src/cli_agent/settings/**", "src/cli_agent/platform/execution.py",
                   "src/cli_agent/platform/workspace*.py", "src/cli_agent/state/**",
                   "tests/contracts/test_entrypoints.py", "tests/test_flow_step_tool_policy.py", "tests/test_web_ui_api.py"],
    "enterprise": ["src/cli_agent/security/**", "src/cli_agent/settings/**", "src/cli_agent/native/**",
                   "src/cli_agent/runtime/**", "src/cli_agent/platform/**", "src/cli_agent/interfaces/session_persistence.py",
                   "tests/test_*audit*.py", "tests/test_output_labels.py", "tests/test_telemetry.py",
                   "tests/test_debug_trace.py", "tests/test_admin_config.py"],
    "tests-dependencies": ["uv.lock", "scripts/*audit*.py", "scripts/security*.py", "scripts/validate_static_security.py",
                           "tests/contracts/**", "tests/test_*security*.py", "tests/test_native*.py",
                           "tests/test_admin_config.py", "tests/test_reusable_native_components.py",
                           "tests/test_*audit*.py", "tests/test_tls.py", "tests/test_network_policy.py"],
}
# Previous findings are never part of a blind review, even with custom includes.
EXCLUDED = (
    "docs/security-report-ki", "docs/security-report-ki/**", "docs/security-review-followup*",
    "examples/**", "scripts/extract_md/**", "CHANGELOG.md", "*.de.md", "*.css", "*.svg",
)
SECRET_NAMES = {".netrc", ".npmrc", "id_rsa", "id_ed25519", "credentials.json", "admin_config.toml", "config.toml"}
SECRET_SUFFIX = {".key", ".pem", ".pfx", ".p12", ".jks", ".kdbx"}
HARD_DIRS = {".git", ".cli-agent", ".venv", "__pycache__", "node_modules", ".pytest_cache"}
MAX_BYTES = 12_000_000


def git(repo: Path, *args: str) -> bytes:
    # Trusted local clone; disable replacement refs, prompts and partial-clone
    # lazy fetches. No checkout, filters, submodule traversal, or shell.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="")
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            check=False, timeout=90)
    if result.returncode:
        raise ValueError(f"Local Git command failed: {args[0]} (exit {result.returncode})")
    return result.stdout


def repo_directory(workspace: Path, value: str) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("repo_path must name a local clone relative to the workspace")
    p = Path(value)
    if p.is_absolute() or p.drive or ".." in p.parts or "\\" in value or ":" in value:
        raise ValueError("repo_path must be workspace-relative using forward slashes")
    root = workspace.resolve()
    repo = (root / p).resolve(strict=True)
    if not repo.is_relative_to(root) or not repo.is_dir():
        raise ValueError("repo_path escapes the workspace or is not a directory")
    actual = Path(os.fsdecode(git(repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
    if actual != repo:
        raise ValueError("repo_path must be the root of the local Git working tree")
    return repo


def patterns(values, label):
    if not isinstance(values, list) or len(values) > 256 or any(
        not isinstance(s, str) or not s or len(s) > 512 or s.startswith("/") or
        "\\" in s or ".." in PurePosixPath(s).parts or "\x00" in s for s in values
    ):
        raise ValueError(f"{label} must be a list of workspace-relative Git-path globs")
    return values


def matches(path, globs):
    return any(fnmatch.fnmatchcase(path, g) for g in globs)


def hard_excluded(path):
    p = PurePosixPath(path)
    name = p.name.lower()
    return (any(part.lower() in HARD_DIRS for part in p.parts)
            or name in SECRET_NAMES or name.startswith(".env")
            or p.suffix.lower() in SECRET_SUFFIX or matches(path, EXCLUDED))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def pipeline_fingerprint():
    files = [ROOT / x for x in ("snapshot.py", "flow.toml", "config.toml", "validate_review.py")]
    files += sorted((ROOT / "prompts").glob("*.md")) + sorted((ROOT / "schemas").glob("*.json"))
    return digest(canonical({p.relative_to(ROOT).as_posix(): digest(p.read_bytes()) for p in files}))


def snapshot(inputs, workspace):
    if (workspace / ".cli-agent" / "project.toml").exists():
        raise ValueError("Use a dedicated review workspace without project.toml overrides")
    run_id = inputs.get("run_id", "review")
    if not isinstance(run_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", run_id):
        raise ValueError("run_id must contain 1–64 ASCII letters, digits, underscores or hyphens")
    repo = repo_directory(workspace, inputs.get("repo_path", "target"))
    ref = inputs.get("ref", "HEAD")
    if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,199}", ref):
        raise ValueError("ref must be HEAD, a local branch/tag or commit ID")
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
        raise ValueError("Git did not resolve an immutable commit")
    profile = inputs.get("profile", "architecture")
    if profile not in PROFILES:
        raise ValueError(f"Unknown profile; choose from {', '.join(PROFILES)}")
    review_mode = inputs.get("review_mode", "astra")
    if review_mode not in ("astra", "ensemble"):
        raise ValueError("review_mode must be astra or ensemble")
    # Static mapping from the trusted flow root: never read instructions
    # from the source repository, model output or a path supplied by inputs.
    task_name = {"pydantic": "pydantic-review.md", "filesystem": "filesystem-review.md"}.get(
        profile, "general-review.md")
    review_task = (ROOT / "prompts" / task_name).read_text(encoding="utf-8")
    custom = patterns(inputs.get("include", []), "include")
    include = custom or COMMON + PROFILES[profile]
    exclude = patterns(inputs.get("exclude", []), "exclude")
    budget = inputs.get("max_estimated_tokens", 850000)
    if type(budget) is not int or not 10000 <= budget <= 950000:
        raise ValueError("max_estimated_tokens must be an integer between 10000 and 950000")

    listing = git(repo, "ls-tree", "-r", "-z", "-l", "--full-tree", commit)
    selected, omissions = [], []
    total = 0
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode, kind, oid, size = meta.decode("ascii").split()
        path = raw_path.decode("utf-8", errors="strict")
        if not matches(path, include):
            continue
        if hard_excluded(path) or matches(path, exclude):
            omissions.append({"path": path, "reason": "excluded"})
            continue
        if kind != "blob" or mode not in {"100644", "100755"}:
            omissions.append({"path": path, "reason": "not a regular Git blob"})
            continue
        if any(ord(c) < 32 or ord(c) == 127 for c in path) or "\\" in path:
            raise ValueError("Selected path has ambiguous characters")
        total += int(size)
        if total > MAX_BYTES or len(selected) >= 3000:
            raise ValueError("Selected files exceed hard snapshot limits; narrow the scope")
        selected.append((path, oid, int(size)))
    if not selected:
        raise ValueError("No matching regular source files; check profile/include/ref")

    files = []
    for path, oid, size in selected:
        raw = git(repo, "cat-file", "blob", oid)
        if len(raw) != size:
            raise ValueError("Git blob size changed")
        try:
            content = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise ValueError(f"Selected file is not UTF-8: {path}; explicitly exclude it") from None
        if content.startswith("version https://git-lfs.github.com/spec/v1\n"):
            raise ValueError(f"Selected file is a Git LFS pointer: {path}; explicitly exclude it")
        if any(ord(c) < 32 and c not in "\t\r\n" for c in content):
            raise ValueError(f"Selected file contains non-text characters: {path}")
        files.append({"path": path, "sha256": digest(raw), "size_bytes": size,
                      "line_count": len(content.splitlines()), "content": content})

    # Custom includes or additional exclusions are a scoped review; no global score.
    manifest = {"commit": commit, "profile": profile, "global_review": profile == "architecture" and not custom and not exclude,
                "include": include, "exclude": list(EXCLUDED) + exclude,
                "omitted_selected_paths": omissions, "file_count": len(files), "source_bytes": total,
                "review_task": task_name, "pipeline_sha256": pipeline_fingerprint()}
    identity = digest(canonical({"manifest": manifest, "files": [
        {"path": f["path"], "sha256": f["sha256"]} for f in files]}))
    result = {"snapshot_id": identity, "manifest": manifest, "review_task": review_task, "files": files}
    # Heuristic only (3.5 UTF-8 bytes/token): serialized JSON escapes, prompt and schema plus
    # 16k estimated tokens for runtime instructions and envelope overhead.
    rendered_bytes = len(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    overhead = sum(p.stat().st_size for p in [ROOT / "prompts/review.md", ROOT / "prompts/system.md",
                                            ROOT / "schemas/review.json"])
    estimate = (2 * (rendered_bytes + overhead) + 6) // 7 + 16000
    manifest["estimated_input_tokens"] = estimate
    manifest["estimated_token_limit"] = budget
    if estimate > budget:
        raise ValueError(f"Estimated input {estimate:,} exceeds budget {budget:,}; use a focused profile or narrower include")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", type=Path, help="Read JSON/TOML flow inputs and print manifest only; no model call")
    args = parser.parse_args()
    if args.inspect:
        raw = args.inspect.read_bytes()
        inputs = tomllib.loads(raw.decode("utf-8")) if args.inspect.suffix == ".toml" else json.loads(raw)
    else:
        inputs = json.load(sys.stdin)["flow_input"]
    data = snapshot(inputs, Path.cwd())
    if args.inspect:
        data = {"snapshot_id": data["snapshot_id"], "manifest": data["manifest"],
                "files": [{k: v for k, v in f.items() if k != "content"} for f in data["files"]]}
    json.dump(data, sys.stdout, ensure_ascii=True)
    print()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Snapshot failed: {exc}", file=sys.stderr)
        sys.exit(1)
