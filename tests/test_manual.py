import json
import re
from pathlib import Path

import pytest

from apainty import Project
from apainty.cli import request

ROOT = Path(__file__).resolve().parents[1]
PAGES = [ROOT / "README.md", ROOT / "AGENTS.md", *sorted((ROOT / "docs").glob("*.md"))]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_manual_paintings_and_links(page, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = page.read_text(encoding="utf-8")
    for i, program in enumerate(re.findall(r"```apt\n(.*?)\n```", source, re.S)):
        assert Project(tmp_path / str(i)).run(program, trial=True)["ok"]
    for link in re.findall(r"\]\(([^()]+)\)", source):
        if "://" not in link and not link.startswith("#"):
            assert (page.parent / link.split("#")[0]).exists(), link


def test_documented_session_runs_as_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    text = (ROOT / "docs/PROTOCOL.md").read_text(encoding="utf-8")
    transcript = re.findall(r"```jsonl\n(.*?)\n```", text, re.S)[0]
    p = Project(tmp_path / "example")
    responses = [request(p, json.loads(line)) for line in transcript.splitlines()]
    assert [r["revision"] for r in responses] == [1, 1, 2, 2]
    assert Path("idea.png").read_bytes() == Path("accepted.png").read_bytes()
