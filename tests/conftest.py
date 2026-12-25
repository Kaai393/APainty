from pathlib import Path

import pytest

from apainty import Project


@pytest.fixture
def project(tmp_path: Path) -> Project:
    handle = Project(tmp_path / "test.apaint")
    handle.run("new 128x96 bg=none seed=32")
    return handle
