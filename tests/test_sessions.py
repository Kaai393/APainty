import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

from apainty import PaintError, Project
from apainty.syntax import parse


def row(p: Project, script: str) -> dict:
    return p.run(script)["results"][-1]


def test_discovery_and_read_only_help(tmp_path):
    path = tmp_path / "unused"
    p = Project(path)
    schema = row(p, "schema")
    assert {
        "view",
        "layer",
        "info",
        "dot",
        "form",
        "strands",
        "guide",
        "eye",
        "compare",
        "export",
        "warp",
        "select",
    } <= schema["commands"].keys()
    assert "ctl.size" in row(p, "help stroke")["stroke"]["options"]
    assert "oil" in schema["brushes"] and "invert" in schema["filters"]
    assert not path.exists()


def test_tokenizer_respects_quotes_hex_and_line_numbers():
    calls = parse(
        '  // note\ncolor #abc; text "two // parts; and \\"one\\"" 1 2 // end\n# another\nlayer new name="A B"'
    )
    assert [c.line for c in calls] == [2, 2, 4]
    assert calls[1].args == ('two // parts; and "one"', "1", "2")
    assert calls[2].opts["name"] == "A B"
    with pytest.raises(PaintError, match="Unclosed"):
        parse('new 1x1\nshape d="M3 4')
    with pytest.raises(PaintError, match="Duplicate"):
        parse("dot 5,5 size=1 size=2")


def test_bad_command_rolls_back_entire_pass_and_pending_files(project, tmp_path):
    output = tmp_path / "earlier.png"
    output.write_bytes(b"unchanged")
    head = project.root / "HEAD.json"
    original = head.read_bytes()
    with pytest.raises(PaintError, match="Did you mean") as err:
        project.run(f'fill color=red\nview out="{output}"\nlayer new\ndot 1,3 opactiy=.5')
    assert err.value.details["line"] == 4 and err.value.details["index"] == 3
    assert original == head.read_bytes()
    assert output.read_bytes() == b"unchanged"
    assert row(project, "pick 8,8")["rgba"] == [0, 0, 0, 0]
    assert not list(tmp_path.glob(".pending-*"))


def test_trial_proof_dry_run_compare_and_cas(project, tmp_path):
    proof = tmp_path / "trial.png"
    delta = tmp_path / "delta.png"
    script = f'color red; rect 7 5 11 8; compare out="{delta}"; view out="{proof}"'
    dry = project.run(script, dry_run=True)
    assert dry["changed"] and dry["revision"] == 1 and not proof.exists() and not delta.exists()
    trial = project.run(script, trial=True, expect=1, brief=True)
    assert trial["count"] == 4 and len(trial["results"]) == 2
    assert proof.exists() and delta.exists() and trial["revision"] == 1
    with Image.open(proof) as img:
        assert img.getpixel((9, 8)) == (255, 0, 0, 255)
    assert row(project, "compare")["pixels"] == 0
    reply = project.run(script, expect=1, label="block-in")
    assert reply["revision"] == 2 and reply["results"][-2]["pixels"] > 60
    with pytest.raises(PaintError) as conflict:
        project.run("clear", expect=1)
    assert conflict.value.code == "conflict"
    assert row(project, "pick 9,8")["hex"] == "#ff0000"
    assert row(project, "history")["log"][-1]["label"] == "block-in"


def test_history_is_batch_based_and_pins_survive_branch_and_prune(project):
    project.run("fill color=#02f; layer new name=Mist opacity=.3; fill color=white")
    original = row(project, "pick 5,5")
    project.run("checkpoint sky")
    project.run("undo")
    assert len(row(project, "layer list")["layers"]) == 1
    project.run("redo")
    assert row(project, "pick 5,5") == original
    project.run("undo;".rstrip(";"))
    project.run("fill color=red")
    with pytest.raises(PaintError):
        project.run("redo")
    assert row(project, "compare to=sky")["pixels"] == 128 * 96
    project.run("prune keep=1")
    assert row(project, "history")["total"] == 1
    assert row(project, "verify")["snapshots"] == 2
    project.run("restore sky")
    assert row(project, "pick 5,5") == original
    assert row(project, "compare to=sky")["pixels"] == 0
    project.run("checkpoint sky delete=1")
    with pytest.raises(PaintError):
        project.run("restore sky")


def test_parallel_writers_are_serialized(project):
    def job(color):
        try:
            return project.run("fill color=" + color, expect=1)["revision"]
        except PaintError as e:
            return e.code

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(job, ["red", "green", "blue"]))
    assert results.count(2) == 1 and results.count("conflict") == 2


def test_corruption_detected_without_overwriting_head(project):
    project.run("fill color=orange")
    head = (project.root / "HEAD.json").read_bytes()
    hashes = {row["id"] for row in json.loads(head)["log"]}
    for path in (project.root / "objects").glob("??/*"):
        if path.parent.name + path.name not in hashes:
            path.write_bytes(b"not a tile")
            break
    for op in ("verify", "pick 3,4"):
        with pytest.raises(PaintError) as error:
            project.run(op)
        assert error.value.code == "corrupt"
    assert (project.root / "HEAD.json").read_bytes() == head


def test_ndjson_continues_after_errors(tmp_path: Path):
    requests = [
        "garbage",
        json.dumps({"id": 5, "script": "new 72x54 bg=none"}),
        json.dumps(
            {
                "id": 6,
                "commands": [{"op": "dot", "args": ["3,4"], "opts": {"color": "red", "size": 10}}],
            }
        ),
        json.dumps({"id": 7, "script": "scale abc"}),
        json.dumps({"id": 8, "script": "pick 3,4"}),
    ]
    result = subprocess.run(
        [sys.executable, "-m", "apainty", "-p", str(tmp_path / "bundle"), "serve"],
        input="\n".join(requests) + "\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=25,
    )
    assert result.stderr == ""
    rows = [json.loads(s) for s in result.stdout.splitlines()]
    assert [r["ok"] for r in rows] == [False, True, True, False, True]
    assert rows[4]["id"] == 8 and rows[4]["results"][0]["rgba"] == [255, 0, 0, 217]  # 85% flow
    assert rows[4]["revision"] == 2


@pytest.mark.parametrize(
    "script",
    [
        "new 10000x10000 force=1",
        "new 13x6",
        "new 1x0 force=1",
        "scale abc",
        "scale 2,nope",
        "dot 3,7 size=nan",
        "stroke pts=garbage",
        'stroke pts="10,10,1.2 20,20"',
        'shape d="M 10 10 C 100 Z"',
        'dot 7,2 ctl.size="__import__(1)"',
        'dot 7,2 ctl.size="x.real"',
        'dot 7,2 ctl.size="2^999999"',
        'signal set cycle "cycle + 1"',
        "view at=23,34 size=12",
        "view size=12x23",
        "view zoom=0",
        'transform quad="2,1 1,3 4,4 2,1"',
        "layer set hidden=maybe",
        "layer del 1",
        "layer move 1 into=1",
        "brush not-a-brush",
        'gradient stops="#fff #000" from=0,0 to=0,0',
        "fill color=hsv(40,6,3)",
        "dot 80,60 brush=clone",
        "select rect 1 1 -5 7",
        "filter blur amount=3",
        'stroke pts="3,3 5,5" taper=-1,5',
    ],
)
def test_invalid_input_is_recoverable_and_does_not_advance_revision(project, script):
    project.run("fill color=#2187ab")
    with pytest.raises(PaintError):
        project.run(script)
    r = project.run("pick 3,4")
    assert r["results"][0]["hex"] == "#2187ab" and r["revision"] == 2 and not r["changed"]
