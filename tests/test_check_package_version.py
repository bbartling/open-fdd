"""The packaged tree may not change under an already released version."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path):
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp_path, check=True)

    (tmp_path / "open_fdd").mkdir()
    (tmp_path / "open_fdd/a.py").write_text("x = 1\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n')
    git("init", "-q")
    git("add", ".")
    git("commit", "-q", "-m", "release")
    git("tag", "open-fdd-v1.0.0")
    return tmp_path


def _changed(repo: Path):
    spec = importlib.util.spec_from_file_location("check_package_version", ROOT / "scripts/check_package_version.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.changed_files(repo)


def test_released_version_must_match_its_tag(repo):
    assert _changed(repo) == ("1.0.0", [])
    (repo / "open_fdd/a.py").write_text("x = 2\n")
    assert _changed(repo) == ("1.0.0", ["open_fdd/a.py"])
    (repo / "pyproject.toml").write_text('[project]\nversion = "1.0.1"\n')
    assert _changed(repo) == ("1.0.1", [])
