#!/usr/bin/env python3
"""Validate one or more index files against schema/index-1.json.

The build tool already refuses what it cannot trust at ingest. This validates the
emitted document against the published schema, which is the contract a client
reads, and it is what CI runs on both the fixture index and the real library.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import jsonschema

REPO = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO / "schema" / "index-1.json"


def validate(path: Path) -> list[str]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"{path}: not JSON: {error}"]
    validator = jsonschema.Draft202012Validator(schema)
    problems = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.path)):
        location = "/".join(str(part) for part in error.path) or "(root)"
        problems.append(f"{path}: {location}: {error.message}")
    return problems


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: validate_index.py <index.json> [<index.json> ...]", file=sys.stderr)
        return 2
    problems: list[str] = []
    for argument in argv:
        problems.extend(validate(Path(argument)))
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    for argument in argv:
        print(f"schema: {argument} is valid against {SCHEMA_PATH.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
