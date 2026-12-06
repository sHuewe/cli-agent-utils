# Agent Skills

This directory contains reusable Agent Skills for cli-agent. Each skill lives in its own subdirectory named after its skill identifier and contains a `SKILL.md`. Optional `scripts/`, `references/`, and `assets/` directories hold supporting resources.

Skills are read-only by default. Script and generated code execution require a separately approved sandbox runtime in the machine-wide cli-agent administrator configuration. Network access is disabled by default and requires an explicit per-skill administrative grant. External data sources must be used within their authorized access terms.

See the [cli-agent Agent Skills documentation](https://github.com/sHuewe/cli-agent/blob/main/docs/skills.md) for configuration and activation.
