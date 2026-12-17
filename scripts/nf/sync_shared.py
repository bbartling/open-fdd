#!/usr/bin/env python3
"""Copy the code that lives once under shared/ into the app tree (nf-app/).

The NF app is served from its own folder (the installer reads the app.json file list, the type checks and
tests read the tree), so a shared file still has to exist inside it. Its ONE source lives under shared/; this script
writes the copies, each with a one-line "generated copy" banner, and ``--check`` fails (exit 1, for CI and pytest) when
a copy is missing, hand-edited or stale. Edit shared/..., run this script, commit both.

    shared/paging.js                        -> nf-app/hooks/lib/paging.js, nf-app/static/paging.js
    shared/hooks/settings.js                -> nf-app/hooks/lib/settings.js
    shared/hooks/site-timezone.js           -> nf-app/hooks/lib/site-timezone.js   (the fdd / analytics hooks' site time zone, same order as the UI)
    shared/hooks/start-hook-args.js         -> nf-app/hooks/lib/start-hook-args.js   (NF StartHook string-map args)
    shared/hooks/rdf.js                     -> nf-app/hooks/rdf.js   (the model as Turtle, paged)
    shared/zone-band.js                     -> nf-app/hooks/lib/zone-band.js, nf-app/static/zone-band.js   (the occupied zone temperature range slider's band, 5.0.22)
    shared/role-limits.js                   -> nf-app/hooks/lib/role-limits.js, nf-app/static/role-limits.js   (sweep role-limit overrides, #1589)
    shared/hooks/open_meteo_weather.js      -> nf-app/hooks/weather.js
    shared/static/<file>                    -> nf-app/static/<file>
        the dashboard shell: app-core.js (top bar, equip pickers, tab router, Overview, Charts, Points, BACnet Server,
        Model & RDF, live loop), charts.js (chart catalog, range / history helpers), theme.js (light / dark + ECharts
        themes), chart-page.js (chart.html), tree.js (tree.html), base.css (CSS base); and nf.js, model.js,
        theme-init.js, tree.css, version.js
    shared/types/shapes.d.ts                -> nf-app/types/shapes.d.ts

Files that are not shared stay in nf-app/: app.js (registers the FDD / RCx / Export tabs, units toggle and Run FDD
through the ofddTabs / ofddWire registries of app-core.js), index.html / chart.html / tree.html, style.css (rules on
top of base.css), fdd*.js, rcx*.js, energy.js, export.js, units.js, ... The SPARQL panel and hook are also shared
(`shared/static/sparql.js`, `shared/hooks/sparql.js`).

    python scripts/nf/sync_shared.py            # write the copies
    python scripts/nf/sync_shared.py --check    # exit 1 when a copy is missing or differs from its source
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# source (relative to the repo root) -> destinations (relative to the repo root)
SHARED: dict[str, list[str]] = {
    "shared/paging.js": [f"nf-app/{sub}/paging.js" for sub in ("hooks/lib", "static")],
    "shared/hooks/settings.js": ["nf-app/hooks/lib/settings.js"],
    "shared/hooks/site-timezone.js": ["nf-app/hooks/lib/site-timezone.js"],
    "shared/hooks/start-hook-args.js": ["nf-app/hooks/lib/start-hook-args.js"],
    "shared/hooks/rdf.js": ["nf-app/hooks/rdf.js"],
    "shared/hooks/sparql.js": ["nf-app/hooks/sparql.js"],
    "shared/static/sparql.js": ["nf-app/static/sparql.js"],
    "shared/role-limits.js": ["nf-app/hooks/lib/role-limits.js", "nf-app/static/role-limits.js"],
    "shared/rule-tuning.js": ["nf-app/hooks/lib/rule-tuning.js", "nf-app/static/rule-tuning.js"],
    "shared/zone-band.js": ["nf-app/hooks/lib/zone-band.js", "nf-app/static/zone-band.js"],
    "shared/hooks/open_meteo_weather.js": ["nf-app/hooks/weather.js"],
    "shared/types/shapes.d.ts": ["nf-app/types/shapes.d.ts"],
}
# #1649: the portable SQL analytics run in the NF analytics hook (hooks/lib/sql-analytics.js); pandas is the reference
for _name in ("motor_weekly_runtime", "mech_cooling_oat_bins", "economizer_metrics", "economizer_points", "bas_vs_web_oat", "bas_vs_web_points", "zone_satisfied_fraction", "zone_percentile_band", "box_plot_stats", "box_plot_outliers"):
    SHARED[f"sql/analytics/{_name}.sql"] = [f"nf-app/rules/analytics/{_name}.sql"]
SHARED["sql/analytics/motor_weekly_runtime_skipped.sql"] = ["nf-app/rules/analytics/motor_weekly_runtime_skipped.sql"]
for _frag in (ROOT / "sql" / "analytics" / "fragments").glob("*.sql"):
    SHARED[f"sql/analytics/fragments/{_frag.name}"] = [f"nf-app/rules/analytics/fragments/{_frag.name}"]
# JSON: no banner (no comments). The Overview motor chart reads the same file as a script global (static/motor-roles.js)
SHARED["sql/analytics/motor_roles.json"] = ["nf-app/rules/analytics/motor_roles.json", "nf-app/static/motor-roles.js"]
for _name in ("nf.js", "model.js", "theme-init.js", "tree.css", "version.js",
              "app-core.js", "charts.js", "theme.js", "chart-page.js", "tree.js", "base.css"):
    SHARED[f"shared/static/{_name}"] = [f"nf-app/static/{_name}"]


def banner(source: str, dest: str) -> str:
    if dest.endswith(".json"):
        return ""
    text = f"GENERATED COPY of {source} by scripts/nf/sync_shared.py: edit the source, then re-run the script."
    if dest.endswith(".sql"):
        return f"-- {text}"
    return f"/* {text} */" if dest.endswith(".css") else f"// {text}"


def expected(source: str, dest: str) -> str:
    """The destination's text (LF line endings): banner line + the source."""
    body = (ROOT / source).read_bytes().decode("utf-8").replace("\r\n", "\n")
    if dest.endswith("motor-roles.js"):      # the families without the _doc note, as a browser global
        doc = {k: v for k, v in json.loads(body).items() if k != "_doc"}
        body = "globalThis.OFDD_MOTOR_ROLES = " + json.dumps(doc, indent=1) + ";\n"
    head = banner(source, dest)
    return (head + "\n" if head else "") + body


