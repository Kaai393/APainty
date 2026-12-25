# APainty · working agreement

**When painting:** you operate a raster pen. Coordinates are a plan, not evidence. Look at a rendered PNG before declaring the image finished.

1. Run `apainty -p WORK --json info brief=1`. For a new job choose a fresh `WORK` directory and start with `new 1024x1280 bg=#d7c7af seed=73`. Do not use `force=1` on someone else's work.
2. Plan one pass at a time: value groups → silhouettes → form → accents. Use `.apt` or a JSON batch, not one process per dab. Keep the returned `revision`.
3. Paint each independently revisable material on its own layer. Prefer 3–6 meaningful pen samples with pressure over a dense list of dots. `x,y,p,tiltX,tiltY` uses canvas pixels, pressure 0..1, tilt axes −1..1. `#hex` in a shell needs quotes.
4. End a pass with `view out=pass.png max=800`. **Open that file.** `view at=413,255 zoom=4 size=520x420 rulers=1` checks a detail. `pick 413,255`, `measure rect=...`, and `compare` answer numeric questions.
5. For uncertain edits use `--trial --expect N` with a distinct proof path. Decide from the image, then submit the chosen edits *without* `--trial` using the same expected revision. Conflict → inspect again. Bad command → fix and retry the whole batch, not the suffix.
6. Before delivery: hide guides/sketch, check values and edges, `export final.png` and `export final.psd` as needed. Keep the project directory for editability. Never substitute a generated preview for a script render.

Find exact syntax in `apainty help COMMAND`, [the compact workflow](docs/AGENT.md) and [the tool guide](docs/TOOLS.md). `apainty -p WORK serve` reads JSON Lines; [protocol](docs/PROTOCOL.md).

**When changing the engine:** read [architecture](docs/ARCHITECTURE.md) and [contributing](CONTRIBUTING.md). Keep changes offline, deterministic and reversible. Preserve the shared paint gate. Add a pixel or protocol assertion for the behavior and run the release checks. No script-loaded code or whole-object stamps.
