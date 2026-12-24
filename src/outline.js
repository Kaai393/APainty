'use strict';
// Weighted silhouette outline (0.9) - the border / keyline that hand-inked art has around every shape:
//
//   outline [layer=ID] [src=IDs] [width=2.5] [color=#hex|auto] [inside=0] ...   -> ONE new layer above the shape
//
// The band is grown from the silhouette's exact Euclidean distance transform (the same maths `form` uses), so it follows
// every nook of the shape, tapers linearly to nothing at its outer edge (a weighted line, not a hard stamp), and can also
// run INSIDE the silhouette (`inside=1` = a liner brush shrunk to the border, `inset=` of `form` kept its area untouched).
// `auto` colour takes the colour of the neighbouring body pixels (propagated outward) and darkens + hue-shifts it, the
// way an inked border is a darker version of what it surrounds - or give a fixed color= for comic-style keylines.
// A glow = `outline color=#ffcc66 width=8 blend=screen opacity=.7` on a light colour.
const { clamp, fail } = require('./util');
const { rgb2hsl, hsl2rgb } = require('./color');
const { flatten } = require('./render');
const { insideDistance } = require('./form');
const { stackTop } = require('./strands');
const E = () => require('./engine');

const pullHue = (h, target, f) => { const d = ((target - h + 540) % 360) - 180; return h + d * f; };

/** Nearest-body colour for the outside band: each pass dilates the 3x3 neighbour with the HIGHEST alpha into the pixel,
 *  so the exact colour of the nearest body pixel travels 1px per pass without fading (a blur would attenuate to nothing). */
function propagateColour(prem, solid, w, h, passes) {
  let cur = Float32Array.from(prem);
  for (let p = 0; p < passes; p++) {
    const nxt = new Float32Array(cur.length);
    for (let y = 0; y < h; y++) {
      const y0 = Math.max(0, y - 1), y1 = Math.min(h - 1, y + 1);
      for (let x = 0; x < w; x++) {
        const x0 = Math.max(0, x - 1), x1 = Math.min(w - 1, x + 1);
        let best = -1, bi = (y * w + x) * 4;
        for (let yy = y0; yy <= y1; yy++) for (let xx = x0; xx <= x1; xx++) {
          const q = (yy * w + xx) * 4;
          if (cur[q + 3] > best) { best = cur[q + 3]; bi = q; }
        }
        const o = (y * w + x) * 4;
        nxt[o] = cur[bi]; nxt[o + 1] = cur[bi + 1]; nxt[o + 2] = cur[bi + 2]; nxt[o + 3] = cur[bi + 3];
      }
    }
    cur = nxt;
  }
  return cur;
}

