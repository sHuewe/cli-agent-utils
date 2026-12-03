"""Generate an exact Phase-B suffix at a supported deterministic boundary."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import tomllib


BOUNDARIES = {
    "merge": "apply_merges",
    "verification": "initial_verification_tasks",
    "repair-1": "repair_candidates_1",
    "repair-2": "repair_candidates_2",
}


def continuation(source: str, start: str = "merge") -> str:
    original = tomllib.loads(source)
    starts = list(re.finditer(r"(?m)^\[\[steps\]\][ \t]*$", source))
    steps = original["steps"]
    if len(starts) != len(steps):
        raise ValueError("Unexpected Phase-B step layout.")
    ids = [step["id"] for step in steps]
    if start not in BOUNDARIES:
        raise ValueError(f"Unknown continuation boundary: {start}")
    boundary = ids.index(BOUNDARIES[start])
    if boundary == 0:
        raise ValueError("Expected a preceding Phase-B prefix.")
    # Keep root settings and the suffix verbatim, but reject dangling
    # references to omitted steps, including future edits of the main flow.
    result = source[:starts[0].start()] + source[starts[boundary].start():]
    omitted = set(ids[:boundary])
    for ident in omitted:
        if re.search(r"(?<![\w-])steps\." + re.escape(ident) + r"(?![\w-])", result):
            raise ValueError(f"Continuation references omitted step: {ident}")
    parsed = tomllib.loads(result)
    if parsed["steps"] != steps[boundary:]:
        raise ValueError("Continuation differs from canonical Phase-B suffix.")
    if {k: v for k, v in parsed.items() if k != "steps"} != {
        k: v for k, v in original.items() if k != "steps"
    }:
        raise ValueError("Continuation root settings differ from Phase B.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="start", choices=tuple(BOUNDARIES), default="merge")
    args = parser.parse_args()
    folder = Path(__file__).resolve().parent
    target = folder / f"phase-b-from-{args.start}.toml"
    content = continuation((folder / "phase-b.toml").read_text(encoding="utf-8"), args.start)
    # Do not silently overwrite an independently edited configuration.
    if target.is_symlink():
        raise ValueError("Continuation target must not be a symlink.")
    if target.exists():
        if target.read_text(encoding="utf-8") != content:
            raise ValueError(f"Existing continuation differs; remove it and regenerate: {target}")
    else:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
    print(target)


if __name__ == "__main__":
    main()
