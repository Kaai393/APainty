import numpy as np
import pytest

from apainty import PaintError
from apainty.color import BLENDS, over, premul, ramp, rgba, straight
from apainty.geometry import arclength, catmull, points, svg
from apainty.render import render
from apainty.store import Store
from apainty.tiles import Box, Plane


def image(p):
    store = Store(p.root)
    with store.transaction(expect=None, dry=True):
        return render(store.document())


def test_tiles_are_sparse_cow_and_roundtrip_across_boundaries():
    region = Box(0, 0, 281, 258)
    p = Plane(region, 4)
    box = Box(124, 123, 262, 254)
    a = np.random.default_rng(71).random((*box.shape, 4), dtype="f")
    p.put(a, box)
    clone = p.clone()
    original = p.read()
    np.testing.assert_allclose(p.read(box), a, atol=1 / 65535)
    assert not p.read(Box(-8, -12, 60, 60)).any()
    p.put(np.zeros(4), box)
    assert not p.extent and not p.read().any()
    np.testing.assert_array_equal(clone.read(), original)
    assert not original[:123].any() and not original[:, 262:].any()


@pytest.mark.parametrize("mode", BLENDS)
def test_blends_obey_transparency_and_alpha_lock(mode):
    rng = np.random.default_rng(7)
    a, b = [rng.random((18, 24, 4), dtype="f") for _ in range(2)]
    out = over(a, b, 1, mode)
    assert np.isfinite(out).all() and out.min() >= 0 and out.max() <= 1
    np.testing.assert_allclose(out[..., 3], 1 - (1 - a[..., 3]) * (1 - b[..., 3]), atol=2e-7)
    np.testing.assert_allclose(over(a, b, 0, mode), a, atol=2e-7)
    np.testing.assert_allclose(over(np.zeros_like(a), b, 1, mode), b, atol=2e-6)
    np.testing.assert_array_equal(over(a, b, 1, mode, True)[..., 3], a[..., 3])


def test_color_mixing_and_transparent_stops():
    dst = rgba("#ff000080")[None, None]
    src = rgba("#0000ff80")
    result = over(dst, src)
    assert result[0, 0, 2] > result[0, 0, 0] and abs(result[0, 0, 3] - 0.752) < 0.002
    np.testing.assert_allclose(straight(premul(result)), result)
    for space in ("linear", "oklab", "srgb"):
        table = ramp("#ff0000 #0000ff00", {}, space)
        np.testing.assert_allclose(table[2048], [1, 0, 0, 0.5], atol=0.0001)
    assert ramp("#000 #fff", {}, "linear")[2048, 0] > 0.73
    assert ramp("#000 #fff", {}, "srgb")[2048, 0] == 0.5


def test_paths_and_arc_locus():
    a, b = svg("M2,3 L6,7 h3 v9 l-7,-13 z M0 10 A10 10 0 0 1 20 10")
    assert np.array_equal(a[0], a[-1])
    np.testing.assert_allclose(np.linalg.norm(b - [10, 10], axis=-1), 10, atol=0.00001)
    assert abs(arclength(b)[-1] - 10 * np.pi) < 0.07
    paths = svg("M1 2 C2,3 3,2 5,6 s4,-2 6,0 Q12,6 12,0 t0,-4")
    np.testing.assert_allclose(paths[0][-1], [12, -4])
    p = points("0,0,.1 10,20,.7 99,40,1", pen=True)
    spline = catmull(p)
    for knot in p:
        assert (spline == knot).all(axis=1).any()


def test_masked_base_clip_does_not_inflate_alpha(project):
    project.run(
        "rect 8 12 75 60 fill=#a03214 opacity=.5; mask add white; rect 50 0 78 96 mask=1 color=#000; layer new name=Blue clip=1; fill color=blue; layer new name=Red clip=1; fill color=#f00 opacity=.5"
    )
    rendered = image(project)
    np.testing.assert_allclose(rendered[28, 27], [0.5, 0, 0.5, 0.5], atol=3e-5)
    assert not rendered[28, 67, 3] and not rendered[0, 0, 3]
    project.run("layer set 1 hidden=1")
    assert not image(project).any()
    project.run("layer show 1; mask apply layer=1")
    np.testing.assert_allclose(image(project), rendered, atol=3e-5)


def test_selection_writes_through_single_gate(project):
    project.run(
        "select rect 10 10 40 40; select save A; fill color=red; select none; layer set lock=alpha; fill color=blue"
    )
    a = image(project)
    assert np.all(a[25, 25] == [0, 0, 1, 1]) and not a[60, 60].any()
    with pytest.raises(PaintError):
        project.run("clear")
    project.run(
        "layer set lock=none; select load A; select shrink 3; select feather 2; clear; select none"
    )
    b = image(project)
    assert b[25, 25, 3] < 0.01 and 0 < b[13, 13, 3] < 1
    project.run("undo")
    np.testing.assert_array_equal(image(project), a)


def test_transforms_move_colour_mask_and_saved_coordinates(project):
    project.run(
        "rect 16 16 20 15 color=red; select alpha; select save A; mask add sel; select none; canvas rotate=90; select load A"
    )
    assert image(project).shape == (128, 96, 4)
    assert image(project)[20, 72, 0] == 1
    project.run("select none; mask apply; move 4 6; crop 50 0 45 64; resize scale=2 kernel=nearest")
    assert image(project)[52, 52, 0] == 1
    project.run("undo 2")
    assert not image(project).any()


def test_copy_cut_flood_and_reference(project):
    project.run(
        "rect 18 16 60 48 fill=none stroke=black sw=4; layer set ref=1; layer new name=Paint below=1; colordrop 30,20 color=#f49; select color 30,20; cut name=Lift"
    )
    assert image(project)[30, 35, 3] == 1 and not image(project)[3, 3, 3]
    project.run("layer hide Lift")
    assert not image(project)[30, 35, 3]


def test_nested_group_duplication_is_independent(project):
    project.run(
        'layer set name=Original; fill color=#f00; layer group Original name=Group; layer dup Group; layer select "Original copy"; fill color=#00f'
    )
    assert image(project)[22, 22, 2] == 1
    project.run('layer hide "Group copy"')
    assert image(project)[22, 22, 0] == 1
    with pytest.raises(PaintError):
        project.run("layer move Group into=Original")


def test_outside_outline_cannot_overprint_later_paint(project):
    project.run("ellipse 61 45 26 color=red; outline width=5; layer new name=Over fill=lime")
    np.testing.assert_allclose(image(project)[..., 1], 1)
