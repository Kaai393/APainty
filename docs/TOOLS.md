# Working with paint

Commands are case-sensitive below the verb. Unless noted, coordinates refer to the original canvas, not the proof. A rectangle is `x,y,width,height`. The canvas starts at top left, x increases right, y down. A positive geometric rotation turns clockwise. **Lighting** uses the direction to the source, 0° right, 90° above, 135° upper left. Options shown together in `help` form a union; a subcommand accepts only relevant options.

## Layer tree

`new 900x1200 bg=#fff dpi=144 seed=1 name="Study"` makes a filled Background and active transparent Layer 1; `bg=none` makes one transparent layer. `bg COLOR` later sets the fallback matte, not paint. IDs `L2` and `2` are equivalent. Names are unique and case-sensitive; quote spaces. `layer=ID` targets a tool without changing the active layer. Layer lists are bottom first.

| Command | Meaning |
| --- | --- |
| `layer new name=Hair [fill=#abc blend=normal opacity=1 clip=0 group=0]` | Insert above active and any clips. Optional **one** of `above=ID`, `below=ID`, `into=GROUP`. Selects new layer. |
| `layer select ID` · `layer show ID` · `layer hide ID` · `layer rename ID NAME` | Change focus, visibility or label. Hidden targets still accept marks with a warning. |
| `layer set [ID] opacity=.55 blend=multiply clip=1 visible=1 lock=alpha` | Properties are independent. `hidden=` is inverse of `visible=`. `lock=none|alpha|all`. Alpha lock preserves the existing silhouette. Group all-lock protects descendants. |
| `layer set ID ref=1` | One linework reference supplies default samples for `fill x,y` and `select color`; `ref=0` clears it. |
| `layer group A,B,C name=Fabric` · `layer ungroup ID` | Group consecutive siblings. Groups composite in isolation. Ungroup releases children and discards group properties and mask. |
| `layer move ID up|down|top|bottom` · `layer move ID into=G|above=X|below=X` | Reorder or reparent. Keep a clipping chain contiguous. The first child cannot be clipped. |
| `layer dup ID` · `layer del ID` · `layer clear ID` | Duplicate a subtree, remove it, or clear all pixels and height. Bare `clear` respects the selection and target mask. |
| `layer merge ID` · `layer flatten [bg=COLOR]` | Rasterize a group, merge a layer down, or replace the tree by its visible composite. Merge bottom clip first. A pair is merged in isolation; checkpoint before merging non-normal backdrops. |
| `mask add white|black|sel|alpha` · `mask edit on|off` | A single grayscale mask per layer/group. White shows, black hides. Edit it explicitly with `mask=1` or enable sticky mask editing. Erase drives mask toward black. |
| `mask invert|disable|enable|apply|del [layer=ID]` | Apply multiplies the pixels' alpha, then removes the mask. `del` only removes the mask. |

Clipped paint modifies the closest non-clipped sibling below it **without increasing its alpha**. Base opacity and blend are then applied once to the stack. Do not insert an ordinary layer between a base and its clips. `view layer=ID` shows one isolated layer with active mask and lighting, ignoring its stack opacity/visibility. `view layers=A,B` restricts the composite; include the base of any desired clip.

## Area and selection tools

- `rect x y w h r=8`, `ellipse cx cy rx [ry] rot=25`, `star cx cy radius n=6 inner=.45`, `polygon pts="x,y ..."`, `shape d="M3 4 ... Z"`. Geometry rasterizes immediately. `fill=COLOR`, `stroke=COLOR sw=2`, `feather=1.5`, `erase=1`, `opacity`, `blend`, `sym=off`, `mask`, `layer`. For holes, wind the inner path oppositely or use `rule=evenodd` with separate contours. Paths support absolute/relative M L H V Q T C S A Z. Use separate numeric arc flags `A40 40 0 0 1 100 60`.
- `gradient type=linear|radial|angle|reflected|diamond from=x,y to=x,y stops="#221e49 #f92:.4 #ffdb91" [space=oklab|linear|srgb smooth=1 repeat=0 dither=1]`. Unspecified positions use their evenly spaced index. Positions 0..1 must increase. Shape gradient: `gradient="..." gtype=... gfrom=... gto=...` instead of `fill`.
- `fill color=...` paints the selection. `fill 100,120 color=... tol=8 grow=1 gap=2 feather=0 contig=1 sample=layer` (or `colordrop`) floods connected pixels in premultiplied RGBA. Tolerance is 0–100 percent. `gap` erodes seedable space then regrows it, closing small leaks. Seed well inside. `sample=all|layer|ID`.
- `select rect x y w h`, `select ellipse cx cy rx [ry]`, `select poly pts="..."`, `select path d="..."`, `select alpha [ID]`, `select color x,y [tol= contig= sample= gap=]`, `select all`. `mode=replace|add|sub|intersect` combines soft fields. `feather=N` softens. `select grow N|shrink N|feather N|invert|none`. No selection (`none`) passes all pixels; an empty selection passes none.
- `select save NAME|load NAME|delsaved NAME|saved`. `copy [name=]` and `cut` lift selected raw pixels onto a new paint layer. Selections persist through commands and process restarts until cleared.

