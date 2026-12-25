# Moving from APainty 0.x

This is a replacement, not an in-place upgrade. It retains the agent's **painting vocabulary** and `.apt` gesture scripts as a starting point, not the old Node API, byte-level results or project files.

1. Preserve the old repository, projects, scripts and the runtime needed to open them. With that version, export layered PSD for external editing, a flattened PNG as a visual oracle, and separate transparent PNGs for materials you want to re-edit in APainty. Save names, blend modes, clipping and canvas dimensions.
2. Install this package in a new virtual environment. Use a new `-p` directory. Create the same canvas with `bg=none`, `import` the paint layers bottom-up, then recreate clipping, masks and opacity. Alternatively export an isolated-stack OpenRaster file from an editor and `import painting.ora`. PSD reading and 0.x history conversion are **not** implemented.
3. To port a script, prepend `new WxH ...` to a copy, `apainty -p scratch.apaint --dry-run run copy.apt`, fix the first diagnostic, and repeat. Confirm actual rendering with `--trial`, adding `view out=...` to the script. Rebalance lighting and brush sizes against the saved oracle. Numerical defaults and model behavior changed.
4. Start clean history at the converted base, name a checkpoint and record the new script. Do not overwrite the original files.

| Previous pattern | 1.0 equivalent |
| --- | --- |
| Node bin / JS entry | `apainty` or `python -m apainty`; `Project.run` or JSON Lines for integration. |
| One undo per command within a batch | One undo per committed request. Put `undo`, `restore` and `checkpoint` in their own calls. |
| Unlabelled or colliding layer names | Unique names with stable IDs within each state; explicit duplicate names are rejected by `layer set`. |
| `signal wob=...` | `signal set wob "sin(length*.1)"`; `where(test,a,b)` instead of C-style ternary. No executable JS. |
| `artoil artflat artdry artroller artknife artknifeload artwater artwash` | `oil oilflat drybrush roller knife loaded-knife watercolor wash`. Try `acrylic` for low pickup and `blender` for continuous mixing. |
| Brush aliases / presets missing from `help brushes` | Create a measured replacement from the nearest preset, then `brush save NAME`. Parameter names are strict; use `help parameters`. |
| Colour interpolation implicit | `space=oklab` default; `space=srgb` for channel interpolation or `linear` for linear light. |
| Standalone commands drawing pre-shaped solids | No object library. Lay down silhouettes and directional brushwork, then model and inspect them. |
| Legacy examples & npm lifecycle | Four new scripts, one JPEG each. `python -m tools.examples status|render|check|verify`. |

The standalone source archive contains the **contents of the repository root**, including dotfiles. In GitHub Desktop, first commit or back up local work and create a replacement branch. Remove the previous tracked source from the working tree, not `.git`, then copy the extracted contents (including `.github`, `.gitignore` and `.gitattributes`) to the root. Review additions and deletions, run the checks in [CONTRIBUTING](../CONTRIBUTING.md), commit and push. This replaces tracked files without discarding Git history or requiring a force push.
