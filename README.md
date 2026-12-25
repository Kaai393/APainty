# APainty 1.0

**A local raster painting instrument for agents.** Tell the pen where it went and how it was held. Inspect the resulting pixels, change your mind, and keep painting. No browser, hosted model, tablet driver, or network service is involved.

This is a clean implementation of the [APainty](https://github.com/Kaai393/APainty) concept, not a patch to the 0.x tree. The executable is still `apainty`. The implementation, project format and language bindings are new. **Python replaces Node; old project directories are not opened in place.** See [migration](docs/MIGRATION.md) before reusing scripts.

## Start

Use CPython 3.11–3.13 with pip in a virtual environment. From this directory:

```sh
python -m venv .venv
# macOS / Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install .
apainty --version
apainty -p first.apaint --brief run examples/alice.apt
apainty -p first.apaint view out=proof.png max=720
apainty -p first.apaint export alice.psd
```

`python -m apainty` is equivalent to the installed command. `first.apaint` is a directory; use a fresh location when running a study. For a disposable render, use `python -m tools.examples render alice` from this checkout. This overwrites the checked-in Alice proof, not your painting.

## Make a first mark

Save this as `pearl.apt` (UTF-8) and run `apainty -p pearl.apaint run pearl.apt`:

```apt
new 640x480 bg=#102637 seed=17
gradient type=radial from=210,142 to=580,449 stops="#468581 #203952 #0a101e"
layer new name=Pearl
ellipse 323 237 151 147 gradient="#b9e6e7 #7461ab #502956"
form round=150 dir=135 elev=38 dark=.48 spec=.88 gloss=58
rimlight dir=318 dist=5 color=#fcaf90 opacity=.8
layer new name=Glaze clip=1 blend=screen
stroke pts="195,229,.1 233,169,.8 304,121,.05" brush=soft size=42 color=#fff4ce
dot 249,154 brush=glint size=42 color=#ffffff
view out=pearl.png
```

Inspect `pearl.png`. A **pass** is one invocation or one JSON request, not necessarily one stroke. Try two different lights without touching history:

```sh
apainty -p pearl.apaint checkpoint pearl
apainty -p pearl.apaint --trial -c 'rimlight layer=Pearl dir=25 dist=18; compare; view out=test.png'
apainty -p pearl.apaint --expect 2 -c 'rimlight layer=Pearl dir=25 dist=18; view out=accepted.png'
apainty -p pearl.apaint undo
```

`--expect 2` assumes exactly the initial pass and checkpoint above. Use the returned revision in an actual integration. `--dry-run` suppresses both project commits and output files. A rejected batch leaves the painting untouched. See the [transaction boundary](docs/PROTOCOL.md#failure-and-retry) for filesystem exceptions.

## What is in the box

- **Input:** a compact `.apt` language, single-command CLI, Python API and long-lived JSON Lines process. All dispatch through the same command registry. `apainty --json schema` exposes the vocabulary at runtime.
- **Marks:** 63 presets, tilt and pressure samples, tapered curves, brush-local expressions, gradient and sampled colours, alpha buildup, canvas grain, per-lane pigment pickup, watercolour edges, impasto and palette knife relief.
- **Editing:** 16-bit sparse RGBA tiles, isolated layer groups, masks, clipping chains, alpha locks, 26 blend modes, soft/saved selections, flood tools, clone, liquify, affine and corner-pin transforms, and 32 raster filters.
- **Illustration:** local-thickness lighting, cast shadows, line weighting, fiber guides, proportion studies and portrait detail. The marks, not a library of ready-made characters, define the composition.
- **Feedback:** zoomed proofs with coordinate transforms, exposure and palette measurements, change heat maps, revision guards, named checkpoints, undo/redo and project verification.
- **Exchange:** native-scale RGBA16 PNG, standard PNG, JPEG, WebP, layered Photoshop PSD and OpenRaster. ORA imports as a group. PSD is write-only. See [format boundaries](docs/TOOLS.md#exchange).

## Studies

Every image below is the output of its corresponding script. No imported images, screenshots, old preview files or external fonts are used. These are painted studies, not photographs. In particular, the last study explores softer portrait rendering rather than claiming photorealism.

| [Alice · A minute to spare](examples/alice.apt) | [Elf · Orchard sentinel](examples/elf.apt) | [Gumi · Tea at four](examples/gumi.apt) | [Teto · At the threshold](examples/teto.apt) |
| --- | --- | --- | --- |
| ![Alice with a pocket watch](examples/alice.jpg) | ![Elf in ivory with a blue jewel](examples/elf.jpg) | ![Gumi in red glasses holding tea](examples/gumi.jpg) | ![Adult Teto cosplayer at a door](examples/teto.jpg) |

## Find the right document

- **Painting agent:** [start here](AGENTS.md) → [working loop](docs/AGENT.md) → [brush manual](docs/BRUSHES.md) or [editing manual](docs/TOOLS.md).
- **Integration:** [Python, CLI and JSON protocol](docs/PROTOCOL.md) · [generated command reference](docs/REFERENCE.md).
- **Maintainer:** [architecture and storage](docs/ARCHITECTURE.md) · [contribution and testing](CONTRIBUTING.md) · [release notes](CHANGELOG.md) · [security and limits](SECURITY.md).

Runtime dependencies are listed in `pyproject.toml`. Install `python -m pip install -e ".[dev]"` for `python -m pytest`, type checks and independent PSD inspection. MIT-licensed code; see [LICENSE](LICENSE). Character names identify study subjects; no affiliation with their rights holders is implied.
