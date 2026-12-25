# Architecture · format 1, protocol 1

## Decisions

- **The unit of intent is a pass.** The caller owns composition, feedback and intent. A batch commits all its paint decisions together. A trial creates observable artifacts without accepting state. A proof is not a scene graph. Pixel differences are measurements, never a judgment of beauty.
- **A mark is an input, not an object.** Paths, tangents, pressure and tilt are transient pen samples. Geometric fills make masks. Lighting and fiber tools emit ordinary paint layers that can be edited by every other tool. No dependency on remote models or a hidden asset catalogue.
- **One interpretation.** CLI argv, scripts, JSON requests and Python calls normalize to `Call`. A command has a declared surface, a single handler, and semantic validation near its implementation. The machine-readable index and the printable reference come from that declaration.
- **Stored and working representations differ.** Immutable 128 × 128 16-bit tiles keep sparse documents manageable; kernels use local float32 arrays. Python orchestrates, NumPy and SciPy run the dense math, AggDraw supplies subpixel paths, Pillow handles general image interchange. The cost is a scientific-Python environment and cold start. Keep an agent session open for many small decisions.

## Dependency direction

```text
cli / public Project.run
    → syntax.Call → runtime (history controls + registry dispatch)
                     ├── store → state + tile addresses
                     └── command modules → model.Document, render, kernels
                                              └── tiles, colour, geometry
```

`runtime.load_commands` uses a fixed list of package modules. There is no runtime discovery of code in working directories. Importing a command module registers handlers; core model, syntax and tile primitives are independent of that registry. Image output goes to the injected publication sink, not directly to the filesystem.

| Boundary | Modules | Invariant |
| --- | --- | --- |
| Request | `cli`, `syntax`, `registry`, `runtime` | One request → one ordered result or a `PaintError`. Validate finite numeric ranges, key names and arity. No string-based shell execution. |
| State | `model`, `tiles`, `store` | Stable layer identifiers, independent masks/relief, acyclic ordered groups, no first-child clips. No pickle or implicit project scripts. |
| Compositor | `color`, `render`, `layers` | Continuous clip runs modify the isolated base's colour before its blend/opacity is applied. Hidden parents hide the entire run. |
| Mark | `geometry`, `trajectory`, `signals`, `presets`, `brushes`, `marks`, `media` | Explicit random streams, bounded formulas, stroke-local accumulation and load, single final opacity. |
| Areas | `drawing`, `effects`, `transform`, `aids` | Selection gates paint. Filters are pure kernels also used by the FX pen. Resampling uses premultiplied colour. Whole-canvas transformations map all registered planes. |
| Illustration | `lighting`, `fibers`, `portrait` | Source masks and local frames produce regular raster passes. Shared lighting azimuth and colour functions. |
| Feedback | `inspect`, `compare`, `imaging` | Observations do not change the document unless explicitly saving a swatch. Proof overlays do not enter layer pixels. |
| Exchange | `imaging`, `psd`, `openraster` | Export does not flatten the working document. Verify binary output independently from the writer. |

## Spatial and colour conventions

`Box(x, y, right, bottom)` is half-open and uses edge coordinates. `grid()` returns broadcastable pixel centres. NumPy uses `[y, x, channel]`. Pen inputs with no pressure use preset pressures; timeline distances are canvas pixels. Vector input is flattened before rasterization; no live vector elements persist.

Public paint arrays are straight RGBA, sRGB primaries/transfer curve, values 0..1. Coverage, selection, height and masks are scalar fields, not colour. `over` implements source-over with a separate RGB blend function. For general blending, interpolate the incoming colour toward the blend result by backdrop alpha **before** source-over. Source-atop protects alpha during clip and lock operations. Blur, resampling and visible comparison premultiply first to avoid transparent-edge fringes. Gradients support sRGB, linear light and Oklab, premultiplying stop colours during interpolation.

