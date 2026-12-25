# Release notes

## 1.0.0 — first release of the replacement engine

**Breaking:** Python 3.11+ instead of the previous Node CLI. New project format and transaction semantics. No in-place 0.x reader or promise of pixel compatibility. See [migration](docs/MIGRATION.md).

- Replaced the command-per-edit model with atomic passes, trial proofs, guarded writes and checkpoint comparison. CLI, Python and JSON Lines share one dispatch path.
- Introduced sparse 16-bit content-addressed tiles, copy-on-write layer duplication, undo/redo, pinning, bounded verification and history pruning.
- Reimplemented stylus sampling, controlled brush parameters, media reservoirs, clipping, isolated group compositing, selections, transforms, filters and editable lighting passes.
- Added perceptual colour ramps, change heat maps, native-scale 16-bit PNG and PNG-stack OpenRaster exchange. The PSD writer preserves editable layer structure, group hierarchy, clipping and masks in RGB/8.
- Repainted the four studies and added replay checks, a generated command reference, executable guide snippets, source release tooling and CI.

The earlier MIT project by Kaai provided the concept, vocabulary and study briefs. This source distribution intentionally contains no 0.x program tree, project files or old study renders.
