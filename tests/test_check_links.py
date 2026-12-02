"""Tests for the link helpers in scripts/check_links.py."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_links", ROOT / "scripts" / "check_links.py")
check_links = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_links)


def test_exists_true_for_existing_file(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert check_links.exists(tmp_path, "a.txt")


def test_exists_html_link_resolves_to_markdown_source(tmp_path):
    (tmp_path / "page.md").write_text("x")
    assert check_links.exists(tmp_path, "page.html")


def test_exists_extensionless_link_resolves_to_markdown(tmp_path):
    (tmp_path / "name.md").write_text("x")
    assert check_links.exists(tmp_path, "name")


def test_exists_directory_link_uses_index_md(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "index.md").write_text("x")
    assert check_links.exists(tmp_path, "sub")


def test_exists_false_for_missing_name(tmp_path):
    assert not check_links.exists(tmp_path, "missing")


def test_targets_skips_fenced_blocks_and_inline_code(tmp_path):
    md = tmp_path / "doc.md"
    md.write_text("\n".join([
        "[t](a.md)",
        '<a href="b.md">x</a>',
        "```",
        "[c](c.md)",
        "```",
        "`[d](d.md)` plain",
    ]), encoding="utf-8")
    assert list(check_links.targets(md)) == [(1, "a.md"), (2, "b.md")]


def test_is_generated_docs_file_matches_site_and_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(check_links, "DOCS", tmp_path)
    assert check_links.is_generated_docs_file(tmp_path / "_site" / "x.md")
    assert check_links.is_generated_docs_file(tmp_path / "vendor" / "bundle" / "x.md")


def test_is_generated_docs_file_false_for_source_and_outside_paths(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    monkeypatch.setattr(check_links, "DOCS", docs)
    assert not check_links.is_generated_docs_file(docs / "a.md")
    assert not check_links.is_generated_docs_file(tmp_path / "other" / "a.md")
