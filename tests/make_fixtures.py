"""Write the three-family fixture tree the tests and the golden hash use.

Deterministic: every font is forged from fixed arguments, every licence file is
the repository's canonical OFL text, so a build of this tree is byte-identical
on every machine and the golden index hash means something.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "tools"))

import forge_font  # noqa: E402

FIXTURE_FAMILIES = {
    "alpha-sans": {
        "name": "Alpha Sans",
        "name_ar": "",
        "designer": "Fixture Foundry",
        "languages": "en",
        "licence": {"spdx": "OFL-1.1", "name": "SIL Open Font License 1.1", "url": "https://openfontlicense.org"},
        "weights": {"400": "alpha-sans-400", "700": "alpha-sans-700"},
    },
    "beta-serif": {
        "name": "Beta Serif",
        "name_ar": "",
        "designer": "Fixture Foundry",
        "languages": "en",
        "licence": {"spdx": "OFL-1.1", "name": "SIL Open Font License 1.1", "url": "https://openfontlicense.org"},
        "weights": {"300": "beta-serif-300-italic"},
    },
    "gamma-mono": {
        "name": "Gamma Mono",
        "name_ar": "",
        "designer": "Fixture Foundry",
        "languages": "en",
        "licence": {"spdx": "OFL-1.1", "name": "SIL Open Font License 1.1", "url": "https://openfontlicense.org"},
        "weights": {"500": "gamma-mono-500"},
    },
}


def _write_family(root: Path, family_id: str, manifest: dict) -> None:
    directory = root / family_id
    (directory / "files").mkdir(parents=True)
    (directory / "family.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    shutil.copyfile(REPO / "licences" / "OFL-1.1.txt", directory / "LICENSE.txt")
    (directory / "SOURCE.txt").write_text("Fixture family, forged by tests/forge_font.py. Not a real font.\n", encoding="utf-8")


def make_fixtures(dest: Path) -> Path:
    """Write the fixture tree under `dest` and return `dest`."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)

    _write_family(dest, "alpha-sans", FIXTURE_FAMILIES["alpha-sans"])
    (dest / "alpha-sans" / "files" / "alpha-sans-400.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Regular", weight=400)
    )
    (dest / "alpha-sans" / "files" / "alpha-sans-700.ttf").write_bytes(
        forge_font.build_font(family="Alpha Sans", subfamily="Bold", weight=700)
    )

    _write_family(dest, "beta-serif", FIXTURE_FAMILIES["beta-serif"])
    (dest / "beta-serif" / "files" / "beta-serif-300-italic.ttf").write_bytes(
        forge_font.build_font(family="Beta Serif", subfamily="Italic", weight=300, italic=True)
    )

    _write_family(dest, "gamma-mono", FIXTURE_FAMILIES["gamma-mono"])
    (dest / "gamma-mono" / "files" / "gamma-mono-500.ttf").write_bytes(
        forge_font.build_font(family="Gamma Mono", subfamily="Medium", weight=500)
    )
    return dest


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/fixtures")
    make_fixtures(target)
    print(f"fixtures written to {target}")
