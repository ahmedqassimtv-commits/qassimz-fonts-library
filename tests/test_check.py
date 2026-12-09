"""The published tree against the index it ships."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import build_index
import make_fixtures

GENERATED_AT = "2026-12-09T18:00:00Z"
LIBRARY_VERSION = "2026.12.1"


@pytest.fixture()
def dist(tmp_path: Path) -> Path:
    tree = make_fixtures.make_fixtures(tmp_path / "families")
    out = tmp_path / "dist"
    build_index.build(tree, out, GENERATED_AT, LIBRARY_VERSION)
    return out


def test_a_fresh_build_checks_clean(dist: Path) -> None:
    assert build_index.check(dist) == []


def test_check_detects_a_changed_file(dist: Path) -> None:
    entry = json.loads((dist / "index.json").read_text(encoding="utf-8"))["fonts"]["alpha-sans-400"]
    target = dist / entry["file"]
    data = bytearray(target.read_bytes())
    data[-1] ^= 0xFF
    target.write_bytes(bytes(data))

    problems = build_index.check(dist)
    assert any("sha256 is" in problem for problem in problems)


def test_check_detects_a_file_at_the_wrong_path(dist: Path) -> None:
    entry = json.loads((dist / "index.json").read_text(encoding="utf-8"))["fonts"]["alpha-sans-700"]
    original = dist / entry["file"]
    moved = dist / "files" / "aa" / original.name
    moved.parent.mkdir(parents=True, exist_ok=True)
    original.rename(moved)

    problems = build_index.check(dist)
    assert any("is absent" in problem for problem in problems)


def test_check_detects_a_missing_licence(dist: Path) -> None:
    (dist / "licences" / "alpha-sans.txt").unlink()
    problems = build_index.check(dist)
    assert any("licence file" in problem for problem in problems)


def test_check_detects_a_missing_index(tmp_path: Path) -> None:
    problems = build_index.check(tmp_path / "empty")
    assert problems and "absent" in problems[0]


def test_check_detects_a_weight_that_points_at_the_wrong_font(dist: Path) -> None:
    index_path = dist / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["families"]["alpha-sans"]["weights"]["700"] = "alpha-sans-400"
    index_path.write_bytes(build_index.canonical_json(index) + b"\n")

    problems = build_index.check(dist)
    assert any("weight 700" in problem for problem in problems)
