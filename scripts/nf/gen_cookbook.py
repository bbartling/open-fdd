#!/usr/bin/env python3
"""Generate the Rule Cookbook pages (docs/rules/*.md) from the code, so the docs cannot drift.

    python3 scripts/nf/gen_cookbook.py            # write the three pages
    python3 scripts/nf/gen_cookbook.py --check    # exit 1 if any committed page is stale

Pages: sql-cookbook.md, pandas-cookbook.md, parity.md. (docs/rules/index.md, the rule catalog, is gen_rule_docs.py.)
Per rule, the Inputs, Parameters and Outputs tables carry SI units, accepted declared units, expected range and parity status.
Sources (all read, nothing hand-copied): see docs_units.py, plus
  sql/fdd/generated/fdd-catalog.json        rule ids, kinds, roles, defaults (built from sql/fdd/registry.yaml)
  open_fdd/rules/cookbook_catalog.py    the pandas twin of each rule
No SQL or pandas source is pasted: each entry links to its file. Needs pandas + numpy + pyyaml (imports open_fdd.rules).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from docs_units import (INPUT_HEADER, PARAM_HEADER, Contract, cell, fmt, md_text, output_rows, param_rows,  # noqa: E402
                        parity_status, read_parity, read_pins, units_convention)

CATALOG = ROOT / "sql" / "fdd" / "generated" / "fdd-catalog.json"
TUNING = ROOT / "sql" / "fdd" / "tuning_catalog.json"
PACK = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"
OUT_DIR = ROOT / "docs" / "rules"

GH = "https://github.com/bbartling/open-fdd/blob/master"


def source_link(fn) -> str:
    """GitHub link to the line defining a pandas rule function (regenerated, so it tracks edits)."""
    import inspect

    line = inspect.getsourcelines(fn)[1]
    path = inspect.getsourcefile(fn).replace("\\", "/").split("/open_fdd/", 1)[1]
    return f"{GH}/open_fdd/{path}#L{line}"
PANDAS_ID = {"FC13-SAT-HIGH": "FC13"}  # SQL rule id -> pandas rule id where they differ (same as tests/parity/harness.py)

def engines_section(d: dict) -> str:
    """Engines, the pins CI actually checks, and the roles-file names used in each Inputs table."""
    ver = d["contract"].roles_version
    return f"""## Engines, pins and roles {{#engines}}

Node DuckDB (`@duckdb/node-api` 2.0.1-r.1) stores history as Parquet and Timescale runs the same Postgres pack. `auto` selects DuckDB. `sqlite` and `pglite` fail and name `duckdb`. Macros: `sql/fdd/duckdb/duckdb_helpers.sql`.

| Piece | What is checked |
|---|---|
| Core schema | `core_sql_sha256` in `sql/fdd/schema/core.catalog.json` is the sha256 of `sql/fdd/schema/core.sql`. `scripts/nf/build_core_schema.py --check` requires the NF and wheel copies to match that file. |
| Rule pack | `scripts/nf/build_sql_pack.py --check` requires `pack-postgres.json` to match the rendered templates. |
| Z-score SQL | `open_fdd/data/anomaly_zscore.sql` must equal `sql/analytics/anomaly_zscore.sql`. The other analytics queries are tested against their pandas twins on SQLite, DuckDB and PostgreSQL. |
| Parity | `tests/parity/baseline.json` pins the pandas == SQL verdict. An unlisted difference fails. |

`sql/fdd/port_manifest.json` stores a `source_sha256` per rule file. CI does not compare those hashes.

**Role** and **QUDT** come from [`roles/openfdd-roles.json`]({GH}/roles/openfdd-roles.json) (`openfdd-roles` {ver}). The SQL column is the 223P role name; Haystack is the pandas column. Damper, valve and fan-speed roles are `PERCENT` (0-100). Parameter thresholds are SI.