```apt
new 320x260 bg=none
ellipse 162 131 110 100 fill=none stroke=#2b293c sw=7
layer set name=Ink ref=1
layer new below=Ink name=Flat
fill 160,120 color=#549488 tol=4 grow=2
select alpha Flat
select shrink 5
select feather 3
layer new clip=1 name=Model
stroke brush=soft size=106 color=#b0fbac pts="80,177 110,94 209,76"
select save core
select none
layer select Ink
lineart colorize from=Flat dark=.57
```

## Retouch and transform

`filter NAME ... [opacity=1 layer=ID]` adjusts paint through selection and lock. The same kernels power the FX pen. Use `help filter_options` for accepted keys. Common patterns:

| Goal | Recipes |
| --- | --- |
| Adjust values | `brightness brightness=12 contrast=4`, `levels in-black=18 in-white=224 gamma=1.2 channels=rgb`, `curves points="0,0 96,120 255,255" channels=r`, `threshold level=.5`, `posterize levels=5`. Levels and piecewise-linear curve coordinates are bytes. |
| Grade | `hsl hue=-12 sat=8 light=4`, `colorbalance shadows=-6,0,12 highlights=5,1,-3 preserve=1`, `recolor from=#278 to=#e78 tol=20 soft=15`, `desaturate amount=.8`, `invert`, `colorize hue=20 sat=60`, `gradmap stops="#023 #ec7"`. Hue in degrees, sat/light/brightness/contrast and balance channels in percent. |
| Focus | `blur radius=5`, `sharpen radius=2 amount=.7`, `bloom radius=18 threshold=.62 transition=.15 amount=.65`, `glow`, `motion dist=18 angle=20`, `spinblur angle=12`, `zoomblur amount=.17`. Blur and sampling use premultiplied pixels. |
| Surface | `noise amount=14 mono=1 seed=3` (amount in bytes), `clouds stops="#021 #aca" scale=128 octaves=4`, `perlin amount=.25 scale=38`, `kuwahara radius=3`, `edges strength=1`, `halftone size=7 angle=26`, `pixelate size=6`. |
| Lens and distortion | `vignette radius=.6 softness=.5 color=#120929 amount=.5`, `twirl center=100,160 radius=65 angle=45`, `bulge amount=.25`, `distort scale=80 amount=10`, `chroma amount=4 angle=20`, `glitch seed=4 amount=.3 period=14`. |

- `transform move=15,0 rotate=20 scale=1.1,.9 flip=h skew=3,0 pivot=x,y` combines scale/flip → shear → rotate → translate. Pivot defaults to selection/canvas centre. Or `move dx dy`, `rotate DEGREES`, `scale S`, `flip h|v`. Selected pixels are lifted and moved; the selection moves too. Transform a mask explicitly with `mask=1`. On an alpha-locked layer unlock before changing geometry.
- `transform quad="10,12 110,0 130,150 5,135" from=0,0,120,130` maps a rectangle to convex TL TR BR BL. Pixels outside `from` are dropped. `warp pins="40,82>52,71 100,84>94,101" radius=85 falloff=2`. `kernel=nearest|linear|cubic` selects resampling.
- `crop x y w h`, `resize w h` or `resize scale=.5`, `canvassize w h anchor=center|topleft|top|...`, `canvas flip=h|v rotate=90|180|270` act on **all** planes including saved selections, reset guides and symmetry. Crop can pad outside canvas. `tile from=x,y,w,h [to=... brick=.5 mirror=1]` repeats a cell. `offset dx dy` wraps. Tile/offset affect whole targets, not just the selection.

## Illustration and layout

