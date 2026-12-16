"""Render the model name once, without embedding any secret."""
from __future__ import annotations

import json
import os
import sys
import tomllib
from pathlib import Path


def render(template: str, model_name: str) -> str:
    if not model_name.strip() or any(ord(c) < 32 or ord(c) == 127 for c in model_name):
        raise ValueError("MODEL_NAME must be nonempty and single-line.")
    placeholder = '"${MODEL_NAME}"'
    if template.count(placeholder) != 1:
        raise ValueError("Expected exactly one MODEL_NAME placeholder.")
    result = template.replace(placeholder, json.dumps(model_name, ensure_ascii=False))
    if tomllib.loads(result)["model"]["model"] != model_name:
        raise ValueError("Invalid rendered model name.")
    return result


if __name__ == "__main__":
    template, destination = map(Path, sys.argv[1:])
    destination.write_text(render(template.read_text(encoding="utf-8"), os.environ["MODEL_NAME"]),
                           encoding="utf-8")
