'use strict';
// 0.9: weighted silhouette outline; input-validation regressions; sweep commands (tube/coil/braid) stay gone
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');
const { decodePNG } = require('../src/png');
const { propagateColour } = require('../src/outline');

const BIN = path.join(__dirname, '..', 'bin', 'apainty.js');
function session(size = '240x200', bg = '#ffffff') {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'apt-o-'));
  const ap = (...args) => { const r = spawnSync(process.execPath, [BIN, '-p', path.join(dir, 'p'), ...args], { encoding: 'utf8', cwd: dir }); return { code: r.status, out: r.stdout, err: r.stderr }; };
  assert.strictEqual(ap('new', size, 'bg=' + bg).code, 0);
  const img = () => { const f = path.join(dir, 'o.png'); const r = ap('export', f, 'bg=#ffffff'); assert.strictEqual(r.code, 0, r.err); return decodePNG(fs.readFileSync(f)); };
  const px = (im, x, y) => { const o = (y * im.width + x) * 4; return [im.data[o], im.data[o + 1], im.data[o + 2], im.data[o + 3]]; };
  const script = (text) => { const f = path.join(dir, 's.apt'); fs.writeFileSync(f, text); const r = ap('run', f); assert.strictEqual(r.code, 0, r.out + r.err); return r; };
  return { dir, ap, img, px, script };
}
const BALL = 'layer new name=Ball\nellipse 120,100 70 50 fill=#c89a3c\n';

test('propagateColour: the NEAREST body colour travels 1px per pass, unattenuated', () => {
  const w = 11, h = 11, N = w * h;
  const prem = new Float32Array(N * 4), solid = new Uint8Array(N);
  for (let y = 3; y <= 7; y++) for (let x = 3; x <= 7; x++) { const o = (y * w + x) * 4; prem[o] = 200; prem[o + 1] = 40; prem[o + 2] = 30; prem[o + 3] = 0.9; solid[y * w + x] = 1; }
  const c = propagateColour(prem, solid, w, h, 2);
  assert.ok(Math.abs(c[(5 * w + 1) * 4 + 3] - 0.9) < 1e-6, '2px away (2 passes): full body alpha, not a faded blur');
  assert.deepStrictEqual([c[(5 * w + 1) * 4], c[(5 * w + 1) * 4 + 1], c[(5 * w + 1) * 4 + 2]], [200, 40, 30], 'and the exact body colour');
  assert.strictEqual(c[(5 * w + 0) * 4 + 3], 0, '3px away (beyond the passes): nothing');
  assert.ok(Math.abs(c[(5 * w + 5) * 4 + 3] - 0.9) < 1e-6, 'body pixels keep their own colour');
});

test('outline: dark band around the silhouette, tapered at its outer edge, nothing far away', () => {
  const s = session(); s.script(BALL + 'outline layer=Ball width=4');
  const im = s.img();
  const edge = s.px(im, 120, 49), body = s.px(im, 120, 100);
  const last = s.px(im, 120, 46), beyond = s.px(im, 120, 44);
  assert.ok(edge[0] < 160 && edge[3] > 200, `1px outside the edge is a dark line (${edge})`);
  assert.ok(last[0] > edge[0] + 30, `the outermost band pixel tapers over the background (${last})`);
  assert.deepStrictEqual(beyond.slice(0, 3), [255, 255, 255], 'beyond width=4 the canvas is untouched');
  assert.ok(edge[0] < body[0] - 30 && edge[1] < body[1] - 30, 'darker than the body');
});

