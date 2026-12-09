#!/usr/bin/env python3
"""Build the FontDraft library index from a folder of font releases.

Input tree (one directory per family):

    families/<family-id>/
        family.json          display names, designer, languages, licence, expected weights
        LICENSE.txt          the licence file that came with the release
        SOURCE.txt           upstream URL and download date
        files/*.ttf|*.otf    one static file per weight, named <family-id>-<weight>[-italic].<ext>

Output tree:

    dist/index.json                     objects only, no arrays anywhere
    dist/files/<aa>/<sha256>.<ext>      content addressed, immutable
    dist/licences/<family-id>.txt       the family's own licence file
    dist/licences/OFL-1.1.txt           the canonical licence text
    dist/NOTICE.md                      generated attribution

The build refuses, by name, every input it cannot trust. `check` re-verifies a
published tree against the index it ships.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sfnt  # noqa: E402

SCHEMA_VERSION = 1
LIBRARY_NAME = "qassimz-fonts"
FONT_EXTENSIONS = {".ttf": "ttf", ".otf": "otf"}
LICENCE_PATTERNS = ("LICENSE*", "LICENCE*", "OFL*", "COPYING*")
FILENAME_RE = re.compile(r"^(?P<family>[a-z0-9]+(?:-[a-z0-9]+)*)-(?P<weight>[1-9][0-9]{1,2})(?P<italic>-italic)?$")


class Refusal(Exception):
    """A build refusal with a stable code, a path and a reason."""

    def __init__(self, code: str, path: str, message: str) -> None:
        super().__init__(f"{code}: {path}: {message}")
        self.code = code
        self.path = path
        self.message = message


@dataclass
class FontEntry:
    font_id: str
    data: dict
    source_path: Path
    copyright: str = ""


@dataclass
class FamilyResult:
    family_id: str
    data: dict
    fonts: list[FontEntry] = field(default_factory=list)
    licence_text: str = ""
    licence_bytes: bytes = b""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(payload: dict) -> bytes:
    """The one serialisation of the index: sorted keys, UTF-8, no trailing newline."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def index_hash(payload: dict) -> str:
    return sha256_bytes(canonical_json(payload))


def contains_array(value) -> bool:
    """True when a JSON value holds an array anywhere. The index must never."""
    if isinstance(value, list):
        return True
    if isinstance(value, dict):
        return any(contains_array(item) for item in value.values())
    return False


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise Refusal("text_not_utf8", str(path), f"not UTF-8: {error}") from error


def load_family_manifest(family_dir: Path) -> dict:
    manifest_path = family_dir / "family.json"
    if not manifest_path.is_file():
        raise Refusal("family_manifest_missing", str(family_dir), "family.json is absent")
    try:
        manifest = json.loads(_read_text(manifest_path))
    except json.JSONDecodeError as error:
        raise Refusal("family_manifest_invalid", str(manifest_path), f"not JSON: {error}") from error
    if not isinstance(manifest, dict):
        raise Refusal("family_manifest_invalid", str(manifest_path), "family.json must be an object")
    for key in ("name", "designer", "languages", "licence", "weights"):
        if key not in manifest:
            raise Refusal("family_manifest_incomplete", str(manifest_path), f"missing key '{key}'")
    licence = manifest["licence"]
    if not isinstance(licence, dict) or "spdx" not in licence:
        raise Refusal("family_manifest_incomplete", str(manifest_path), "licence needs an 'spdx' key")
    weights = manifest["weights"]
    if not isinstance(weights, dict) or not weights:
        raise Refusal("family_manifest_incomplete", str(manifest_path), "weights must be a non-empty object")
    for key, value in weights.items():
        if not str(key).isdigit():
            raise Refusal("family_manifest_invalid", str(manifest_path), f"weight key '{key}' is not a number")
        if not isinstance(value, str) or not value:
            raise Refusal("family_manifest_invalid", str(manifest_path), f"weight '{key}' must name a font id")
    return manifest


def find_licence_file(family_dir: Path) -> Path:
    for pattern in LICENCE_PATTERNS:
        for candidate in sorted(family_dir.glob(pattern)):
            if candidate.is_file():
                return candidate
    raise Refusal("licence_missing", str(family_dir), "no licence file (LICENSE*, LICENCE*, OFL*, COPYING*)")


