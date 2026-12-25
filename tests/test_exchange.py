import zipfile
from io import BytesIO
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from apainty import PaintError, Project
from apainty.tiles import Box, Plane


def test_openraster_round_trip(project, tmp_path):
    target = tmp_path / "painting.ora"
    project.run(
        "layer set name=Base; ellipse 50 49 30 color=green; layer new name=Wash blend=screen opacity=.3; fill color=red; layer group Base,Wash name=Tint; layer new name=Notes hidden=1"
    )
    project.run(f'export "{target}"')
    with zipfile.ZipFile(target) as z:
        assert (
            z.namelist()[0] == "mimetype"
            and z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        )
        assert z.read("mimetype") == b"image/openraster"
        tree = ET.fromstring(z.read("stack.xml"))
        assert tree[0][0].attrib["name"] == "Notes" and tree[0][1].attrib["isolation"] == "isolate"
        assert tree[0][1][0].attrib["composite-op"] == "svg:screen"
        with Image.open(BytesIO(z.read("mergedimage.png"))) as merged:
            reference = np.array(merged)
    proof = tmp_path / "out.png"
    other = Project(tmp_path / "second")
    rows = other.run(f'new 128x96 bg=none; import "{target}"; export "{proof}"; layer list')[
        "results"
    ]
    assert rows[1]["count"] == 4 and not rows[-1]["layers"][-1]["visible"]
    with Image.open(proof) as result:
        np.testing.assert_allclose(np.array(result, dtype="f"), reference, atol=1)


def test_exchange_reports_baked_clips(project, tmp_path):
    target = tmp_path / "stack.ora"
    rows = project.run(
        f'ellipse 38 40 16 color=red; mask add white; layer new clip=1 fill=blue; export "{target}"'
    )["results"]
    assert rows[-1]["warnings"]
    with zipfile.ZipFile(target) as z:
        with Image.open(BytesIO(z.read("data/L1.png"))) as image:
            assert image.getpixel((16, 16)) == (0, 0, 255, 255)
    assert len(project.run("layer list")["results"][0]["layers"]) == 2


def test_invalid_archive_does_not_publish(project, tmp_path):
    path = tmp_path / "broken.ora"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "image/openraster")
        z.writestr(
            "stack.xml", '<image w="40" h="40"><stack><layer src="missing.png"/></stack></image>'
        )
    with pytest.raises(PaintError):
        project.run(f'import "{path}"')
    assert project.run("info")["revision"] == 1


def test_out_of_bounds_patch_in_last_tile():
    plane = Plane(Box(0, 0, 141, 141))
    plane.put(np.asarray(1.0))
    assert not plane.read(Box(150, 13, 183, 55)).any()
    plane.put(np.asarray(0.0), Box(30, 150, 67, 174))
    assert plane.read().all()
