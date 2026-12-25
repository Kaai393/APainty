from io import BytesIO
from zipfile import ZipFile

from tools.reference import OUTPUT, reference
from tools.release import archive


def test_reference_is_current():
    assert OUTPUT.read_text(encoding="utf-8") == reference()


def test_repository_archive_is_deterministic_and_ready_to_extract():
    data = archive()
    assert data == archive()
    with ZipFile(BytesIO(data)) as z:
        names = z.namelist()
        assert set(names) >= {
            "pyproject.toml",
            "README.md",
            "apainty/__main__.py",
            "LICENSE",
            ".github/workflows/ci.yml",
            "tests/test_release.py",
            "AGENTS.md",
            "docs/REFERENCE.md",
        }
        assert len([n for n in names if n.endswith(".jpg")]) == 4
        assert len(names) == len(set(names))
        assert not any(
            n.startswith(("/", "..", ".git/", ".env")) or "__pycache__" in n or n.endswith(".pyc")
            for n in names
        )