def verify_licence(path: Path, spdx: str) -> str:
    text = _read_text(path)
    if len(text.strip()) < 100:
        raise Refusal("licence_empty", str(path), f"licence text is {len(text.strip())} characters")
    if spdx == "OFL-1.1" and "SIL Open Font License" not in text:
        raise Refusal(
            "licence_not_ofl",
            str(path),
            "family declares OFL-1.1 but the licence file does not mention the SIL Open Font License",
        )
    return text


def load_family(family_dir: Path) -> FamilyResult:
    family_id = family_dir.name
    if not FILENAME_RE.match(f"{family_id}-400"):
        raise Refusal("family_id_invalid", str(family_dir), f"'{family_id}' is not a lower-case hyphenated id")
    manifest = load_family_manifest(family_dir)
    licence_path = find_licence_file(family_dir)
    licence_text = verify_licence(licence_path, manifest["licence"]["spdx"])

    declared = {int(weight): font_id for weight, font_id in manifest["weights"].items()}
    files_dir = family_dir / "files"
    if not files_dir.is_dir():
        raise Refusal("files_missing", str(family_dir), "files/ directory is absent")

    fonts: list[FontEntry] = []
    seen_ids: dict[str, Path] = {}
    seen_weights: dict[tuple[int, bool], str] = {}
    for path in sorted(files_dir.iterdir()):
        if not path.is_file():
            continue
        extension = path.suffix.lower()
        if extension not in FONT_EXTENSIONS:
            raise Refusal("unexpected_file", str(path), f"'{extension}' is not a font extension")
        stem = path.stem
        match = FILENAME_RE.match(stem)
        if not match:
            raise Refusal(
                "filename_scheme",
                str(path),
                "name must be <family-id>-<weight>[-italic].<ttf|otf>",
            )
        if match.group("family") != family_id:
            raise Refusal(
                "filename_family_mismatch",
                str(path),
                f"file names family '{match.group('family')}' in directory '{family_id}'",
            )
        claimed_weight = int(match.group("weight"))
        claimed_italic = bool(match.group("italic"))
        font_id = stem
        if font_id in seen_ids:
            raise Refusal("duplicate_font_id", str(path), f"id '{font_id}' already used by {seen_ids[font_id]}")
        seen_ids[font_id] = path

        data = path.read_bytes()
        try:
            face = sfnt.read_face(data)
        except sfnt.FontError as error:
            raise Refusal("font_unreadable", str(path), f"{error.code}: {error.message}") from error

        if face.weight_class != claimed_weight:
            raise Refusal(
                "weight_mismatch",
                str(path),
                f"filename claims {claimed_weight}, OS/2 usWeightClass says {face.weight_class}",
            )
        if face.italic != claimed_italic:
            raise Refusal(
                "italic_mismatch",
                str(path),
                f"filename {'claims' if claimed_italic else 'does not claim'} italic, the face says {face.italic}",
            )
        key = (face.weight_class, face.italic)
        if key in seen_weights:
            raise Refusal(
                "duplicate_weight",
                str(path),
                f"weight {face.weight_class}{' italic' if face.italic else ''} already provided by {seen_weights[key]}",
            )
        seen_weights[key] = font_id

        declared_name = manifest["name"].strip()
        font_family_name = (face.typographic_family or face.family).strip()
        if declared_name and font_family_name != declared_name:
            raise Refusal(
                "family_name_mismatch",
                str(path),
                "the font calls its family '" + font_family_name + "', family.json says '" + declared_name + "'",
            )

        if face.fs_type & 0x0002:
            raise Refusal(
                "no_embedding_permission",
                str(path),
                f"OS/2 fsType 0x{face.fs_type:04x} forbids embedding, which a document-producing app needs",
            )

        digest = sha256_bytes(data)
        relative = f"files/{digest[0:2]}/{digest}{extension}"
        names = sfnt.read_name_table(data, sfnt.read_table_directory(data))
        copyright_text = names.get(0, "").strip()

        fonts.append(
            FontEntry(
                font_id=font_id,
                source_path=path,
                data={
                    "family": family_id,
                    "style": (face.typographic_subfamily or face.subfamily or "Regular"),
                    "weight": face.weight_class,
                    "width": face.width_class,
                    "italic": face.italic,
                    "postscript_name": face.postscript_name,
                    "format": FONT_EXTENSIONS[extension],
                    "file": relative,
                    "bytes": len(data),
                    "sha256": digest,
                    "font_version": face.version,
                    "added_at": "",
                    "deprecated": False,
                },
                copyright=copyright_text,
            )
        )

    declared_ids = set(declared.values())
    missing = sorted(weight for weight, font_id in declared.items() if font_id not in seen_ids)
    if missing:
        raise Refusal(
            "weight_missing",
            str(family_dir),
            "declared weight(s) " + ", ".join(str(weight) for weight in missing) + " have no file",
        )
    undeclared = sorted(font_id for font_id in seen_ids if font_id not in declared_ids)
    if undeclared:
        raise Refusal(
            "weight_undeclared",
            str(family_dir),
            "file(s) " + ", ".join(undeclared) + " are not declared in family.json",
        )

    # The licence block names the file the tree ships AND the hash of the bytes
    # it ships. qcore-fonts' parser requires licence.file_sha256 (64 lower-case
    # hex) and refuses an index without it, so the builder must never emit a
    # licence block it cannot back with a file.
    licence_bytes = licence_text.encode("utf-8")
    family_data = {
        "name": manifest["name"],
        "name_ar": manifest.get("name_ar", ""),
        "designer": manifest["designer"],
        "languages": manifest["languages"],
        "licence": {
            "spdx": manifest["licence"]["spdx"],
            "name": manifest["licence"].get("name", manifest["licence"]["spdx"]),
            "url": manifest["licence"].get("url", ""),
            "file": f"licences/{family_id}.txt",
            "file_sha256": sha256_bytes(licence_bytes),
        },
        "weights": {str(weight): declared[weight] for weight in sorted(declared)},
    }
    return FamilyResult(
        family_id=family_id,
        data=family_data,
        fonts=fonts,
        licence_text=licence_text,
        licence_bytes=licence_bytes,
    )