- `form [layer=BASE src=IDs] dir=135 elev=48 round=85 depth=1 smooth=5 shade=.95 light=.62 spec=.3 gloss=55`. Alpha → local thickness → inferred normals → clipped passes. `src` is a union; `layer` supplies colour. `steps=2 soft=.16`, `sss=.5`, `edge`, `bounce`, `bump=.25 bscale=18`, `parts=shade,light,spec`, `inset=2`. These passes are ordinary editable snapshots, not live effects. Undo before relighting a form. The separate `light` command affects impasto only.
- `outline width=2 inside=0 color=auto feather=.3` uses nearest-edge colour and silhouette distance. A normal outside keyline is placed **under** the base. `celshade dir=135 dist=18 steps=2 mode=color` and `rimlight dir=25 dist=6 color=#fa9` use shifted silhouettes. `castshadow from=Hair onto=Face,Neck dist=16 blur=8 contact=2` projects onto named receivers. Use distinct receiver and caster IDs.
- `strands layer=Hair guides="58,72 91,205 121,243|..." count=80 spread=20 wmin=.7 wmax=1.7 wave=2 converge=.6 fan=.25 taper=.5 mode=mix|light|dark var=.28 alpha=.68 sheen="90,113,44,16"`. Each guide gets `count` ribbons. Sheen is `cx,cy,rx,ry` with `|` between bands. `dof map=Depth max=11 focus=.2 range=.06 levels=6` writes a new full composite interpolated by a grayscale depth map. Hide the depth layer when finished.
- `face top=60 chin=460 cx=310 w=300 style=anime|chibi|kpop|realistic yaw=-.18 tilt=5 [guide=1]` returns landmarks, face and neck paths. `contour` uses the same dimensions to model an existing painted base. `eye x,y w=80 style=real|anime side=l|r color=#79a look=0,0 open=1 iris=1 light=135` uses canvas left/right. `brow inner=... peak=... outer=... thick=10`. Use separate marks for the two sides; adjust gaze and expression. `animesetup` creates a sketch/flats/shading stack. `lineart tint color=...|colorize from=IDs|weight amount=-2` acts on ink.
- `guide grid size=64 angle=0`, `guide iso`, `guide persp vp="200,140 700,140" rays=24`, `guide assist on|off`, `guide off`. Assisted pen paths project onto the closest axis. `quickshape pts="..." kind=auto|line|rect|ellipse|circle|triangle|polygon|arc`. `text "Label" x y size=24 align=center rot=0` uses the Pillow default font, not a full typesetting system.
- `generate flow n=50 len=48 scale=80 turns=3`, `generate hatch gap=14 dir=45 cross=1 wobble=2`, `generate stipple n=200 from=ID gamma=.8`, `generate spiral at=x,y turns=5 r=80`, `generate rings n=8 r=100`. Use any brush. `rect=` bounds seeds; trajectories can cross it. Use a selection for hard limits.

## Inspect and sample

Colours: `#rgb`, `#rrggbb`, `#rrggbbaa`, CSS names, `rgb(45,8,207)`, `hsl(220,70%,45%)`, `hsv(230,.7,.94)`, `@name`, `none`. `swatch set NAME COLOR`, `swatch list|del NAME`. `harmony base=#379 scheme=analogous|complementary|split|triadic|tetradic|square|monochrome n=5 save=pal` writes `@pal1` etc.

- `pick x,y r=2 sample=all|layer|ID save=name`, `palette rect=... n=6 save=pal`. RGB averages weight by alpha. `histogram` and `measure` report nontransparent bounds, mean value, contrast, linear-light luminance and a normalized histogram; `bins=16` default.
- `view out=proof.png max=900` fits without enlarging. `rect=x,y,w,h zoom=4` or `at=x,y zoom=4 size=640x480`. At 3× or above pixels are crisp. `rulers=1 grid=auto|N|0 guide=1 selection=1 grayscale=1 flip=1 bg=checker|COLOR` are proof-only. `mask=1 layer=ID` inspects mask coverage. Default output: `PROJECT/out/view.png`.
- `compare [to=PIN] [threshold=.004] [out=delta.png] [rect=...]` measures changes in visible premultiplied colour and alpha, relative to the start of this request or a checkpoint of the same size. A heat map shows the square root of the maximum absolute channel difference. Changed metadata or hidden paint alone yields zero visible difference.

## Exchange

| File | Reading | Writing |
| --- | --- | --- |
| PNG | Converted to 8-bit RGBA | Default RGBA8; `depth=16` writes native-scale RGBA16. |
| JPG/JPEG | EXIF-oriented, including progressive JPEG | Matte from `bg=` or project backdrop, white under residual alpha. `quality=94`. |
| WebP / TIFF | First decoded frame, 8-bit conversion | WebP only. |
| PSD | Not supported | RGB/8 with cropped layers, Unicode names, groups, enabled/disabled masks, clipping, opacity, visibility, alpha protection and blend keys. Height is rendered; the merged RGB proof is matted. PSD is not a project backup. |
| ORA | Isolated PNG stacks as a new group; imported canvas clipped at x,y. No pass-through stacks, vector/text objects or arbitrary effects. | Editable groups, offsets, visibility, opacity and supported SVG blend modes. Enabled masks, relief and visible clips are rendered into base pixels with a warning. Unsupported blend keys fail explicitly. |

`import FILE [name= x= y= fit=1 scale=1 ref=1]`; ORA uses only name/offset/opacity options. `export FILE [scale=.5 rect=x,y,w,h layers=A,B hide=Sketch bg=#fff]` (flat outputs only). Files resolve relative to the calling directory. The working space is sRGB, not a proofing or ICC-management pipeline. Convert tagged wide-gamut originals to sRGB before import. Projects preserve more information than any interchange format.
