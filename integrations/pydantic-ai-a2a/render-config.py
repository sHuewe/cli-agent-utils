"""Substitute only the model identifier in CLI TOML; never interpolate secrets."""
import json
import os
import sys
import tomllib
from pathlib import Path


def render(template: str, model_name: str) -> str:
    if not model_name.strip() or any(ord(c) < 32 or ord(c) == 127 for c in model_name):
        raise ValueError("MODEL_NAME must be nonempty and single-line")
    placeholder = '"${MODEL_NAME}"'
    if template.count(placeholder) != 1:
        raise ValueError("Expected exactly one MODEL_NAME placeholder")
    text = template.replace(placeholder, json.dumps(model_name))
    assert tomllib.loads(text)["model"]["model"] == model_name
    return text


if __name__ == "__main__":
    src, dest = map(Path, sys.argv[1:])
    dest.write_text(render(src.read_text(encoding="utf-8"), os.environ["MODEL_NAME"]),
                    encoding="utf-8")