function build(hp) {
  const { parseLayerList } = hp;
  const outlineCmd = (S) => {
    const { doc, a } = S, W = doc.width, H = doc.height;
    const base = doc.layer(a.str('layer'));
    if (base.type !== 'pixel') fail(`outline: layer L${base.id} is a group; pick the pixel layer that holds the shape`);
    const width = a.num('width', 2.5, 0.5, 64), inside = a.bool('inside', false);
    const feather = a.num('feather', 0, 0, 20), opacity = a.num('opacity', 1, 0, 1), blend = a.str('blend', 'normal');
    const toward = a.num('toward', 255, 0, 360), shift = a.num('shift', 0.12, 0, 1), dark = a.num('dark', 0.42, 0, 0.9), satB = a.num('sat', 0.1, -1, 1);
    const name = a.str('name', 'Outline'), srcS = a.str('src');
    const clip = a.bool('clip', inside); // an inside band lies within the silhouette (clip keeps it crisp); an outside band MUST NOT be clipped
    const tint = a.has('color') && a.str('color') !== 'auto' ? a.color('color') : null;
    a.finish();

    const ids = srcS ? parseLayerList(doc, srcS).map((l) => l.id) : [base.id];
    const full = flatten(doc, [0, 0, W, H], { only: new Set(ids) }).data;
    let x0 = W, y0 = H, x1 = -1, y1 = -1;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (full[(y * W + x) * 4 + 3] > 2) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    if (x1 < 0) fail(`outline: ${srcS ? 'src layers are' : `layer L${base.id} is`} empty - paint the shape first`);
    const mg = Math.ceil(width) + Math.ceil(feather) + 3;
    const bx = Math.max(0, x0 - mg), by = Math.max(0, y0 - mg), bw = Math.min(W, x1 + 1 + mg) - bx, bh = Math.min(H, y1 + 1 + mg) - by, NB = bw * bh;
    const fidx = (i) => (by + ((i / bw) | 0)) * W + bx + (i % bw); // sub index -> canvas index

    const A = new Float32Array(NB), solid = new Uint8Array(NB);
    for (let i = 0; i < NB; i++) { const al = full[fidx(i) * 4 + 3] / 255; A[i] = al; if (al >= 0.5) solid[i] = 1; }
    const band = new Float32Array(NB);
    if (inside) {
      const dIn = insideDistance(solid, bw, bh); // inside px -> distance to the nearest outside px
      for (let i = 0; i < NB; i++) band[i] = solid[i] ? clamp(width + 0.5 - dIn[i], 0, 1) * A[i] : 0;
    } else {
      const outside = new Uint8Array(NB);
      for (let i = 0; i < NB; i++) if (!solid[i]) outside[i] = 1;
      const dOut = insideDistance(outside, bw, bh); // outside px -> distance to the nearest body px
      for (let i = 0; i < NB; i++) band[i] = clamp(width + 0.5 - dOut[i], 0, 1) * (1 - A[i]);
    }
    if (feather > 0) { const f = E().boxBlur(band, bw, bh, Math.max(1, Math.round(feather)), 2); for (let i = 0; i < NB; i++) band[i] = clamp(f[i], 0, 1); }

    // colour: fixed, or propagated from the body and darkened / hue-shifted like an inked border
    let col = null;
    if (!tint) {
      const prem = new Float32Array(NB * 4);
      for (let i = 0; i < NB; i++) { const o = fidx(i) * 4, al = A[i]; prem[i * 4] = full[o] * al; prem[i * 4 + 1] = full[o + 1] * al; prem[i * 4 + 2] = full[o + 2] * al; prem[i * 4 + 3] = al; }
      col = inside ? prem : propagateColour(prem, solid, bw, bh, Math.ceil(width) + 1);
    }

    const out = doc.addLayer({ name, blend, opacity, clip, above: stackTop(doc, base).id }), buf = doc.pixels(out.id), sel = doc.selection();
    let n = 0;
    for (let i = 0; i < NB; i++) {
      let al = band[i]; if (al <= 0.004) continue;
      const fi = fidx(i); if (sel) al *= sel[fi] / 255;
      if (al <= 0.004) continue;
      const o = fi * 4;
      let r, g, b;
      if (tint) { r = tint.r; g = tint.g; b = tint.b; }
      else {
        const q = col[i * 4 + 3] > 0.01 ? [col[i * 4] / col[i * 4 + 3], col[i * 4 + 1] / col[i * 4 + 3], col[i * 4 + 2] / col[i * 4 + 3]] : [full[o], full[o + 1], full[o + 2]];
        const hsl = rgb2hsl(q[0], q[1], q[2]);
        const c = hsl2rgb(pullHue(hsl[0], toward, shift), clamp(hsl[1] * (1 + satB) + 0.03, 0, 1), clamp(hsl[2] * (1 - dark), 0.02, 1));
        r = c[0]; g = c[1]; b = c[2];
      }
      buf[o] = Math.round(r); buf[o + 1] = Math.round(g); buf[o + 2] = Math.round(b); buf[o + 3] = Math.round(clamp(al, 0, 1) * 255); n++;
    }
    if (!n) fail('outline: the shape fills the canvas - no room outside it (use inside=1)');
    return `outline of L${base.id}${srcS ? ` (src=${srcS})` : ''}: ${width.toFixed(1)}px ${inside ? 'inside' : 'outside'} band -> L${out.id} "${name}"${feather ? `, feather ${feather}px` : ''}${tint ? '' : ', auto colour'} (${n} px)`;
  };
  return { outline: { fn: outlineCmd } };
}
module.exports = { build, propagateColour };