def build(families_dir: Path, out_dir: Path, generated_at: str, library_version: str) -> dict:
    results = [load_family(path) for path in sorted(p for p in families_dir.iterdir() if p.is_dir())]
    if not results:
        raise Refusal("no_families", str(families_dir), "no family directory found")

    families = {}
    fonts = {}
    notices = []

    for result in results:
        families[result.family_id] = result.data
        for entry in result.fonts:
            if entry.font_id in fonts:
                raise Refusal("duplicate_font_id", str(entry.source_path), "id '" + entry.font_id + "' is not unique")
            entry.data["added_at"] = generated_at[:10]
            fonts[entry.font_id] = entry.data
            notices.append(
                "- " + entry.data["postscript_name"] + " (" + result.data["name"] + ", " + entry.data["style"] + "): "
                + (entry.copyright or "no copyright string in the font")
            )

    index = {
        "schema": SCHEMA_VERSION,
        "library": LIBRARY_NAME,
        "library_version": library_version,
        "generated_at": generated_at,
        "notice": "licences/OFL-1.1.txt",
        "families": families,
        "fonts": fonts,
        "excluded": {},
    }
    if contains_array(index):
        raise Refusal("index_has_array", str(out_dir), "the index must contain objects only")

    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "files").mkdir(parents=True)
    (out_dir / "licences").mkdir(parents=True)
    for result in results:
        (out_dir / "licences" / (result.family_id + ".txt")).write_bytes(result.licence_bytes)
        for entry in result.fonts:
            target = out_dir / entry.data["file"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(entry.source_path, target)

    (out_dir / "licences" / "OFL-1.1.txt").write_bytes(licences_dir_text().encode("utf-8"))
    verify_licence_files(out_dir, families)
    (out_dir / "index.json").write_bytes(canonical_json(index) + b"\n")
    notice_lines = [
        "# FontDraft font library: notices",
        "",
        "Every font in this library is redistributed under the licence named in `index.json` for its family, with the family's own licence file beside it in `licences/`.",
        "",
        "## Copyright strings, read from each font's own name table",
        "",
    ] + sorted(notices)
    (out_dir / "NOTICE.md").write_text("\n".join(notice_lines) + "\n", encoding="utf-8")
    return index


def verify_licence_files(out_dir: Path, families: dict) -> None:
    """Every licence the index names is on disk with the bytes it declares.

    Called before index.json is written: an index whose licence block points at
    a file the tree does not ship, or ships different bytes for, is refused here
    rather than published and discovered by a reader.
    """
    for family_id, family in sorted(families.items()):
        block = family.get("licence", {})
        relative = block.get("file", "")
        declared = block.get("file_sha256", "")
        if not relative:
            raise Refusal("licence_file_absent", str(out_dir), f"family '{family_id}' names no licence file")
        path = out_dir / relative
        if not path.is_file():
            raise Refusal(
                "licence_file_absent",
                str(path),
                f"family '{family_id}' names '{relative}', which the tree does not ship",
            )
        actual = sha256_bytes(path.read_bytes())
        if actual != declared:
            raise Refusal(
                "licence_hash_mismatch",
                str(path),
                f"sha256 is {actual}, the index says {declared}",
            )


def licences_dir_text() -> str:
    canonical = Path(__file__).resolve().parent.parent / "licences" / "OFL-1.1.txt"
    if not canonical.is_file():
        raise Refusal("canonical_licence_missing", str(canonical), "licences/OFL-1.1.txt is absent")
    return _read_text(canonical)


def check(out_dir: Path) -> list[str]:
    """Re-verify a published tree against the index it ships. Returns problems."""
    problems: list[str] = []
    index_path = out_dir / "index.json"
    if not index_path.is_file():
        return [f"{index_path}: absent"]
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [f"{index_path}: not JSON: {error}"]
    if contains_array(index):
        problems.append(f"{index_path}: contains a JSON array")
    if index.get("schema") != SCHEMA_VERSION:
        problems.append(f"{index_path}: schema is {index.get('schema')}, this tool writes {SCHEMA_VERSION}")

    fonts = index.get("fonts", {})
    if not isinstance(fonts, dict) or not fonts:
        problems.append(f"{index_path}: no fonts")
        return problems
    for font_id, entry in sorted(fonts.items()):
        relative = entry.get("file", "")
        path = out_dir / relative
        if not path.is_file():
            problems.append(f"{font_id}: file '{relative}' is absent")
            continue
        data = path.read_bytes()
        digest = sha256_bytes(data)
        if digest != entry.get("sha256"):
            problems.append(f"{font_id}: sha256 is {digest}, index says {entry.get('sha256')}")
        expected = f"files/{digest[0:2]}/{digest}{path.suffix}"
        if relative != expected:
            problems.append(f"{font_id}: file path '{relative}' is not content addressed ('{expected}')")
        if len(data) != entry.get("bytes"):
            problems.append(f"{font_id}: {len(data)} bytes, index says {entry.get('bytes')}")
        family = entry.get("family", "")
        if family not in index.get("families", {}):
            problems.append(f"{font_id}: family '{family}' is not in the index")
    for family_id, family in sorted(index.get("families", {}).items()):
        block = family.get("licence", {})
        relative = block.get("file", "")
        declared = block.get("file_sha256", "")
        if not relative:
            problems.append(f"{family_id}: licence names no file")
        elif not (out_dir / relative).is_file():
            problems.append(f"{family_id}: licence file '{relative}' is absent")
        elif not declared:
            problems.append(f"{family_id}: licence block has no file_sha256")
        else:
            actual = sha256_bytes((out_dir / relative).read_bytes())
            if actual != declared:
                problems.append(f"{family_id}: licence '{relative}' sha256 is {actual}, index says {declared}")
    for family_id, family in sorted(index.get("families", {}).items()):
        for weight, font_id in sorted(family.get("weights", {}).items()):
            if font_id not in fonts:
                problems.append(f"{family_id}: weight {weight} names missing font '{font_id}'")
            elif fonts[font_id].get("weight") != int(weight):
                problems.append(
                    f"{family_id}: weight {weight} names '{font_id}' whose entry says {fonts[font_id].get('weight')}"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or check the FontDraft library index.")
    parser.add_argument("command", choices=("build", "check"))
    parser.add_argument("--families", default="families", type=Path)
    parser.add_argument("--out", default="dist", type=Path)
    parser.add_argument("--generated-at", default="")
    parser.add_argument("--library-version", default="")
    parser.add_argument("--print-hash", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "build":
        if not args.generated_at or not args.library_version:
            print("build needs --generated-at and --library-version so the output is reproducible", file=sys.stderr)
            return 2
        try:
            index = build(args.families, args.out, args.generated_at, args.library_version)
        except Refusal as refusal:
            print(f"refused: {refusal.code}: {refusal.path}: {refusal.message}", file=sys.stderr)
            return 1
        if args.print_hash:
            print(index_hash(index))
        print(
            f"built {args.out}: {len(index['families'])} families, {len(index['fonts'])} fonts, "
            f"hash {index_hash(index)}"
        )
        return 0

    problems = check(args.out)
    for problem in problems:
        print(f"check: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"check: {args.out} matches its index")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