`Document.paint` applies target validation, selection, mask edit routing, alpha lock and compositing. It also accumulates change bounds. For structural operations such as crop, resize, cut or moving a mask, use explicit plane operations: going through the normal deposit path would apply selection twice. A plane read is a copy. Writes quantize at the **same** boundary regardless of whether the next call runs in-process or after reopening. Tile clones share immutable arrays, never mutable working copies.

### Pressure, media and form

1. Sample smooth trajectories by cumulative arc distance. Compute normalized speed, tilt, tangent, curvature, pressure and seeded randomness. Evaluate bounded vector controllers; scatter and offset occur before calculating the final work region.
2. Rasterize oriented tips into a local stroke surface. Over/max/add decide overlapping coverage, independent of final stroke opacity. Material lanes project onto the path normal. Each maintains its own colour, load and tone and picks up a weighted sample of the underlying patch. Surface lighting derives normals from a separate height plane. Watercolour models granulation, boundary concentration and tide lines, not a time-stepped fluid solver.
3. `form` uses a Euclidean distance transform and local maximum filters at two scales to estimate a thickness ceiling. A rounded profile, smoothing and screen-space gradients yield normals. Light, reflected edge colour, subsurface tint and a specular lobe generate separate clipped passes. `outline` propagates nearest-body colour by a distance transform. `strands` rasterizes a tapered ribbon once per fiber to avoid density-dependent dark knots.

## Project storage

```text
PROJECT/
  HEAD.json                 format, revision, log[], cursor, pins{}
  objects/aa/bb…            address = SHA-256 of uncompressed bytes
  write.lock                advisory local writer lock
  out/view.png              optional, not part of history
```

`HEAD.json` is the commit point. Log entries contain a document address, timestamp and short label. A document object is canonical UTF-8 JSON with `state` and `planes`. Each plane stores its channel count and nonempty tile map `"left,top" → address`. `L#` is RGBA, `m:L#` a mask, `h:L#` relief, `sel` selection and `sel:NAME` a saved selection. Blobs are zlib streams of packed **little-endian uint16** rows with no padding. Tiles at right and bottom are cropped. Missing tiles are zero, including alpha. All-white masks are explicit. Immutable objects deduplicate across positions, states, pins and layer copies. The digest is an integrity address, not a signature or authentication mechanism.

1. Acquire `write.lock`, read and validate `HEAD`, compare `expect` if supplied. Resolve only needed tile bytes. The lock also serializes readers with compaction.
2. Execute against a private document. File outputs are temporary siblings of their destinations. Unknown commands, invalid geometry or exceptions discard the in-memory state and pending files. Dry runs skip object and file writes. Trial mode publishes requested files only.
3. On success, write new objects to temporary siblings, flush, and atomically replace. Unchanged references are reused. Only a different document address adds history. Serialize the reply before advancing the head. Increment the generation for any saved head change, including undo/redo and pins. Replace `HEAD.json` atomically.
4. Publish staged artifacts by per-file rename, then release the lock. A failure after head replacement can leave a committed painting and an incomplete set of output files. Inspect the revision; regenerate missing outputs rather than painting twice. See [protocol](PROTOCOL.md#failure-and-retry).
5. A crashed writer before head replacement can leave unreferenced objects. `prune keep=N` trims the log and takes a fresh lock to collect unreachable objects, including abandoned branches. Pinned documents are roots. `verify` checks address, zlib bounds, plane channel counts and expected tile lengths across reachable states. It does not delete anything.

Copy the full project directory while no writer is active. A network mount without local advisory locks and atomic same-directory replacement is not supported. `HEAD.json` format 1 has no implicit migration: reject unknown formats and convert to a new directory explicitly. Keep historical readers and test fixtures when evolving the format. The release ZIP is **source**, not a saved project.

## Working-set limits

A 2048² full RGBA float32 surface is 64 MiB. Sparse storage saves history space but a dense transform, isolated group or filter may require several such arrays at once. The canvas ceiling is 12,582,912 pixels total and 16,384 per side, not a memory guarantee. Default to 1024–2048 on a side and use regional proofs. Caps on layers, path samples, dabs, expression complexity and file decoding bound individual requests; they are not a process sandbox. See [security](../SECURITY.md).
