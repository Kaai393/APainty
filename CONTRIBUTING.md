# Contributing to APainty

## Environment and gates

Use Python 3.11–3.13 in a virtual environment. From the repository root:

```sh
python -m pip install -e ".[dev]"
ruff format --check apainty tests tools
ruff check apainty tests tools
python -m mypy apainty
python -m pytest -q
python -m tools.reference --check
python -m tools.examples check
python -m tools.examples verify
python -m build
python -m tools.release
```

The unit suite tests numeric and compositing invariants, storage/reopening, stale writers, rollback, masks, selections, media, transformations, the CLI process, public documentation and file exchange. `psd-tools` is a test-only independent reader. `tools.examples verify` actually renders the four studies in temporary projects and compares against the checked-in images. It is slower and distinct from metadata-only `check`. CI runs tests on Linux, Windows and macOS and performs reference, replay, wheel and source-archive checks on Linux. `python -m tools.benchmark` prints observations from the local machine, not guaranteed thresholds.

## Where a change belongs

1. Keep geometry, coverage, pigment and layer policy separate. Read [the architecture](docs/ARCHITECTURE.md). Work on a bounded patch whenever possible. Do not call global random functions; pass a `numpy.random.Generator` derived from the explicit seed.
2. A new verb belongs in a cohesive command module with `@command`, positional arity, option names and a short public docstring. Use typed `Call` accessors and `PaintError`/`require` for expected failures. Register new modules in `runtime.load_commands`. Commands must never perform their own commits; use `Document.paint` for marks and the staged `publish` sink for artifacts.
3. A brush generally belongs in `presets.py` as a data recipe. Numeric bounds, public defaults, controller names and presets are consumed by the renderer and reference generator. A new filter needs an entry in `effects.FILTERS`, a pure kernel and an assertion on a tiny known image. Keep whole-character stamps and remote image generation out of the instrument.
4. Reproduce the problem in a small failing test. Assert a property of the output (pixel math, alpha, bounds, structure, revision or error details), not just a success code. Include a corrupt/invalid case and undo/reopen tests when adding state. Run the gates above. Regenerate `docs/REFERENCE.md` with `python -m tools.reference` and document semantics in the relevant manual. Every fenced `apt` example in the manuals must be runnable in a fresh project.
5. Never silently reinterpret a persisted plane or protocol field. Bump the appropriate format/protocol version and provide a reversible migration and a reader fixture. Breaking API, syntax or storage changes require release notes and a major version.

## Study lifecycle

Run `python -m tools.examples status`. For a deliberate repaint edit `examples/ID.apt`, run `python -m tools.examples render ID`, inspect the JPEG at full and thumbnail scale, and commit the script, one JPEG and the updated manifest together. Omit `ID` to render all. No imported assets or embedded finished objects; the actual CLI engine renders each study. Keep paths, dimensions and briefs stable to make differences reviewable. At a major release repaint all four from blank canvases and replace, rather than accumulate, previous previews. History belongs in Git. The tool never deletes a contributor's script automatically.

## Shipping

Synchronize `pyproject.toml` and `apainty.__version__`, update `CHANGELOG.md`, and run all checks. `python -m build` produces a wheel and Python source distribution; these install the instrument. `python -m tools.release` independently produces `dist/APainty-VERSION.zip` plus a SHA-256 sidecar. This latter archive is the **whole repository** with dotfiles, tutorials and studies, not the wheel. Its paths and timestamps are fixed. Review the release allowlist when adding source types. Extract into a new directory and smoke-test the package before publishing. Never publish a virtual environment or a `.apaint` project.
