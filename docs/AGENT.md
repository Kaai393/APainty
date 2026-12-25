# Agent field guide

Read **one** row for the problem in front of you. For exact flags: `apainty help stroke`, `apainty help filter_options`, `apainty help parameters`. The complete [command index](REFERENCE.md) is generated, not hand-maintained.

| Need | Action |
| --- | --- |
| Orient | `info brief=1` → active ID, colour, brush, selection box. `layer list` is bottom to top, with parent IDs. |
| Find space | `view max=800 rulers=1 grid=auto out=map.png`. Invert the returned mapping: `canvas = (proof − offset) / scale` per axis. Coordinates refer to edges, pixel centres are i + 0.5. |
| Establish a material | `layer new name=Coat` then `shape d="M…Z" gradient="#873 #fea"` or draw an enclosing line and `fill x,y tol=8 grow=1`. Store colours with `swatch set ochre #c07838`. |
| Turn a form | `form layer=Coat dir=135 round=35 smooth=4 shade=.9 light=.58`. Use broad gradients **and** strokes following the surface. `steps=2` for graphic planes. |
| Add specific shade | `layer new clip=1 blend=multiply name=Fold` then `stroke pts="80,30,.1 151,142,.82 144,243,.07" brush=soft size=57 color=#795076`. Make shadows cooler than local colour, not just black. |
| Place a cast shadow | `castshadow from=Hair onto=Face dir=135 dist=18 blur=7 contact=3`. Caster above receiver. One light direction throughout. |
| Refine | `view rect=260,330,115,120 zoom=5 rulers=1 out=detail.png`. Use thin pressure strokes and few well-placed highlights. Saturation and edge contrast direct attention. |
| Correct | `select ellipse 334 241 30 16 feather=4; move 3 -2; select none`. Use a mask instead of erasing a valuable edge. `layer set lock=alpha` for recolouring without spilling. |
| Check | `view max=260 grayscale=1 flip=1 out=small.png; palette n=5; measure`. Is the subject readable as a thumbnail? Are two nearby masses merging? Is the darkest accent where it belongs? |
| Deliver | `view out=clean.png; export final.png depth=16; export final.psd`. `view` shows a checker under transparency. Export has no rulers or proof overlays. |

## A pass, not a prompt

The engine never invents a composition. Work from big decisions to small ones. An effective 1200 px painting often needs 5–12 observed passes:

1. **Map.** State focal point, light azimuth, horizon and negative spaces. Reserve 10–15% margin unless a crop is intentional. Use three values first. Check a flipped thumbnail.
2. **Block.** Work back to front. On transparent layers build connected silhouettes; give each a name. Keep the distinction between local colour, lighting and texture. Don't trace details that won't survive at final scale.
3. **Model.** `form` is an initial rounded-volume hypothesis, not anatomy. Reduce its opacity or replace its shadow where a plane turns differently. Use a hard contact and softer projected edge for depth. Preserve reflected colour in occlusion.
4. **Unify.** A clipped glaze can cool distant elements. Shift saturation and edge softness before adding more detail. Lit hair groups should read first as ribbons of mass; then add `strands` and a few cross-contour accents. Do not distribute finishing noise equally across the canvas.
5. **Inspect and repair.** Compare to a checkpoint. Test a competing pass in trial mode and review both images, especially eyes, hand shapes, occlusion, tangencies and unintended edges. Undo the whole pass if necessary. At export size remove overlays and check alpha against a light and a dark proof background.

## Small reproducible pass

```apt
new 520x380 bg=#232637 seed=8
layer set name=Fruit
shape d="M144 170 C111 89 243 65 267 98 C320 50 421 102 388 205 Q328 338 230 295 Q169 287 144 170Z" gradient="#fba144 #e94d3c #a32448"
form round=95 smooth=9 sss=.5 dir=137 spec=.31
layer new name=Glaze clip=1 blend=screen opacity=.52
stroke brush=soft size=52 pts="155,184,.18 169,128,.89 248,110,.11" color=#ffc470
layer new name=Stem
stroke brush=oilflat size=12 pts="267,110,.82 265,81,1 279,42,.65" color=#82613d
castshadow from=Stem onto=Fruit dist=9 blur=3
view out=study.png max=480
```

For a second pass, run `checkpoint block` **as its own invocation**, then a trial `-c 'rimlight layer=Fruit dir=312 dist=8; compare to=block out=delta.png; view out=try.png'`. Compare the two proofs yourself: `compare` measures change, not artistic merit.

## Quick diagnoses

- **Nothing happened:** check active ID, ancestors' visibility, mask edit state, brush pressure and selection. Zero coverage differs from `select none`. Use `view layer=ID` to isolate raw paint.
- **Everything tinted:** `brush` and `color` are sticky. Use one-shot `stroke brush=… color=…`, `select none`, `symmetry off`, `guide off`, `mask edit off` where applicable. Choose a named preset to clear sticky overrides.
- **Dirty oils:** use a clean transparent layer. `sample=all` deliberately picks up visible lower layers. Increase `load`, lower `pickup` or `mix`.
- **Flat vector look:** vary local value across the silhouette; soften turning edges but keep contact shadows. Restrict the sharpest marks to a focal region. Use `.5–2 px` tapered strands and material-coloured keylines, not a uniform black outline.
- **Undo too large:** a batch is one revision. Split by decision, not by every mark. Named checkpoints outlive redo branches.
- **Need fewer tokens:** `--brief --json`, or `brief:true` in [serve](PROTOCOL.md). Use `view rect=` rather than sending a full sheet back into context.

More: [pen and media](BRUSHES.md) · [editing, lighting and output](TOOLS.md) · [source studies](../examples).