In 5.0.22 a sensor with its own saved limit uses a separate `series_id` arm. `clg_full_min` is 0.9.
"""


def run_proof_section(d: dict, sql: bool) -> str:
    """The run-proof gate (#1608), from sql/fdd/run_proof.json (shipped in the catalog as `operating_status`)."""
    rp = d["cat"]["operating_status"]
    own_s = " &gt; ".join(f"`{x}`" for x in rp["own"]["status"])
    own_c = " &gt; ".join(f"`{x}`" for x in rp["own"]["command"])
    refs = ", ".join(f"`{x}`" for x in rp["feeders"]["refs"])
    n_gated = sum(1 for r in d["rules"] if r.get("operating_status") == "gated")
    where = (f"the `history` column `operating_status` (0/1 or a 0-1 fraction; running when above {rp['threshold']})" if sql
             else f"the frame column `{rp['column']}` (running when above {rp['threshold']})")
    return f"""## Run proof gate {{#run-proof}}

{n_gated} of the {len(d['rules'])} rules count only samples while the equipment is **proven running**. The proof is the input role
`operating_status`: {where}. It is resolved from the model, never from a point name, in this order (first hit wins):

1. **The equipment's own proof**: a bound status role ({own_s}), then a bound command role ({own_c}).
2. **The feeding equipment's proof**, one hop: the equipment's {refs} target (a VAV to its AHU, a water loop to its pump or plant),
   then an `isFedBy` target, then any equipment that lists it under `feeds` (RDF: `brick:isFedBy` / `brick:feeds`). A feeder
   is judged by its own proof (step 1). Refs never cross sites; nothing is assumed when a ref is missing.
3. **None found**: the rule is **SKIPPED** with reason `{rp['skip_reason']}` (SQL: `fault_hours` NULL and `covered_hours` 0;
   pandas: status `SKIPPED_NO_RUN_PROOF`). It is never a silent PASS.

`require_run_proof` (default 1; the old name `require_operational_gate` is an alias) switches the gate off per rule. A sample
with no proof value is not proof. A rule that is not gated says why in its entry. SQL and pandas read the same `operating_status`
signal, and the parity harness checks that both skip the same equipment.

Rules that are not gated, and why:

| Rule | Why not |
|---|---|
""" + run_proof_table_rows(d["rules"])


def run_proof_table_rows(rules: list) -> str:
    """One row per distinct ``run_proof_note``; rules that share a note are listed together (#2036)."""
    groups: dict[str, list[str]] = {}
    for r in rules:
        if r.get("operating_status") == "gated":
            continue
        note = r.get("run_proof_note", "")
        groups.setdefault(note, []).append(r["id"])
    rows = []
    for note in sorted(groups, key=lambda n: groups[n][0]):
        ids = sorted(groups[note])
        rule_cell = f"`{ids[0]}`" if len(ids) == 1 else ", ".join(f"`{i}`" for i in ids)
        rows.append(f"| {rule_cell} | {cell(note)} |")
    return "\n".join(rows)


GROUPS = [
    ("ahu", "Air handling units", "AHU / RTU / MAU / DOAS: duct static, supply air, economizer, mixing and mode faults."),
    ("vav", "VAV terminals", "VAV boxes and other zone terminals: comfort, airflow, reheat and damper faults."),
    ("fcu", "Fan coil and zone equipment", "Fan coils, unit ventilators and other `zone_other` equipment."),
    ("plant", "Chillers and plants", "Chillers, chilled water and condenser water plants, cooling towers."),
    ("boiler", "Boilers", "Boiler plants."),
    ("heatpump", "Heat pumps", "Heat pumps."),
    ("meter", "Meters and utilities", "Energy and demand meters, utility bill analytics."),
    ("sensors", "Sensor validation and control loops", "Range, flatline, spike, stale and rate checks on every modeled sensor; PID hunting."),
    ("weather", "Weather", "Web weather versus the site's own outside air sensor."),
    ("general", "General", "Rules that apply to any equipment: runtime, comfort and elapsed-time analytics."),
]

UNIT_LABEL = {
    "frac": "fraction (0-1)",
    "degC": "°C", "degC_delta": "Δ°C", "degC_delta_per_h": "Δ°C/h", "pct": "%", "frac": "fraction (0-1)",
    "min": "min", "sec": "s", "h": "h", "L_per_s": "L/s", "Pa": "Pa", "kWh": "kWh", "ppm": "ppm",
    "bool": "0/1", "count": "count", "x": "× (scale)", "unit": "signal units", "%": "%",
    "PERCENT": "%", "DEG_C": "°C", "K": "K", "L-PER-SEC": "L/s", "MIN": "min", "HR": "h", "PA": "Pa",
    "KiloW-HR": "kWh", "KiloW": "kW", "PPM": "ppm", "PERCENT_RH": "%RH", "NUM": "count", "boolean": "0/1", "SEC": "s",
    "K-PER-HR": "K/h", "A": "A",
}
SI_UNITS = {"°C", "Δ°C", "Δ°C/h", "%", "%RH", "% out", "%/h", "fraction (0-1)", "min", "s", "sec", "h", "L/s", "Pa", "kWh", "kW", "ppm",
            "0/1", "count", "× (scale)", "x", "signal units", "eng", "cyc/h", "Δ°C/Δ°C", "A", "", "K", "K/h"}

# --------------------------------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------------------------------


def anchor(rule_id: str) -> str:
    return rule_id.lower()


def group_of(rule: dict) -> str:
    rid = rule["id"]
    kinds = rule.get("equipment_kinds") or []
    if rid.startswith("SV-") or rid == "PID-HUNT-1":
        return "sensors"
    if rid in ("OAT-METEO", "WX-1"):
        return "weather"
    if rid.startswith("FCU-"):
        return "fcu"
    if rid.startswith("UTIL-"):
        return "meter"
    first = kinds[0] if kinds else ""
    return {"ahu": "ahu", "vav": "vav", "chiller": "plant", "boiler": "boiler", "heatpump": "heatpump",
            "meter": "meter", "weather": "weather"}.get(first, "general")


# --------------------------------------------------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------------------------------------------------


def load() -> dict:
    cat = json.loads(CATALOG.read_text(encoding="utf-8"))
    tuning = {r["rule_id"]: r for r in json.loads(TUNING.read_text(encoding="utf-8"))["rules"]}
    rules = sorted(cat["rules"], key=lambda r: r["id"])
    from open_fdd.rules.cookbook_catalog import RULES_BY_ID  # noqa: E402 - needs sys.path set above
    from open_fdd.parity.metric_ids import METRIC_RULE_IDS
    from types import SimpleNamespace

    twins = {r["id"]: RULES_BY_ID[PANDAS_ID.get(r["id"], r["id"])] for r in rules if PANDAS_ID.get(r["id"], r["id"]) in RULES_BY_ID}
    for rid in METRIC_RULE_IDS:
        if rid in twins:
            continue
        t = tuning.get(rid, {})
        twins[rid] = SimpleNamespace(
            id=rid,
            title=t.get("title") or rid,
            equation="",
            summary="",
            equipment_kinds=("any equipment",),
            confirm_seconds=0.0,
            required_roles=tuple(),
            optional_roles=tuple(),
            params=(),
            compute=__import__("open_fdd.parity.metric_twins", fromlist=["reference_metric_rule"]).reference_metric_rule,
        )
    pack = json.loads(PACK.read_text(encoding="utf-8"))["rules"]  # the columns each rendered SQL really returns
    known, other, no_twin = read_parity()
    return {"cat": cat, "tuning": tuning, "pack": pack, "rules": rules, "twins": twins, "known": known, "other": other,
            "no_twin": no_twin, "pins": read_pins(), "contract": Contract()}


def grouped(d: dict) -> list[tuple[str, str, str, list[dict]]]:
    out = []
    for key, title, blurb in GROUPS:
        members = [r for r in d["rules"] if group_of(r) == key]
        if members:
            out.append((key, title, blurb, members))
    return out


def confirm_text(r: dict) -> str:
    c = r.get("confirm_seconds") or 0
    if not c:
        return "immediate"
    return f"{c // 60} min" if c % 60 == 0 else f"{c} s"


# --------------------------------------------------------------------------------------------------------------------
# shared entry pieces
# --------------------------------------------------------------------------------------------------------------------


def toc(d: dict) -> list[str]:
    out = ["## Rules by equipment\n"]
    for _key, title, _blurb, members in grouped(d):
        links = " · ".join(f"[{r['id']}](#{anchor(r['id'])})" for r in members)
        out.append(f"**{title}** ({len(members)}): {links}\n")
    return out


def parity_line(d: dict, rid: str) -> str:
    """Status only; the reason is written once, on the parity page the status links to (#1769)."""
    status = parity_status(rid, d["known"], d["no_twin"])
    text = f"**Parity** [{status}](parity.html#{anchor(rid)})"
    if status != "known divergence" and rid in d["other"]:
        text += f", except on {d['other'][rid][0].replace('_', '-')} data"
    return text


# Per-rule "Needed" wording where the registry list says "optional" for a mechanical reason: the hook only synthesizes
# occupancy_status (and computes the site zone fraction) for a rule that lists the role as OPTIONAL, so it cannot be listed as
# required, yet the rule assesses nothing without it (open_fdd/rules/runner.py _missing_roles).
NEEDED_NOTE = {
    "SCHED-MOTOR-OFFHRS": {
        "occupancy_status": "required (the FDD hook synthesizes it from the occupancy schedule when no point is bound)",
        "zone_satisfied_fraction": "required (the FDD hook computes it from the VAV zone temperatures; unknown while fewer than half of the zones served report)",
        **{r: "one motor proof required (status ranked before command)" for r in (
            "supply_fan_operating_status", "pump_operating_status", "chilled_water_pump_operating_status", "chiller_operating_status",
            "compressor_operating_status", "supply_fan_command", "chilled_water_pump_command", "condenser_water_pump_command",
            "cooling_tower_fan_command")},
    },
}


def inputs_table(d: dict, required: list[str], optional: list[str], rid: str = "") -> str:
    rows = list(INPUT_HEADER)
    seen = set()
    notes = NEEDED_NOTE.get(rid, {})
    for names, need in ((required, "required"), (optional, "optional")):
        for n in names:
            if n in seen:
                continue
            seen.add(n)
            rows.append(d["contract"].input_row(n, notes.get(n, need)))
    return "\n".join(rows)


def params_block(rows: list[str], info: bool) -> str:
    out = list(PARAM_HEADER) + rows
    if info:
        out += ["", "† informational: this control has no effect in the SQL template."]
    return "\n".join(out)


# --------------------------------------------------------------------------------------------------------------------
# SQL cookbook
# --------------------------------------------------------------------------------------------------------------------


def render_sql(d: dict) -> str:
    n = len(d["rules"])
    out = [f"""---
title: SQL cookbook
parent: Rules
nav_order: 1
---

# SQL cookbook

<!-- GENERATED by scripts/nf/gen_cookbook.py from the registry, input contract, tuning catalog and unit tables. Do not edit by hand. -->

**{n} SQL rules.** The text is PostgreSQL. Each entry gives the inputs, parameters and outputs
with their units, the parity status and a link to the SQL file. Python twins are in the [pandas cookbook](pandas-cookbook.html).
To run a rule on your own database see [Using SQL rules outside Open-FDD](borrowing-sql.html).

How a rule runs: the FDD hook passes one scoped, SI, wide `history` table (one column per role, one row per equipment and
timestamp) and reads one row per equipment back. A fault must hold for its confirm time. A gap longer than one hour is
unknown, not fault and not ok. `fault_hours` counts confirmed fault time. More in [sql/fdd/README.md]({GH}/sql/fdd/README.md).

""" + engines_section(d) + "\n\n" + run_proof_section(d, True) + "\n\n" + units_convention()]
    out += toc(d)
    out.append("\n---\n")
    for key, title, blurb, members in grouped(d):
        out.append(f"\n## {title} {{#group-{key}}}\n\n{blurb}\n")
        for r in members:
            rid = r["id"]
            tun = d["tuning"][rid]
            cols = d["pack"][rid].get("output_columns") or tun.get("output_columns") or []
            kinds = ", ".join(f"`{k}`" for k in r.get("equipment_kinds") or []) or "any equipment"
            twin = d["twins"].get(rid)
            twin_txt = f"[pandas twin](pandas-cookbook.html#{anchor(rid)})" if twin else "SQL only"
            req = r.get("required_roles") or []
            opt = [x for x in (r.get("optional_roles") or []) if x not in req]
            prow, _has_delta, info = param_rows(tun.get("parameters") or {})
            out.append(f"\n### {rid} {{#{anchor(rid)}}}\n")
            out.append(f"{md_text(r.get('description', ''))}\n")
            out.append(f"**Priority** {r.get('priority', '')} · **Equipment** {kinds} · **Confirm** {confirm_text(r)} · "
                       f"[SQL file]({GH}/sql/fdd/postgres/rules/{tun['sql_file']}) · {twin_txt}\n")
            out.append("**Inputs**\n\n" + inputs_table(d, req, opt, rid) + "\n")
            out.append("**Parameters**\n\n" + (params_block(prow, info) if prow else "_None._") + "\n")
            out.append("**Outputs**\n\n" + "\n".join(output_rows(cols)) + "\n")
            out.append(parity_line(d, rid) + "\n")
    return "\n".join(out).rstrip("\n") + "\n"


# --------------------------------------------------------------------------------------------------------------------
# pandas cookbook
# --------------------------------------------------------------------------------------------------------------------


def pandas_param_rows(rule) -> tuple[list[str], bool]:
    rows, has_delta = [], False
    for p in sorted(rule.params, key=lambda x: x.key):
        unit = UNIT_LABEL.get(p.unit, p.unit)
        has_delta = has_delta or unit.startswith("Δ")
        rows.append(f"| `{p.key}` | {cell(p.label)} | {fmt(p.default)} | {fmt(p.min)} | {fmt(p.max)} | {cell(unit)} |")
    return rows, has_delta


# Hand-written examples that really trip the fault (verified by gen_cookbook.py on every run).
HAND_EXAMPLES = {
    "FC1": ('{"discharge_air_static_pressure": 150.0, "discharge_air_static_pressure_setpoint": 250.0, "supply_fan_command": 1.0, "supply_fan_speed_command": 100.0}', "equip-1", "AHU",
            "Duct static (Pa) sits 100 Pa under its setpoint while the fan runs at full speed (PERCENT)."),
}


def example_code(rule) -> tuple[str, str]:
    """(source, note) of a minimal runnable example for a pandas rule in HAND_EXAMPLES."""
    frame, eid, etype, note = HAND_EXAMPLES[rule.id]
    src = [
        "import pandas as pd",
        "from open_fdd.rules import run_rule",
        "",
        "# one day on a 5-minute grid, UTC timestamps, every value SI (°C, Pa, L/s, kW; positions PERCENT 0-100; start/stop 0/1)",
        'idx = pd.date_range("2026-01-05", periods=288, freq="5min", tz="UTC", name="timestamp_utc")',
        f"df = pd.DataFrame({frame}, index=idx)",
        f'df.attrs.update(equipment_id="{eid}", equipment_type="{etype}")',
        "",
        f'result = run_rule("{rule.id}", df, params={{"confirm_min": {fmt(round(float(rule.confirm_seconds) / 60.0, 6))}}})',
        "print(result.status, result.fault_hours)",
    ]
    return "\n".join(src), note


def rule_text(rule) -> list[str]:
    """The line under the title: the equation, or the summary when there is none. The bold title already names the rule
    in words and the "Flags ..." summary only restates it, so each entry says it once (#1769)."""
    summary, eq = (rule.summary or "").strip(), (rule.equation or "").strip()
    if eq:
        return [eq]
    return [summary] if summary and summary != rule.title else []


def render_pandas(d: dict) -> str:
    from open_fdd.parity.metric_ids import METRIC_RULE_IDS

    twins = d["twins"]
    sql_only = [r for r in d["rules"] if r["id"] not in twins]
    n = len(twins)
    quick, quick_note = example_code(twins["FC1"])
    roles_ver = d["contract"].roles_version
    out = [f"""---
title: Pandas cookbook
parent: Rules
nav_order: 2
---

# Pandas cookbook

<!-- GENERATED by scripts/nf/gen_cookbook.py from open_fdd/rules/cookbook_catalog.py and the unit tables. Do not edit by hand. -->

**{n} pandas twins** of the [SQL cookbook](sql-cookbook.html) ([parity](parity.html)). Metric rules link the parity oracle; other entries name the function and equation.

**Conventions**

- SI `DataFrame`, UTC index, Haystack roles (`roles/openfdd-roles.json` {roles_ver}); no unit conversion inside rules.
- `run_rule` returns `status`, `fault_hours` (h) and fault masks; set `df.attrs["equipment_id"]` and `equipment_type`.

```python
{quick}
```

""" + units_convention(rules_text=False)]
    out += toc(d)
    out.append("\n---\n")
    for key, title, _blurb, members in grouped(d):  # the group blurbs are said once, in the SQL cookbook
        out.append(f"\n## {title} {{#group-{key}}}\n")
        for r in members:
            rid = r["id"]
            rule = twins.get(rid)
            out.append(f"\n### {rid} {{#{anchor(rid)}}}\n")
            if rule is None:
                out.append(f"**SQL only.** [SQL entry](sql-cookbook.html#{anchor(rid)}).\n")
                continue
            if rid in METRIC_RULE_IDS:
                out.append(
                    "**Metric twin.** [`reference_metric_rule`]"
                    "(https://github.com/bbartling/open-fdd/blob/master/open_fdd/parity/metric_twins.py) · "
                    f"[SQL](sql-cookbook.html#{anchor(rid)})\n"
                )
                tun = d["tuning"][rid]
                req = list(tun.get("required_roles") or [])
                opt = [x for x in tun.get("optional_roles") or [] if x not in req]
                cols = d["pack"][rid].get("output_columns") or d["tuning"][rid].get("output_columns") or []
                out.append("**Inputs**\n\n" + inputs_table(d, req, opt, rid) + "\n")
                prow, _has_delta, _info = param_rows(tun.get("parameters") or {})
                out.append("**Parameters**\n\n" + ("\n".join(PARAM_HEADER + prow) if prow else "_None._") + "\n")
                out.append("**Outputs**\n\n" + "\n".join(output_rows(cols)) + "\n")
                out.append(parity_line(d, rid) + "\n")
                continue
            kinds = ", ".join(f"`{k}`" for k in rule.equipment_kinds) or "any equipment"
            confirm = fmt(round(rule.confirm_seconds / 60.0, 6))
            # the confirm time is the confirm_min default in the Parameters table; say it here only if it is not there
            shown = any(p.key == "confirm_min" and fmt(p.default) == confirm for p in rule.params)
            out.append(f"**{md_text(rule.title)}** · {kinds} · " + ("" if shown else f"**Confirm** {confirm} min · ")
                       + f"[`{rule.compute.__name__}`]({source_link(rule.compute)}) · [SQL](sql-cookbook.html#{anchor(rid)})\n")
            for line in rule_text(rule):
                out.append(md_text(line) + "\n")
            req = list(rule.required_roles)
            opt = [x for x in rule.optional_roles if x not in req]
            prow, _has_delta = pandas_param_rows(rule)
            cols = d["pack"][rid].get("output_columns") or d["tuning"][rid].get("output_columns") or []
            out.append("**Inputs**\n\n" + inputs_table(d, req, opt, rid) + "\n")
            out.append("**Parameters**\n\n" + ("\n".join(PARAM_HEADER + prow) if prow else "_None._") + "\n")
            out.append("**Outputs**\n\n" + "\n".join(output_rows(cols)) + "\n")
            out.append(parity_line(d, rid) + "\n")
    return "\n".join(out).rstrip("\n") + "\n"


# --------------------------------------------------------------------------------------------------------------------
# parity
# --------------------------------------------------------------------------------------------------------------------


DATASET_TITLES = {
    "basic/0/4/3": "4 equip x 3 d",
    "basic/0/8/7": "8 equip x 7 d (CI stress size)",
    "edge/0/2/3": "edge, 2 equip x 3 d",
    "edge/0/4/3": "edge, 4 equip x 3 d",
    "edge/0/8/7": "edge, 8 equip x 7 d (CI stress size)",
}


def pinned_deltas_table(d: dict) -> str:
    """Every known difference with the expected SQL-vs-pandas delta the stress run pins for it, per canonical dataset."""
    keys = [k for k in DATASET_TITLES if any(k in p for p in d["pins"].values())]
    head = ["Rule", "Scope"] + [DATASET_TITLES[k] for k in keys]
    scope = {rid: "all" for rid in d["known"]}
    scope.update({rid: s for rid, (s, _why) in d["other"].items()})
    rows = []
    for rid in sorted(scope):
        cells = []
        for k in keys:
            pin = d["pins"].get(rid, {}).get(k)
            cells.append("-" if pin is None else f"{pin['hours']:g} h &plusmn; {pin['tol']:g}")
        rows.append(f"| [{rid}](#{anchor(rid)}) | {scope[rid].replace('_', '-')} | " + " | ".join(cells) + " |\n")
    return f"""
## Pinned deltas

Each known difference carries its expected delta: the sum over all equipment of the absolute fault-hours difference between SQL and
pandas (a skipped pandas side counts as 0 h), with a tolerance, for the canonical seed (0) and dataset. `tests/parity/stress.py` fails
when an observed delta leaves its band, so a known difference cannot grow unnoticed; a rule that matches on a dataset is pinned at 0 h.
The deltas live in `open_fdd/data/parity_known_differences.json` (`expected`, keyed `profile/seed/equips/days`).

| {" | ".join(head)} |
|{"---|" * len(head)}
""" + "".join(rows)


def render_parity(d: dict) -> str:
    twins, known, no_twin = d["twins"], d["known"], d["no_twin"]
    total = len(d["rules"])
    matched = [r for r in d["rules"] if r["id"] in twins and r["id"] not in known]
    out = [f"""---
title: Parity
parent: Rules
nav_order: 4
---

# Parity

<!-- GENERATED by scripts/nf/gen_cookbook.py from tests/parity/test_parity.py and open_fdd/data/parity_known_differences.json. Do not edit by hand. -->

SQL is the production result; pandas is the reference. The strict suite ([tests/parity]({GH}/tests/parity/)) runs a seeded two-equipment,
three-day SI dataset through Node DuckDB and pandas and pins the match and known-divergence sets. Timescale is
checked too when configured. A pass is evidence for that dataset, not proof for every input. Run it with
`python -m pytest tests/parity -q`.

| | Rules |
|---|---:|
| SQL rules | **{total}** |
| With a pandas twin | **{len(twins)}** |
| Match on the synthetic suite | **{len(matched)}** |
| Known divergence | **{len(known)}** |
| SQL only (no twin) | **{len(no_twin)}** |

**Units.** Parity is checked in SI. Imperial input is converted to SI at ingest, so SQL on imperial input equals SQL on SI input by
construction; `to_imperial` / `from_imperial` in the [harness](parity-harness.html) round-trip the dataset to 1e-9.

**Fraction parameters.** `frac` rule parameters travel as PERCENT on the wire and the runner divides by 100 (`CookbookParam.__post_init__`), so tests pass 50.0 while SQL gets 0.5.

**Rule 85.** SCHED-MOTOR-OFFHRS uses `zone_satisfied_fraction` derived from each equipment's `zone_air_temperature` (the hook band and `zone_satisfied_fraction_pandas`, same as production). The NF pre-pass is also covered in `nf-app/tests/zone-fraction.test.mjs`.

**Third leg: the SPARQL client.** The CI job
`pandas == SQL == SPARQL-client` serves the synthetic data as a synthetic NF and fetches it through the shipped `sparql-data` hook
with `open_fdd.nf.sparql_data`. The job requires the client's SI frames and results (status, fault hours, gated samples) to equal the oracle's, and the
same verdict against the SQL pack, held to the same pinned known differences. A motor-status case (fan ON, OFF, ON, plus a
command-only variant) checks that a fault injected while the fan is OFF never counts and one injected while ON counts the same in all three legs.

## Per rule

| Rule | pandas SI vs SQL SI | Note |
|---|---|---|
"""]
    for r in d["rules"]:
        rid = r["id"]
        status = parity_status(rid, known, no_twin)
        if status == "SQL only":
            note = "aggregate or utility analytic, no pandas function"
        elif status == "known divergence":
            note = known[rid]
        elif rid in d["other"]:
            scope, why = d["other"][rid]
            note = f"match; differs only on {scope.replace('_', '-')} data: {why}"
        else:
            note = ""
        out.append(f'| <a id="{anchor(rid)}"></a>[{rid}](sql-cookbook.html#{anchor(rid)}) | {status} | {cell(note)} |\n')
    out.append(pinned_deltas_table(d))
    out.append(f"""
Known differences: [KNOWN_DIFFERENCES.md]({GH}/sql/fdd/KNOWN_DIFFERENCES.md). Wider SI stress run: `python tests/parity/stress.py --equips 8 --days 7`.

## Change a rule

1. SQL: edit `sql/fdd/postgres/rules/<rule>.sql`, then `sql/fdd/registry.yaml` and `sql/fdd/tuning_catalog.json`. New roles go in `role_map.json` and `input_contract.json`. See [Writing SQL rules](../sql-rules.html).
2. pandas: add the function in `open_fdd/rules/` and register it in `cookbook_catalog.py`. Keep role names, SI units, defaults, confirm time and gating the same as SQL.
3. Add the fault, healthy, missing-input and boundary cases to the parity dataset.
4. If the two intentionally differ, add the rule, a reason and the expected delta (`expected`, fault hours and tolerance per canonical dataset) to `open_fdd/data/parity_known_differences.json`.
5. Regenerate: `python scripts/nf/gen_rule_docs.py && python scripts/nf/gen_cookbook.py`.

Use the [parity harness](parity-harness.html) to run the same proof on your own database.
""")
    return "".join(out)


# --------------------------------------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------------------------------------


def verify_examples(d: dict) -> list[str]:
    """Run every hand-written pandas example; each must really trip the fault. Returns problems."""
    import warnings
    problems = []
    for rid in HAND_EXAMPLES:
        rule = d["twins"][rid]
        code, _ = example_code(rule)
        ns: dict = {}
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                exec(compile(code.replace("print(result.status, result.fault_hours)", "pass"), f"<example {rid}>", "exec"), ns)  # noqa: S102
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{rid}: example raised {type(exc).__name__}: {exc}")
            continue
        if ns["result"].status != "FAULT":
            problems.append(f"{rid}: hand example returned {ns['result'].status}, expected FAULT")
    return problems


IMPERIAL = re.compile(r"°F|\bdegF\b|\bcfm\b|\bgpm\b|\bpsi\b|\bin\.?\s?w\.?c\b|inH2O|\bBtu|\btons?\b", re.I)


def imperial_leftovers(d: dict) -> list[str]:
    """Anything that is not SI in a parameter unit, label, role or rule text. The docs are SI-only, so this fails the build."""
    bad = []
    for rid, tun in d["tuning"].items():
        for k, p in (tun.get("parameters") or {}).items():
            if UNIT_LABEL.get(p.get("unit", ""), p.get("unit", "")) not in SI_UNITS or IMPERIAL.search(p.get("label", "") + k):
                bad.append(f"SQL {rid}.{k}: unit {p.get('unit')!r}, label {p.get('label')!r}")
    for rid, rule in d["twins"].items():
        for p in rule.params:
            if UNIT_LABEL.get(p.unit, p.unit) not in SI_UNITS or IMPERIAL.search(p.label + p.key):
                bad.append(f"pandas {rid}.{p.key}: unit {p.unit!r}, label {p.label!r}")
        if IMPERIAL.search(rule.title + " " + rule.equation + " " + rule.summary):
            bad.append(f"pandas {rid}: imperial text in title/equation/summary")
    return bad


def render_all() -> dict[str, str]:
    d = load()
    leftovers = imperial_leftovers(d)
    if leftovers:
        raise SystemExit("non-SI values in the rule catalogs (fix the catalog, not the docs):\n  " + "\n  ".join(leftovers))
    problems = verify_examples(d)
    if problems:
        raise SystemExit("pandas examples are broken:\n  " + "\n  ".join(problems))
    return {
        "sql-cookbook.md": render_sql(d),
        "pandas-cookbook.md": render_pandas(d),
        "parity.md": render_parity(d),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if any generated page is stale")
    args = ap.parse_args()
    pages = render_all()
    stale = []
    for name, text in pages.items():
        path = OUT_DIR / name
        if args.check:
            cur = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.is_file() else ""
            if cur != text:
                stale.append(f"docs/rules/{name}")
        else:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote docs/rules/{name} ({len(text.splitlines())} lines)")
    if args.check:
        if stale:
            print("stale: " + ", ".join(stale) + " (run python3 scripts/nf/gen_cookbook.py)", file=sys.stderr)
            return 1
        print(f"docs/rules/*.md is up to date ({len(pages)} pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
