import numpy as np
import pytest

from apainty.brushes import PRESETS, stroke
from apainty.effects import FILTERS, process
from apainty.model import Document
from apainty.render import render
from apainty.signals import evaluate
from apainty.store import Store
from apainty.syntax import parse


@pytest.mark.parametrize("name", PRESETS)
def test_preset_smoke(name):
    d = Document.create(72, 48, bg="none")
    d.planes[d.s.active].put(np.random.default_rng(13).random((48, 72, 4), dtype="f"))
    extra = " clone=1,12" if name == "clone" else ""
    call = parse(
        f'stroke pts="11,14,.42,.3,0 39,25,.9,.21,-.1 67,17,.5" color=#e32 brush={name} seed=12{extra}'
    )[0]
    result = stroke(d, call)
    pixels = render(d)
    assert result["dabs"] >= 2 and np.isfinite(pixels).all()
    assert pixels.min() >= 0 and pixels.max() <= 1


@pytest.mark.parametrize("name", FILTERS)
def test_filter_is_pure_and_stable(name):
    d = Document.create(60, 36)
    im = np.random.default_rng(49).random((36, 60, 4), dtype="f")
    im[0] = 0
    before = im.copy()
    required = {
        "curves": 'points="0,0 120,155 255,250"',
        "recolor": "from=red to=green",
        "gradmap": 'stops="#abc #124"',
    }
    call = parse("filter " + name + " " + required.get(name, ""))[0]
    result = process(d, call, im, d.box)
    np.testing.assert_array_equal(before, im)
    np.testing.assert_array_equal(result, process(d, call, im, d.box))
    assert result.shape == im.shape and 0 <= result.min() <= result.max() <= 1


def test_pressure_width_and_stroke_opacity():
    d = Document.create(160, 72, bg="none")
    stroke(
        d, parse('line pts="10,36,.1 150,36,1" brush=hard size=40 pressure=1 flow=1 opacity=.47')[0]
    )
    alpha = render(d)[..., 3]
    assert 0.469 < alpha.max() < 0.471
    assert (alpha[:, 125] > 0.12).sum() > (alpha[:, 24] > 0.12).sum() * 2
    assert (alpha[:, 24] > 0.1).sum() > 0


def test_paint_signal_and_shader_replay(project):
    project.run(
        'signal set wave "sin(t*pi)"; brush pencil; brush save sketch size=22 ctl.size="base*(.2+wave)" shade="1-r^2"'
    )
    script = 'stroke pts="14,23 57,60 101,32" color=crimson seed=812'
    project.run(script)
    project.run("checkpoint first")
    project.run("undo")
    project.run(script + "; compare to=first")
    assert project.run("compare to=first")["results"][0]["pixels"] == 0
    signal = evaluate("where(t>.5,1,noise(t))", {"t": np.array([0.1, 0.2, 0.9])}, {})
    assert signal.shape == (3,) and signal[2] == 1


def test_live_relief_relights_and_bakes_without_loss(project):
    project.run('stroke pts="12,45 57,50 101,30" brush=impasto color=#f95816; light angle=70')
    project.run("checkpoint original")
    project.run("light angle=250")
    assert project.run("compare to=original")["results"][0]["pixels"] > 50
    project.run("checkpoint lit")
    project.run("light bake")
    assert project.run("compare to=lit")["results"][0]["pixels"] == 0
    assert not project.run("layer list")["results"][0]["layers"][0]["height"]


def test_form_shade_tracks_light_and_respects_silhouette(project):
    project.run("ellipse 64 48 37 fill=#b89465; form dir=180 round=34 spec=.2")
    store = Store(project.root)
    with store.transaction(expect=None, dry=True):
        pixels = render(store.document())
    assert pixels[48, 36, :3].mean() > pixels[48, 92, :3].mean()
    assert pixels[48, 20, 3] == 0
    assert pixels[48, 44, 3] == 1
    project.run(
        'strands guides="34,44 55,33 99,70" spread=10 count=12; rimlight; celshade; outline width=2'
    )
    layers = project.run("layer list")["results"][0]["layers"]
    assert len(layers) >= 7 and layers[0]["name"] == "Outline"


def test_portrait_workflow(project):
    landmarks = project.run("face cx=64 top=5 chin=90 style=kpop")["results"][0]
    assert landmarks["l"]["eye"][0] < 64 < landmarks["r"]["eye"][0]
    project.run(
        f'shape d="{landmarks["outline"]}" fill=#f7c69a; contour cx=64 top=5 chin=90 style=kpop; layer new; eye 50,50 w=14 style=real; brow inner=57,44 peak=50,42 outer=41,45'
    )
    assert project.run("measure")["results"][0]["coverage"] > 0.15


def test_symmetry_and_clone(project):
    project.run(
        "symmetry x; dot 20,50 color=red brush=hard; symmetry off; dot 45,50 brush=clone clone=20,50 size=20 flow=1"
    )
    picked = project.run("pick 20,50; pick 108,50; pick 45,50")["results"]
    assert [r["hex"] for r in picked] == ["#ff0000"] * 3
