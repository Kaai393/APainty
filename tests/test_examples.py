import json

from apainty.syntax import parse
from tools.examples import MANIFEST, ROOT, status


def test_one_self_contained_script_and_current_render_per_study():
    studies = json.loads(MANIFEST.read_text(encoding="utf-8"))["studies"]
    ids = {s["id"] for s in studies}
    assert ids == {"alice", "elf", "gumi", "teto"} and len(studies) == 4
    assert {p.stem for p in ROOT.glob("*.jpg")} == {p.stem for p in ROOT.glob("*.apt")} == ids
    for item in studies:
        calls = parse((ROOT / (item["id"] + ".apt")).read_text(encoding="utf-8"))
        assert calls[0].op == "new" and len(calls) > 30
        assert not {"view", "import", "export", "compare"} & {c.op for c in calls}
        assert status(item) == "current", (
            "Run python -m tools.examples render after editing the studies"
        )
