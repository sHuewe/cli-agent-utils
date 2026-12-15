"""Render the local Docker demo's model settings without embedding credentials."""
from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path


def render_config(template: str, model_name: str, model_url: str) -> str:
    values = {"MODEL_NAME": model_name, "MODEL_URL": model_url}
    for key, value in values.items():
        if not value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError(f"{key} must be a nonempty single-line value.")
    # Substitute once, with TOML-compatible quoted string escaping. Never
    # interpret environment contents as TOML syntax or expand them again.
    pattern = r'"\$\{(MODEL_NAME|MODEL_URL)\}"'
    matches = re.findall(pattern, template)
    if sorted(matches) != sorted(values):
        raise ValueError("Expected one MODEL_NAME and one MODEL_URL placeholder.")
    result = re.sub(pattern, lambda match: json.dumps(values[match[1]], ensure_ascii=False), template)
    parsed = tomllib.loads(result)
    if parsed["model"]["model"] != model_name or parsed["model"]["base_url"] != model_url:
        raise ValueError("Model placeholders must be in the model configuration.")
    return result


def main() -> None:
    template_path, output_path = map(Path, sys.argv[1:])
    rendered = render_config(
        template_path.read_text(encoding="utf-8"),
        os.environ["MODEL_NAME"],
        os.environ["MODEL_URL"],
    )
    output_path.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    main()
