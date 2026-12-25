import struct

import numpy as np
import pytest
from PIL import Image
from psd_tools import PSDImage
from psd_tools.constants import BlendMode

from apainty import PaintError


def test_psd_parsed_by_independent_reader(tmp_path, project):
    psd = tmp_path / "layers.psd"
    png = tmp_path / "proof.png"
    project.run(
        "fill color=#19194a; layer new name=Peach; ellipse 54 55 34 color=#e7b76a; mask add white; rect 10 10 20 15 mask=1 fill=black; layer new name=Glow clip=1 opacity=.4 blend=screen; fill color=orange; layer group Peach,Glow name=彩; layer new name=Draft hidden=1; "
        + f'export "{psd}"; export "{png}"'
    )
    file = PSDImage.open(psd)
    assert file.size == (128, 96)
    assert [layer.name for layer in file] == ["Layer 1", "彩", "Draft"]
    assert file[1].is_group() and not file[2].visible
    paint, glow = file[1]
    assert paint.mask.topil().getpixel((15, 15)) == 0
    assert paint.mask.topil().getpixel((60, 35)) == 255
    assert glow.clipping and glow.blend_mode == BlendMode.SCREEN and glow.opacity == 102
    with Image.open(png) as im:
        np.testing.assert_array_equal(np.asarray(file.topil()), np.asarray(im)[..., :3])


def test_view_isolated_overlays_and_mapping(tmp_path, project):
    output = tmp_path / "detail.png"
    row = project.run(
        f'guide iso; select ellipse 40 40 18; view rect=30,25,20,10 zoom=4 rulers=1 selection=1 guide=1 out="{output}"'
    )["results"][-1]
    assert row["mapping"]["scale"] == [4, 4]
    assert row["mapping"]["offset"] == [-88, -68]
    with Image.open(output) as proof:
        assert proof.size == (112, 72)
    assert project.run("pick 38,36")["results"][0]["rgba"] == [0, 0, 0, 0]
    with pytest.raises(PaintError):
        project.run("view rect=200,200,12,12")


def test_16bit_png_and_import_roundtrip(project, tmp_path):
    target = tmp_path / "proof.png"
    project.run(f'fill color=#2384b9; export "{target}" depth=16')
    data = target.read_bytes()
    assert struct.unpack(">IIBB", data[16:26]) == (128, 96, 16, 6)
    project.run(f'clear; import "{target}" fit=1')
    assert project.run("pick 15,13")["results"][0]["hex"] == "#2384b9"


@pytest.mark.parametrize("extension", ["jpg", "webp", "png"])
def test_flat_formats(project, tmp_path, extension):
    target = tmp_path / f"export.{extension}"
    project.run(f'gradient stops="#343 #cab"; export "{target}" rect=9,8,80,60 scale=.5')
    with Image.open(target) as im:
        assert im.size == (40, 30)
        im.verify()
