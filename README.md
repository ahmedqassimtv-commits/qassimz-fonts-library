# qassimz-fonts-library

The font library FontDraft serves: the source families, the tool that turns them
into a publishable tree, and the JSON Schema the index is validated against.

This repository is ORDER 66 **Stage A**. It holds no application code and no
engine code: FontDraft itself lives in `qassimz-core` as `apps/fontdraft`, and
the engine module that reads this index is `engine/qcore-fonts` there. Font
binaries never go into `qassimz-core`, and no engine file is touched here.

## What is in the tree

```
families/<family-id>/          one directory per family
    family.json                display names, designer, languages, licence, expected weights
    LICENSE.txt                the licence file that came with the release
    SOURCE.txt                 upstream repository, tag, commit, path, download date
    files/<family-id>-<weight>[-italic].<ttf|otf>
schema/index-1.json            the JSON Schema a published index must satisfy
licences/OFL-1.1.txt           the canonical SIL Open Font License 1.1 text
tools/build_index.py           ingest, verify, emit, check
tools/sfnt.py                  the sfnt reader the build uses (head, name, OS/2, post)
tools/validate_index.py        validate an index against the schema
tests/                         unit tests, the fixture tree, the golden hash
```

## Build, check, validate

```
python3 tools/build_index.py build --families families --out dist \
    --generated-at 2026-12-09T18:00:00Z --library-version 2026.12.1 --print-hash
python3 tools/build_index.py check --out dist
python3 tools/validate_index.py dist/index.json
```

`build` writes `dist/index.json`, `dist/files/<aa>/<sha256>.<ext>`,
`dist/licences/`, and `dist/NOTICE.md`. `--generated-at` and `--library-version`
are required so the output is reproducible: the same inputs produce the same
bytes and the same canonical hash, which is what the golden test asserts.

## The rules the tool enforces

Every refusal is a named code, printed as `refused: <code>: <path>: <reason>`.

| Code | Refused because |
|---|---|
| `licence_missing` | the family directory has no `LICENSE*`/`LICENCE*`/`OFL*`/`COPYING*` file |
| `licence_empty` | the licence file is shorter than 100 characters of text |
| `licence_not_ofl` | the family declares OFL-1.1 and the licence file does not mention the SIL Open Font License |
| `licence_file_absent` | the index names a licence file the published tree does not ship |
| `licence_hash_mismatch` | the licence file's bytes do not hash to the `file_sha256` the index declares |
| `weight_mismatch` | the file name claims a weight the font's own `OS/2.usWeightClass` does not state |
| `italic_mismatch` | the file name claims (or omits) italic and the face disagrees |
| `weight_missing` | `family.json` declares a weight the release does not contain. A weight is never invented |
| `weight_undeclared` | a file exists for a weight `family.json` does not declare |
| `family_name_mismatch` | the font's own family name (typographic family first) differs from `family.json` |
| `no_embedding_permission` | `OS/2.fsType` bit 1 forbids embedding, which a document-producing app needs |
| `font_unreadable` | the bytes are not an sfnt, a required table is absent, or a table runs past the end |
| `filename_scheme` | the file is not `<family-id>-<weight>[-italic].<ttf|otf>` |
| `duplicate_font_id` | two files produce the same font id |
| `unexpected_file` | anything in `files/` that is not a `.ttf`/`.otf` under the naming scheme |

Two structural rules, both checked in CI:

1. **Objects only.** No value in `index.json` is a JSON array, anywhere. The
   same bytes pass through `qcore-json`'s strict parser and the 64 KiB bridge,
   both of which reject arrays.
2. **Content addressed.** Every font path repeats its own SHA-256
   (`files/<first two hex>/<sha256>.<ext>`), so a published file is immutable and
   can be cached for a year. `check` re-verifies every hash, every path and every
   licence file.

Each family's `licence` block names the licence file in the tree (`file`) and
its SHA-256 (`file_sha256`), so a reader can verify the licence text it was given
is the one the index names. `build` refuses to write an index whose licence file
is absent or does not hash to the declared value, and `check` re-verifies both.

## Adding a family

1. Make `families/<family-id>/`, copy the release's static font files into
   `files/`, rename them to the scheme, and copy the release's own licence file.
2. Write `family.json` with `name`, `name_ar`, `designer`, `languages`,
   `licence` (`spdx`, `name`, `url`) and `weights`, where each weight maps to a
   font id. The declared weights must match the files exactly.
3. Write `SOURCE.txt`: upstream URL, tag, commit, the path inside upstream, and
   the download date.
4. Run `build` and `check`. If the tool refuses, the file is wrong or the family
   is not ours to ship; it is not a tool problem to work around.

## Licensing

A family ships only when its licence file is in this repository and its terms
allow redistribution and embedding in documents produced by a commercial desktop
application. Every family here is SIL Open Font License 1.1 with the licence file
from its own release. Excluded families are recorded in the published index's
`excluded` map with the reason, so the decision travels with the library.

Fixtures under `tests/` are forged by `tests/forge_font.py`: minimal sfnt files
with no outlines, used to test the parser and the refusals. They are not fonts
anyone can install, and they carry no licence question.

## Tests

```
python3 -m pytest -q
```

The suite covers the parser, every refusal code, the emitter's determinism, the
published-tree check, and the schema. The CI job also builds the three-family
fixture tree and compares its canonical index hash to
`tests/golden/fixture_index.sha256`, so a change to the emitted index shape
cannot pass silently.