def pairs() -> list[tuple[str, str]]:
    return [(src, dst) for src, dests in SHARED.items() for dst in dests]


def stale() -> list[str]:
    """Destinations that are missing or whose content (line endings ignored) differs from their source."""
    out = []
    for src, dst in pairs():
        path = ROOT / dst
        have = path.read_bytes().decode("utf-8").replace("\r\n", "\n") if path.is_file() else None
        if have != expected(src, dst):
            out.append(dst)
    return out


def write_all() -> list[str]:
    wrote = []
    for src, dst in pairs():
        path = ROOT / dst
        text = expected(src, dst)
        have = path.read_bytes().decode("utf-8") if path.is_file() else None
        crlf = have is not None and "\r\n" in have          # keep a CRLF checkout CRLF (git normalizes either way)
        out = text.replace("\n", "\r\n") if crlf else text
        if have != out:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(out.encode("utf-8"))
            wrote.append(dst)
    return wrote


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="do not write; exit 1 if any copy is missing or stale")
    args = ap.parse_args(argv)
    for src, _ in pairs():
        if not (ROOT / src).is_file():
            print(f"missing shared source {src}", file=sys.stderr)
            return 1
    if args.check:
        bad = stale()
        if bad:
            print("shared copies are stale (run python scripts/nf/sync_shared.py): " + ", ".join(bad), file=sys.stderr)
            return 1
        print(f"shared copies are up to date ({len(pairs())} files from {len(SHARED)} sources)")
        return 0
    wrote = write_all()
    for dst in wrote:
        print(f"wrote {dst}")
    print(f"{len(wrote)} file(s) written, {len(pairs()) - len(wrote)} already current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
