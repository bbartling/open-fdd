"""scripts/release_notes.py: the release body is the CHANGELOG section, and a missing section fails."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
rn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rn)

CHANGELOG = "# Changelog\n\nIntro.\n\n## 5.1.0\n\n- New thing.\n\n## 5.0.23\n\n- Old thing.\n\n## 5.0.19 - 2026-11-14 (app)\n\n- Dated.\n"


def test_section_is_bounded_by_the_next_heading():
    assert rn.section(CHANGELOG, "5.1.0") == "- New thing."
    assert rn.section(CHANGELOG, "5.0.23") == "- Old thing."
    assert rn.section(CHANGELOG, "5.0.19") == "- Dated."


def test_version_prefix_does_not_match_a_longer_version():
    with pytest.raises(SystemExit):
        rn.section(CHANGELOG, "5.0.2")


def test_missing_or_empty_section_fails():
    with pytest.raises(SystemExit):
        rn.section(CHANGELOG, "9.9.9")
    with pytest.raises(SystemExit):
        rn.section("## 1.0.0\n\n## 0.9.0\n- x\n", "1.0.0")


def test_notes_carry_checksums_and_links(tmp_path):
    sums = tmp_path / "SHA256SUMS"
    sums.write_text("ab12  open-fdd-5.1.0-duckdb.zip\ncd34 *open-fdd-5.1.0-timescale.zip\n", encoding="utf-8")
    text = rn.notes("v5.1.0", CHANGELOG, sums, "v5.0.23")
    assert text.startswith("- New thing.")
    assert "| `open-fdd-5.1.0-duckdb.zip` | `ab12` |" in text
    assert "| `open-fdd-5.1.0-timescale.zip` | `cd34` |" in text
    assert "/compare/v5.0.23...v5.1.0" in text
    assert "Old thing" not in text


def test_the_repo_changelog_has_notes_for_version():
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert rn.section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
