#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if ! command -v uv >/dev/null 2>&1; then
    echo "uv is required. Install it first: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi

exec uv run --frozen cli-agent --config config.toml --workspace workspace --with-web-ui --with-os-read "$@"
