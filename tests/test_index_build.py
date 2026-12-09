"""The index build: what it emits, and every input it refuses."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import build_index
import forge_font
import make_fixtures

GENERATED_AT = "2026-12-09T18:00:00Z"
LIBRARY_VERSION = "2026.12.1"
REPO = Path(__file__).resolve().parent.parent


@pytest.fixture()
def fixture_tree(tmp_path: Path) -> Path:
    return make_fixtures.make_fixtures(tmp_path / "families")


def build(tree: Path, out: Path) -> dict:
    return build_index.build(tree, out, GENERATED_AT, LIBRARY_VERSION)


def refusal_code(tree: Path, out: Path) -> str:
    with pytest.raises(build_index.Refusal) as caught:
        build(tree, out)
    return caught.value.code


def test_build_emits_every_family_and_font(fixture_tree: Path, tmp_path: Path) -> None:
    index = build(fixture_tree, tmp_path / "dist")

    assert index["schema"] == 1
    assert index["library"] == "qassimz-fonts"
    assert index["library_version"] == LIBRARY_VERSION
    assert index["generated_at"] == GENERATED_AT
    assert sorted(index["families"]) == ["alpha-sans", "beta-serif", "gamma-mono"]
    assert sorted(index["fonts"]) == [
        "alpha-sans-400",
        "alpha-sans-700",
        "beta-serif-300-italic",
        "gamma-mono-500",
    ]
    assert index["fonts"]["alpha-sans-700"]["weight"] == 700
    assert index["fonts"]["alpha-sans-700"]["style"] == "Bold"
    assert index["fonts"]["beta-serif-300-italic"]["italic"] is True
    assert index["fonts"]["alpha-sans-400"]["added_at"] == GENERATED_AT[:10]
    assert index["fonts"]["alpha-sans-400"]["deprecated"] is False


def test_the_index_contains_no_arrays(fixture_tree: Path, tmp_path: Path) -> None:
    index = build(fixture_tree, tmp_path / "dist")
    assert build_index.contains_array(index) is False


def test_files_are_content_addressed_and_copied(fixture_tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "dist"
    index = build(fixture_tree, out)

    for font_id, entry in index["fonts"].items():
        assert entry["file"].startswith(f"files/{entry['sha256'][:2]}/{entry['sha256']}"), font_id
        path = out / entry["file"]
        assert path.is_file(), font_id
        assert build_index.sha256_bytes(path.read_bytes()) == entry["sha256"]
        assert path.stat().st_size == entry["bytes"]
    assert (out / "licences" / "alpha-sans.txt").is_file()
    assert (out / "licences" / "OFL-1.1.txt").is_file()
    notice = (out / "NOTICE.md").read_text(encoding="utf-8")
    assert "Alpha Sans" in notice
    assert "qassimz fixture" in notice


def test_two_builds_are_byte_identical(fixture_tree: Path, tmp_path: Path) -> None:
    first = build(fixture_tree, tmp_path / "a")
    second = build(fixture_tree, tmp_path / "b")
    assert build_index.index_hash(first) == build_index.index_hash(second)
    assert (tmp_path / "a" / "index.json").read_bytes() == (tmp_path / "b" / "index.json").read_bytes()


def test_metadata_comes_from_the_font_not_the_filename(fixture_tree: Path, tmp_path: Path) -> None:
    index = build(fixture_tree, tmp_path / "dist")
    entry = index["fonts"]["alpha-sans-400"]
    assert entry["postscript_name"] == "AlphaSans-Regular"
    assert entry["font_version"] == "Version 1.000"
    assert entry["format"] == "ttf"
    assert entry["width"] == 5


def test_refuses_a_family_without_a_licence_file(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "LICENSE.txt").unlink()
    assert refusal_code(fixture_tree, tmp_path / "dist") == "licence_missing"


def test_refuses_an_empty_licence_file(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "LICENSE.txt").write_text("short\n", encoding="utf-8")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "licence_empty"


def test_refuses_a_licence_that_is_not_ofl(fixture_tree: Path, tmp_path: Path) -> None:
    text = "This font is free for personal use only. " * 5
    (fixture_tree / "gamma-mono" / "LICENSE.txt").write_text(text, encoding="utf-8")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "licence_not_ofl"


def test_refuses_a_weight_the_font_does_not_claim(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-400.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Bold", weight=700)
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "weight_mismatch"


def test_refuses_an_italic_claim_the_face_does_not_make(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-400-italic.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Regular", weight=400)
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "italic_mismatch"


def test_refuses_a_declared_weight_with_no_file(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-700.ttf").unlink()
    assert refusal_code(fixture_tree, tmp_path / "dist") == "weight_missing"


def test_refuses_a_file_for_an_undeclared_weight(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "files" / "gamma-mono-600.ttf").write_bytes(
        forge_font.build_font(family="Gamma Mono", subfamily="SemiBold", weight=600)
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "weight_undeclared"


def test_refuses_a_non_font_file_in_the_release_folder(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "files" / "README.md").write_text("notes\n", encoding="utf-8")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "unexpected_file"


def test_refuses_an_unsupported_extension(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "files" / "gamma-mono-500.woff").write_bytes(b"wOFF")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "unexpected_file"


def test_refuses_a_duplicate_font_id(fixture_tree: Path, tmp_path: Path) -> None:
    source = fixture_tree / "alpha-sans" / "files" / "alpha-sans-400.ttf"
    shutil.copyfile(source, fixture_tree / "alpha-sans" / "files" / "alpha-sans-400.otf")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "duplicate_font_id"


def test_refuses_bytes_that_are_not_a_font(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-700.ttf").write_bytes(b"not a font at all")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "font_unreadable"


def test_refuses_a_font_without_the_os2_table(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-700.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Bold", weight=700, omit_tables=("OS/2",))
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "font_unreadable"


def test_refuses_a_font_whose_embedding_is_forbidden(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-700.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Bold", weight=700, fs_type=0x0002)
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "no_embedding_permission"


def test_refuses_a_font_whose_family_disagrees_with_the_manifest(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-700.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans Two", subfamily="Bold", weight=700)
    )
    assert refusal_code(fixture_tree, tmp_path / "dist") == "family_name_mismatch"


def test_refuses_a_family_without_a_manifest(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "gamma-mono" / "family.json").unlink()
    assert refusal_code(fixture_tree, tmp_path / "dist") == "family_manifest_missing"


def test_refuses_a_manifest_that_claims_an_unknown_key(fixture_tree: Path, tmp_path: Path) -> None:
    path = fixture_tree / "gamma-mono" / "family.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    del manifest["designer"]
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert refusal_code(fixture_tree, tmp_path / "dist") == "family_manifest_incomplete"


def test_typographic_names_win_over_ribbi_names(fixture_tree: Path, tmp_path: Path) -> None:
    (fixture_tree / "alpha-sans" / "files" / "alpha-sans-400.ttf").write_bytes(
        forge_font.build_font(
            family="Alpha Sans Light",
            subfamily="Regular",
            weight=400,
            typographic_family="Alpha Sans",
            typographic_subfamily="Book",
        )
    )
    index = build(fixture_tree, tmp_path / "dist")
    assert index["fonts"]["alpha-sans-400"]["style"] == "Book"


def test_the_real_family_builds(tmp_path: Path) -> None:
    index = build_index.build(REPO / "families", tmp_path / "dist", GENERATED_AT, LIBRARY_VERSION)

    assert sorted(index["families"]) == ["ibm-plex-sans-arabic"]
    assert len(index["fonts"]) == 7
    weights = sorted(entry["weight"] for entry in index["fonts"].values())
    assert weights == [100, 200, 300, 400, 500, 600, 700]
    assert index["fonts"]["ibm-plex-sans-arabic-700"]["postscript_name"] == "IBMPlexSansArabic-Bold"
    assert index["fonts"]["ibm-plex-sans-arabic-100"]["style"] == "Thin"
    assert index["families"]["ibm-plex-sans-arabic"]["licence"]["spdx"] == "OFL-1.1"
    assert build_index.check(tmp_path / "dist") == []


def test_the_licence_block_declares_the_hash_of_the_file_it_ships(fixture_tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "dist"
    index = build(fixture_tree, out)

    assert index["families"], "the fixture tree builds at least one family"
    for family_id, family in index["families"].items():
        block = family["licence"]
        assert len(block["file_sha256"]) == 64, family_id
        path = out / block["file"]
        assert path.is_file(), family_id
        assert build_index.sha256_bytes(path.read_bytes()) == block["file_sha256"], family_id


def test_a_licence_file_that_is_not_on_disk_is_refused(fixture_tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "dist"
    index = build(fixture_tree, out)
    family_id = sorted(index["families"])[0]
    (out / index["families"][family_id]["licence"]["file"]).unlink()

    with pytest.raises(build_index.Refusal) as caught:
        build_index.verify_licence_files(out, index["families"])
    assert caught.value.code == "licence_file_absent"


def test_check_catches_a_licence_whose_bytes_changed(fixture_tree: Path, tmp_path: Path) -> None:
    out = tmp_path / "dist"
    index = build(fixture_tree, out)
    family_id = sorted(index["families"])[0]
    path = out / index["families"][family_id]["licence"]["file"]
    path.write_bytes(path.read_bytes() + b"\n")

    problems = build_index.check(out)
    assert any("sha256" in problem and "licence" in problem for problem in problems), problems


def test_the_real_index_carries_a_verifiable_licence_hash(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    index = build_index.build(REPO / "families", out, GENERATED_AT, LIBRARY_VERSION)
    block = index["families"]["ibm-plex-sans-arabic"]["licence"]

    assert block["file_sha256"] == build_index.sha256_bytes((out / block["file"]).read_bytes())
    assert build_index.check(out) == []
