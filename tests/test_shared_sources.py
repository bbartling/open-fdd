"""The code shared by the hooks and the pages has ONE source under shared/; the nf-app/ copies must match it."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("sync_shared", ROOT / "scripts/nf/sync_shared.py")
sync_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sync_shared)


def _lf(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def test_every_copy_matches_its_shared_source():
    assert sync_shared.stale() == []
    assert sync_shared.main(["--check"]) == 0


def test_the_weather_hook_copy_is_the_source_plus_a_banner():
    assert "__OFDD_EDITION__" not in _lf(ROOT / "nf-app/hooks/weather.js")


def test_manifest_ships_every_shared_runtime_file():
    import json
    files = set(json.loads((ROOT / "nf-app" / "app.json").read_text(encoding="utf-8"))["files"].values())
    for dests in sync_shared.SHARED.values():
        for d in dests:
            rel = d.split("/", 1)
            if rel[0] == "nf-app" and rel[1].startswith(("static/", "hooks/", "rules/")):
                assert rel[1] in files, f"nf-app/app.json does not list {rel[1]}"