test('outline: auto colour is a darker version of the body; color= gives a fixed keyline; inside=1 stays inside', () => {
  const auto = session(); auto.script(BALL + 'outline layer=Ball width=3');
  const im = auto.img();
  const edge = auto.px(im, 120, 48);
  assert.ok(edge[0] < 150 && edge[1] < 115 && edge[0] > 20, `auto colour = darkened body colour, not black (${edge})`);
  assert.ok(edge[0] > edge[2], 'and keeps the body hue family (r > b)');
  const fix = session(); fix.script(BALL + 'outline layer=Ball width=3 color=#00ff00');
  const imf = fix.img();
  const p = fix.px(imf, 120, 48);
  assert.ok(p[1] > 180 && p[0] < 60, `fixed keyline colour is used (${p})`);
  const ins = session(); ins.script(BALL + 'outline layer=Ball width=5 inside=1');
  const imi = ins.img();
  assert.ok(ins.px(imi, 120, 52)[0] < 160, 'inside band darkens the inner rim');
  assert.deepStrictEqual(ins.px(imi, 120, 42).slice(0, 3), [255, 255, 255], 'inside band never leaves the silhouette');
});

test('outline: src= outlines the union of layers, feather softens, empty layers fail cleanly, one undo step', () => {
  const s = session();
  s.script(BALL + 'layer new name=Cap\nellipse 120,60 20 12 fill=#3c6ac8\noutline src=Ball,Cap width=3');
  const im = s.img();
  assert.ok(s.px(im, 120, 46)[2] > 0 && s.px(im, 120, 46)[0] < 200, 'the cap gets an outline too (union silhouette)');
  assert.deepStrictEqual(s.px(im, 120, 40).slice(0, 3), [255, 255, 255], 'still only width=3');
  const soft = session(); soft.script(BALL + 'outline layer=Ball width=6 feather=3');
  const ims = soft.img();
  assert.ok(soft.px(ims, 120, 43)[3] > 0 || soft.px(ims, 120, 44)[3] < 250, 'feather spreads / softens the band edge');
  const bad = session(); bad.script('layer new name=Empty');
  assert.notStrictEqual(bad.ap('outline', 'layer=Empty').code, 0, 'empty layer is rejected');
  assert.match(bad.ap('outline', 'layer=Empty').err + bad.ap('outline', 'layer=Empty').out, /empty - paint the shape first/);
  const u = session(); u.script(BALL + 'outline layer=Ball width=3');
  const before = u.img();
  assert.strictEqual(u.ap('undo').code, 0);
  const after = u.img();
  assert.ok(!Buffer.from(before.data).equals(Buffer.from(after.data)), 'undo removes the outline');
  assert.deepStrictEqual(u.px(after, 120, 48).slice(0, 3), [255, 255, 255], 'and restores the plain ball');
});

test('regressions (0.9): garbage numeric input fails with a clean error instead of painting NaN', () => {
  const s = session();
  s.script(BALL);
  for (const [cmd, re] of [
    ['scale abc', /expected a number or sx,sy/],
    ['scale 2,abc', /expected a number or sx,sy/],
    ['stroke pts=abc', /bad point/],
    ['polygon pts=abc', /bad point/],
    ['view at=5,5 size=abc zoom=2', /expects WxH/],
  ]) {
    const r = s.ap('-c', cmd);
    assert.notStrictEqual(r.code, 0, cmd);
    assert.match(r.err + r.out, re, cmd);
  }
  // `scale abc` used to "succeed" and wipe the layer - the ball must survive it
  const after = s.img();
  assert.ok(s.px(after, 120, 100)[3] > 200, 'layer content intact after the failed transforms');
  const h = session();
  h.script(BALL);
  assert.match(h.ap('-c', 'layer set Ball hidden=1').out, /visible=false/);
  assert.match(h.ap('-c', 'layer set Ball hidden=0').out, /visible=true/);
});

test('the pre-drawn object commands (tube / coil / braid) are gone for good', () => {
  const s = session();
  for (const gone of ['tube', 'coil', 'braid']) {
    const r = s.ap(gone, 'pts=10,10 50,50', 'r=10', 'color=#f00');
    assert.notStrictEqual(r.code, 0, `${gone} must not exist`);
    assert.match(r.err + r.out, /unknown command/, gone);
  }
  const help = spawnSync(process.execPath, [BIN, 'help'], { encoding: 'utf8' });
  for (const word of ['braid', 'coil ', 'tube ']) assert.ok(!help.stdout.toLowerCase().includes(word), `the manual must not advertise '${word.trim()}'`);
});
