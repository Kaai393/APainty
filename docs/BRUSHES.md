# Pen, media and controllers

A brush maps a **trajectory** to dabs and a **material** to pigment. A stroke is composited once, so reducing `opacity` limits the complete stroke. `flow` controls buildup per dab; it is not a synonym. The colour is separate from the preset. Every command can override the sticky state for one mark.

```apt
new 760x420 bg=#efe5cf seed=23
texture canvas depth=.57 scale=2.8
brush pencil size=19 color=#67342f
stroke pts="53,110,.12,.1,0 260,48,.68,.3,.2 506,129,1,.8,.2 690,34,.1,.3,.1"
brush save redChalk grain=.94 hardness=.66
```

Use lowercase parameter keys: `brush save redChalk grain=.94 hardness=.66` stores the preset, not the current colour. `brush redChalk`, `brush list`, `brush del redChalk`. `brush size=30` changes the current overrides; `brush ink` starts from the named definition. `apainty help brushes` enumerates built-ins. The [generated tables](REFERENCE.md) give all defaults, bounds and accepted choices.

## Stylus grammar

- `stroke pts="x,y x,y,p x,y,p,tx,ty ..."`: smooth Catmull–Rom through samples, resampled by distance. Pressure p is 0..1. Missing pressure is 1. Tilt axes are normalized −1..1; `tilt=.8` makes a brush sensitive to them. Pen speed is inferred from sample spacing, not wall-clock time.
- `line "20,60 66,22 101,67"` and `poly ... close=1` use straight segments. `dot 22,57` makes one dab. `stroke d="M20 22 Q72 103 132 14"` follows SVG centre lines. Multiple subpaths are separate marks. Do not confuse `shape d=` filled areas with pen paths.
- Explicit point pressures supersede the preset pressure profile, unless `p=` is also given. `p=flat|bell|rise|fall|natural|pulse|nuki|swell` or `p=.12,1,.83,.04` distributes multipliers along the path. `pressure` is size sensitivity, `pflow` flow sensitivity. At input pressure zero, no pigment is laid down. `taper=.14,.24` shrinks entry/exit over fractions of the path.
- `spacing` is a fraction of nominal diameter. Reduce it for chisel tips, increase it for intentional gaps. `smooth` stabilizes interior samples. `angle` in degrees; `follow=1` adds local direction. `roundness=.23` makes a chisel. `hardness` controls edge falloff. `build=over|max|add` combines dabs before layer compositing.
- `symmetry x|y|xy|radial [axis=x,y n=6]` affects strokes and filled shapes (x mirrors x about a vertical line). `sym=off` overrides locally. Use manual placement for lights and facial landmarks; mirrored catchlights would contradict a single light source.

## Materials

| Goal | Starting point | What to change |
| --- | --- | --- |
| Fine line | `ink`, `gpen`, `maru`, `liner`, `lash` | Nuki has a quick entrance and slow exit. `build=max` suppresses overlapping dark patches. |
| Dry line | `pencil`, `chalk`, `charcoal`, `crayon`, `pastel` | Shared `texture paper|canvas|off` controls tooth. `grain` gates pickup against that same surface across strokes. |
| Glazes | `wash`, `watercolor`, `marker` | Wet edges redistribute coverage, `granul` weights pigment by tooth, `bloom` adds tide lines. Build successive glazes on a multiply layer. These are appearance models, not fluid simulation. |
| Paint | `gouache`, `acrylic`, `oil`, `oilflat`, `impasto`, `drybrush`, `roller` | Each bristle lane samples its part of the tip and carries pigment and load. `tone` varies streaks. `load`, `dry`, `reload`, `pickup`, `mix` and `thin` control supply and optical-density mixing. |
| Knife | `knife` or `loaded-knife` | Drag existing paint, or lay a fresh swath. `flat` levels height. Lower spacing for uninterrupted ribbons. |
| Relief | `thick=.58` and `light angle=135 elev=38 depth=1.3 gloss=.38` | `light off|on`, `light bake layers=ID`, `light clear`. Height is a separate undoable plane. PSD and ORA receive rendered colour, not native editable height. |
| Retouch | `eraser`, `soft-eraser`, `smudge`, `blender`, `blur`, `sharpen`, `burn`, `dodge`, `saturate`, `desaturate` | Sample the target by default. `sample=all` when mixing with the visible painting is intentional. `eraser` cannot remove alpha-locked paint. |
| Repair | `stroke brush=clone clone=21,60 pts="101,110 231,140"` | Set the source at the first point, or `cloneoff=-80,-50`. `sample=all` can transfer a merged source. |
| Local adjustment | `stroke brush=fxbrush fx="sharpen amount=.7 radius=2" pts="20,20 80,35"` | One [filter](REFERENCE.md) through brush coverage; supply only filter-specific options inside `fx`. |
| Warp | `liquify`, `twirl`, `pinch`, `expand`, `crystals` | Use small `distort` and short strokes. `liq=twirlccw` reverses spin. |

## Digital pen

```apt
new 540x330 bg=#151a2c seed=22
signal set wave "sin(length*.054)"
stroke pts="45,95 232,35 492,125" brush=round size=10 ctl.size="base*(.35+.65*sin(pi*t))" ctl.offset="wave*17" cgrad="#7de #fff2aa #ec527a" p=flat
stroke pts="25,185 212,146 364,189 503,169" brush=halftone color=#f2df93 pscale=7 size=85
stroke pts="44,275 488,254" brush=confetti size=15 shade="1-r^3" seed=22
```

`ctl.PARAM=EXPR` replaces size, flow, angle, roundness, hardness, scatter, offset, hue, sat or light; it does not add to it. `base` is the nominal setting. Outputs clamp to the parameter range. `offset` is perpendicular distance in pixels. `cgrad` maps a colour ramp by `cmap` (defaults to `t`). `cpick=start|dab csrc=layer|all|ID` samples colours from paint instead, useful with `mosaic`. `shade` multiplies coverage per pixel **inside** each tip; it cannot draw outside the envelope.

Signals: `pressure tilt tiltx tilty speed length total t index time x y dir curv rand seed size base`. Direction `dir` is clockwise degrees, `curv` signed normalized bend, `time` nominal seconds at 160 px/s, `length` travelled pixels, `t` normalized arc distance, `rand` seeded per dab. `shade` also sees `u v` normalized local position, `r` tip distance and `th` polar radians. Define named signals with `signal set wobble "sin(t*tau*4)"`, inspect with `signal list`, remove with `signal del wobble`.

Operators: `+ - * / % ^`, single comparisons, `A if test else B`. Functions: `sin cos tan abs sqrt exp log floor round sign min max mod pow mix step clamp smoothstep ease fract sine tri noise noise2 where`. Use `pi tau e`. Trig uses radians; `sine`/`tri` use cycles. Use `max(divisor,.001)` where needed: array branches evaluate eagerly. Formulas are limited to 512 characters, 128 AST nodes and a bounded evaluation budget; calls, names and numbers are checked. No attribute access, indexing, imports or host-language execution.

Patterns use canvas space so separate marks align. `pattern=hatch|crosshatch|dots|checker|grid|stripes|waves|rings|noise|bayer|cells` with `pscale`, `pangle`, `pduty`, `pamount`. `pmode=threshold` uses coverage to choose the threshold. `aa=0 snap=8 levels=3 dither=.4` for graphic effects. `tip=round|square|ring|diamond|star|poly|triangle|cross|spark|blob|droplet`, `sides`, `inner`, `count`, `jitter`, `jitterangle`, `jitterflow`, `scatter` control the footprint. For repeatable variation, choose a different explicit `seed` per repeated gesture.
