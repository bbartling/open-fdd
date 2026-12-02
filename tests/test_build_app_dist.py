"""#1567: the NF-native install tree (git URL / zip) is built from the same manifest nf_app_sync pushes."""
import importlib.util
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_app_dist", ROOT / "scripts" / "nf" / "build_app_dist.py")
dist = importlib.util.module_from_spec(spec)
sys.modules["build_app_dist"] = dist
spec.loader.exec_module(dist)


def test_check_passes_for_both_backends():
    assert dist.main(["--check"]) == 0


# The engine recipes rewrite these after the push-manifest copy.
STAMPED = {"/package.json", "/static/index.html", "/static/chart.html", "/static/tree.html", "/static/engine-build.json"}


def test_tree_matches_the_push_manifest(tmp_path):
    sync = dist._load_sync()
    m = sync.manifest(dist.APP_JSON)
    tree, files = dist.build(tmp_path, "duckdb")
    assert not dist.problems(tree, files, "duckdb")
    for nf_path, rel in m["files"].items():          # byte-for-byte what nf_app_sync uploads, except the recipe stamp
        if nf_path in STAMPED:
            continue
        assert (tree / nf_path.lstrip("/")).read_bytes() == sync.deploy_bytes(m, rel), nf_path
    native = json.loads((tree / "app.json").read_text(encoding="utf-8"))
    assert native["id"] == m["application"]["id"] == "open-fdd" and "hooks" not in native and "files" not in native
    assert {o["name"] for o in native["options"]} >= {"timezone", "weather", "exporters", "latitude", "longitude", "engine", "timescale"}
    assert sorted(p.stem for p in (tree / "hooks-update").glob("*.json")) == sorted(h["id"] for h in m["hooks"])


def test_each_engine_recipe_stamps_its_badge(tmp_path):
    for recipe, label, dep in (
        ("duckdb", "DuckDB backend", "@duckdb/node-api"),
        ("timescale", "Timescale backend", "pg"),
    ):
        tree, files = dist.build(tmp_path, recipe)
        assert not dist.problems(tree, files, recipe)
        for name in ("index.html", "chart.html", "tree.html"):
            html = (tree / "static" / name).read_text(encoding="utf-8")
            badge = re.search(r'id="engineBuild"[^>]*>([^<]*)</span>', html)
            assert badge and badge.group(1) == label, name
            assert not re.search(r"\d", badge.group(1))
            assert f'name="ofdd-engine-build" content="{recipe}"' in html
        rec = json.loads((tree / "static" / "engine-build.json").read_text(encoding="utf-8"))
        assert rec["id"] == recipe and rec["label"] == label and rec["libraryVersion"]
        version = json.loads((tree / "static" / "version.json").read_text(encoding="utf-8"))
        assert version["engineLabel"] == label and version["engineLibraryVersion"] == rec["libraryVersion"]
        assert version["engineBuild"] == recipe
        deps = json.loads((tree / "package.json").read_text(encoding="utf-8"))["dependencies"]
        assert set(deps) == {dep, "oxigraph"}
        assert "sql.js" not in deps and "@electric-sql/pglite" not in deps


def test_zip_is_reproducible_and_rooted(tmp_path):
    tree, files = dist.build(tmp_path / "a", "duckdb")
    z1 = dist.zip_tree(tree, files, tmp_path / "one.zip")
    z2 = dist.zip_tree(tree, files, tmp_path / "two.zip")
    assert z1.read_bytes() == z2.read_bytes()
    with zipfile.ZipFile(z1) as z:
        names = z.namelist()
    assert "app.json" in names and "hooks-update/weather.json" in names and not any(n.startswith("open-fdd") for n in names)


CAPS = {"weather": 64, "fdd": 128, "sparql": 96, "rdf": 64}


def _hooks(tree):
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (tree / "hooks-update").glob("*.json")}


def test_duckdb_build_is_pi_safe(tmp_path):
    tree, _ = dist.build(tmp_path, "duckdb")
    hooks = _hooks(tree)
    for hid, mb in CAPS.items():
        assert hooks[hid]["runtimeConfig"]["memoryLimit"] == mb, hid
    opts = {o["name"]: o["defaultValue"]["string"] for o in json.loads((tree / "app.json").read_text(encoding="utf-8"))["options"]}
    assert opts["duckdbMemoryLimit"] == "96MB" and opts["duckdbThreads"] == "1"


def test_timescale_build_drops_the_duckdb_caps(tmp_path):
    tree, _ = dist.build(tmp_path, "timescale")
    assert not any("runtimeConfig" in h for h in _hooks(tree).values())
    opts = {o["name"]: o["defaultValue"]["string"] for o in json.loads((tree / "app.json").read_text(encoding="utf-8"))["options"]}
    assert opts["engine"] == "timescale" and opts["duckdbMemoryLimit"] == "" and opts["duckdbThreads"] == ""


def test_duckdb_option_names_match_what_the_hook_reads():
    fdd = (ROOT / "nf-app" / "hooks" / "fdd.js").read_text(encoding="utf-8")
    assert "config.duckdbMemoryLimit" in fdd and "config.duckdbThreads" in fdd


def test_zip_names(tmp_path):
    assert dist.main(["--out", str(tmp_path), "--zip"]) == 0
    zips = sorted(p.name for p in tmp_path.glob("*.zip"))
    assert len(zips) == 2
    assert zips[0].startswith("open-fdd-") and zips[0].endswith("-duckdb.zip")
    assert zips[1].startswith("open-fdd-") and zips[1].endswith("-timescale.zip")
    v = zips[0][len("open-fdd-"):-len("-duckdb.zip")]
    assert zips == [f"open-fdd-{v}-duckdb.zip", f"open-fdd-{v}-timescale.zip"] and re.fullmatch(r"\d+\.\d+\.\d+", v)
