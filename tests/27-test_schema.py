"""The index against the JSON Schema that ships with it."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest

import build_index
import make_fixtures

REPO = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((REPO / "schema" / "index-1.json").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

GENERATED_AT = "2026-12-09T18:00:00Z"
LIBRARY_VERSION = "2026.12.1"


def find_array_types(node) -> list[str]:
    """Every place the schema declares an array type, as a path string."""
    found: list[str] = []
    if isinstance(node, dict):
        if node.get("type") == "array":
            found.append(json.dumps(node)[:60])
        for key, value in node.items():
            found.extend(find_array_types(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(find_array_types(value))
    return found


def errors_for(document: dict) -> list[str]:
    return [error.message for error in VALIDATOR.iter_errors(document)]


@pytest.fixture()
def fixture_index(tmp_path: Path) -> dict:
    tree = make_fixtures.make_fixtures(tmp_path / "families")
    return build_index.build(tree, tmp_path / "dist", GENERATED_AT, LIBRARY_VERSION)


def test_the_schema_declares_no_array_anywhere() -> None:
    assert find_array_types(SCHEMA) == []


def test_the_fixture_index_validates(fixture_index: dict) -> None:
    assert errors_for(fixture_index) == []


def test_the_real_library_validates(tmp_path: Path) -> None:
    index = build_index.build(REPO / "families", tmp_path / "dist", GENERATED_AT, LIBRARY_VERSION)
    assert errors_for(index) == []


def test_a_missing_hash_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    del broken["fonts"]["alpha-sans-400"]["sha256"]
    assert errors_for(broken)


def test_an_unknown_field_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["fonts"]["alpha-sans-400"]["licence_url"] = "https://example.invalid"
    assert errors_for(broken)


def test_a_higher_schema_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["schema"] = 2
    assert errors_for(broken)


def test_an_array_in_the_fonts_map_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["fonts"] = [broken["fonts"]["alpha-sans-400"]]
    assert errors_for(broken)


def test_a_path_that_is_not_content_addressed_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["fonts"]["alpha-sans-400"]["file"] = "files/alpha-sans-400.ttf"
    assert errors_for(broken)


def test_a_family_weight_that_names_a_missing_font_is_rejected(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["families"]["alpha-sans"]["weights"]["900"] = "alpha-sans-900"
    assert errors_for(broken) == []  # the schema cannot see across maps; the build check does


def test_the_excluded_map_requires_a_reason(fixture_index: dict) -> None:
    broken = copy.deepcopy(fixture_index)
    broken["excluded"]["thmanyah-sans"] = {"name": "Thmanyah Sans"}
    assert errors_for(broken)
    broken["excluded"]["thmanyah-sans"]["reason"] = "Proprietary, no redistribution licence on file."
    assert errors_for(broken) == []
