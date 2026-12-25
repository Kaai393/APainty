import pytest

from apainty import PaintError


@pytest.mark.parametrize(
    "item",
    [
        {"op": "stroke", "opts": {"p": ""}},
        {"op": "dot", "args": ["3,4"], "opts": {"size": float("inf")}},
        {"op": "dot", "args": ["3,4"], "opts": {"size": None}},
        {"op": "dot", "args": "3,4"},
        {"args": ["3,4"]},
    ],
)
def test_bad_objects_never_change_revision(project, item):
    with pytest.raises(PaintError):
        project.run([item])
    assert project.run("info brief=1")["revision"] == 1


def test_precise_line_and_hint_for_invalid_tree(project):
    with pytest.raises(PaintError) as bad:
        project.run("color red\n// cannot clip without a base\nlayer set clip=1")
    assert bad.value.details["line"] == 3 and bad.value.details["op"] == "layer"
    assert "usage" in bad.value.details


def test_dry_run_rejects_duplicate_destinations(project, tmp_path):
    target = tmp_path / "canvas.png"
    with pytest.raises(PaintError, match="Duplicate output"):
        project.run(f'view out="{target}"; export "{target}"', dry_run=True)
    assert not target.exists()
