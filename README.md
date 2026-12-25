# Typst test corpus

[![CI](https://img.shields.io/github/actions/workflow/status/sagikazarmark/typst-editor-corpus/ci.yaml?style=flat-square&label=CI)](https://github.com/sagikazarmark/typst-editor-corpus/actions/workflows/ci.yaml)

Frozen source files and complete starter projects for testing Typst editors.
The model inputs and integrity checks work offline. Browser projects also
need a one-time font download. No editor, Rust, Node.js or system font
installation is required to maintain the corpus.

```sh
python3 corpus.py check
```

Use Python 3.11 or newer. `check` verifies the two manifests and every file
under `data/` against [checksums.json](checksums.json). It also checks package
names and versions, entrypoints, dependency references, fonts and font notices.
Only the Git-ignored `.ttf` files may be absent. Any installed font must
match its pin. CI checks the checkout and installs the fonts.

For browser projects, use `python3 corpus.py fonts` with `curl` and `ar`
available. It verifies all 24 font files, installing missing fonts from the
pinned sources without rebuilding the templates. Use `--offline` or `OFFLINE=1`
to require installed files or cached downloads. If a local font is corrupt,
remove that file and repeat the command.

## What to consume

| Path | Contents |
| --- | --- |
| [samples.json](samples.json) | Universe `name:version` → SHA-256 of the original archive |
| `data/templates/NAME/` | Model inputs: `.typ` files relative to the template directory, `.package` (`name@version`) and `.entrypoint` |
| `data/notices/NAME/` | Sample package metadata, READMEs and available upstream license notices |
| [starters.json](starters.json) | Pinned starter versions, archive checksums, package dependencies and font selections |
| `data/packages/NAME/VERSION/` | Complete starter and dependency packages, shared across projects |
| `data/fonts/FAMILY/` | Tracked notices and locally installed `.ttf` files |

The model sample contains 179 source files from 80 templates. It is for parsing
and editing, not compilation. For a compilable project use one of the 63
starters. Read its project files from `data/packages/NAME/VERSION/PATH/`
(`path` defaults to `template`; `entrypoint` defaults to `main.typ`). Supply
the whole package as `@preview/NAME:VERSION` and each listed dependency in the
same namespace. Include only the listed font families. Keep multiple versions
of a dependency when different starters require them.

Consumers own their edits, test assertions, and generated project packs.
Keep all three outside this checkout.

## Updating the snapshot

Updates require `curl` and `ar` in addition to Python. Run from this directory:

```sh
python3 corpus.py sync             # rebuild from the two manifests
python3 corpus.py sync --offline   # same, using previously downloaded inputs
python3 corpus.py resample         # deliberately replace the model sample
```

`sync` verifies downloads by SHA-256 before extraction and rechecks cached
files in `cache/downloads/` before reuse. Remove the named cache file if a
digest check fails. The cache is disposable and ignored by Git. A missing
or invalid input stops the rebuild before replacing the snapshot.

`resample` reads the [live Universe index](https://packages.typst.org/preview/index.json),
chooses the latest numeric version of each template, sorts by name and takes
every twelfth entry starting with the first. It records the new archive digests
in `samples.json`, preserving existing pins for unchanged versions. It does
not upgrade browser projects. To change one sample instead, edit its entry
in `samples.json` and run `sync`.

### Adding or updating a starter

1. Download `https://packages.typst.org/preview/NAME-VERSION.tar.gz`.
   Inspect `typst.toml`, the template, dependencies, assets and licenses.
   Record the archive SHA-256 (`sha256sum` or `shasum -a 256`).
2. Edit `templates` in `starters.json`. Use a unique `name`, `version`,
   `sha256` and any non-default `path` or `entrypoint`. Set `entryImport`
   when the entrypoint imports a different package, as in `touying-aqua`.
3. Compile with an isolated Typst package cache to identify transitive imports.
   List every required `name:version` under the starter's `dependencies` and
   pin each archive once in the top-level `dependencies` map. Remove unused
   pins. This is an explicit lock, not a package resolver.
4. List any extra `fonts` by family. For Google Fonts, pin the revision and
   both the font file and its adjacent `OFL.txt` by SHA-256.
5. Run `python3 corpus.py sync`, then `python3 corpus.py check`. Review the
   data and manifest changes and exercise them in the consuming editor.
   Commit the manifests, `data/` and `checksums.json` together.

Rebuilding replaces `data/`, including obsolete files. Never edit generated
files or checksums by hand. Preserve hidden files and `.gitattributes` when
copying this repository; some fixtures rely on exact CRLF bytes.

## Provenance and licenses

The maintenance code is available under [MIT](LICENSE-MIT) or
[Apache-2.0](LICENSE-APACHE). The third-party material in `data/` retains
its own terms. See each package's `typst.toml`, license files and README,
the sample notices, and the licenses next to the fonts.

Most packages come from [Typst Universe](https://typst.app/universe/).
The `source: "typesetter"` entries and four font families come from a pinned
[Typesetter](https://codeberg.org/haydn/typesetter) revision. Liberation Serif
comes from Debian's `fonts-liberation2`; the remaining font families come
from [Google Fonts](https://github.com/google/fonts). Exact revisions and
checksums are in `starters.json`.

### Cover artwork substitutions

The university logos in [Classic UniPi Thesis](data/packages/classic-unipi-thesis/0.1.0/README.md)
and [Classic UNI Thesis](data/packages/classic-uni-thesis/0.1.0/README.md) are
excluded from the upstream package licenses. This corpus replaces them with
an original [open book illustration](replacements/book.svg) and its
[PNG rendering](replacements/book.png), available under the same MIT or
Apache-2.0 terms as the maintenance code. The upstream filenames, image
dimensions and Typst sources are preserved. References to the logos in the
upstream documentation describe the original packages.

`sync` and `resample` verify the upstream archive digests before applying the
substitutions. `check` verifies the resulting files against the replacements.
Review the artwork and update `COVER_REPLACEMENTS` before advancing either version.
