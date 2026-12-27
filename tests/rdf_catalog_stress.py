"""Every fault rule through RDF, SHACL and the shared tables against the same data loaded directly (#2016, #2119).

The repo's synthetic buildings become a Turtle model whose points report in mixed units. The bindings path sees only that
model and raw native samples; the direct path sees the original SI history. Both run the shipped SQL on PostgreSQL.
Weather and utility meters are not equipment points, so both paths take them from the dataset.

The ``inject`` profile plants readings exactly on a threshold (AHU-SATDEV, 2.777778 degC). Going through degF and back moves
those by one rounding step, so a few of them can land on the other side. With SI sensors the two paths are identical.

    POSTGRES_TEST_URL=... OPENFDD_PG_TEST_DISPOSABLE=1 python tests/rdf_catalog_stress.py --equips 8 --days 7 --profile edge
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from open_fdd.binding.model import load_catalog  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.rdf_bindings import ingest as ing  # noqa: E402
from open_fdd.rdf_bindings import sync, units  # noqa: E402
from open_fdd.rdf_bindings.catalog_shapes import catalog_manifest  # noqa: E402
from open_fdd.rdf_bindings.history_sql import history_insert_sql  # noqa: E402
from open_fdd.run_proof import RUN_PROOF_COLUMN, spec  # noqa: E402

PACK = json.loads((ROOT / "open_fdd/data/pack-postgres.json").read_text(encoding="utf-8"))
INPUTS_DDL = ROOT / "sql/fdd/input_contract.sql"
SITE = "urn:example:site-a"
DERIVED = {RUN_PROOF_COLUMN, "zone_satisfied_fraction"}


def _utc(ms: float) -> datetime:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def _present(value: Any) -> bool:
    return value is not None and not (isinstance(value, float) and math.isnan(value))


def _one_row_per_time(rows: list[dict]) -> list[dict]:
    """Same-instant duplicates keep the maximum per point, the loader policy of #2122."""
    merged: dict[tuple, dict] = {}
    for row in rows:
        kept = merged.setdefault((row["equipment_id"], row["ts"]), dict(row))
        for column, value in row.items():
            if _present(value) and (not _present(kept[column]) or value > kept[column]):
                kept[column] = value
    return list(merged.values())


def _slug(equipment: str) -> str:
    return equipment.lower().replace(" ", "-")


def source_unit(role: str, n: int) -> tuple[str | None, float, float]:
    """A unit for the ``n``-th equipment's point: SI on some, imperial or other accepted units on the rest."""
    choices = list(units._CONVERSIONS.get(ing.target_si_unit(role), {}).items())
    if not choices:
        return None, 1.0, 0.0
    name, (scale, offset) = choices[n % len(choices)]
    return name, scale, offset


def model_and_samples(ds) -> tuple[str, list[tuple[str, datetime, float]]]:
    """Turtle for the dataset (every equipment carries every marker, so every rule applies) and its native samples."""
    tags = sorted({tag for kind in load_catalog()["equipment_kinds"].values() for tag in kind})
    ttl = [
        "@prefix ph: <https://project-haystack.org/def/ph/4.0.0#> .",
        "@prefix phIoT: <https://project-haystack.org/def/phIoT/4.0.0#> .",
        "@prefix ref: <https://brickschema.org/schema/Brick/ref#> .",
        "@prefix qudt: <http://qudt.org/schema/qudt/> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix local: <urn:ofdd-spike:> .",
    ]
    samples: list[tuple[str, datetime, float]] = []
    by_equipment: dict[str, list[dict]] = {}
    for row in ds.history:
        by_equipment.setdefault(row["equipment_id"], []).append(row)
    for n, (equipment, rows) in enumerate(by_equipment.items()):
        markers = ", ".join(f"<https://project-haystack.org/def/phIoT/4.0.0#{tag}>" for tag in tags)
        ttl.append(f'local:{_slug(equipment)} a phIoT:equip ; rdfs:label "{equipment}" ; ph:hasTag phIoT:equip, {markers} .')
        for role in rows[0]:
            if role in {"equipment_id", "ts"} | DERIVED or not any(_present(r[role]) for r in rows):
                continue
            unit, scale, offset = source_unit(role, n)
            series = f"{equipment}/{role}"
            has_unit = f"qudt:hasUnit <{units.UNIT}{unit}> ; " if unit else ""
            ttl.append(
                f'local:{_slug(equipment)}.{role} a phIoT:point ; phIoT:equipRef local:{_slug(equipment)} ; '
                f'local:ofddRole "{role}" ; {has_unit}ref:hasExternalReference [ ref:hasTimeseriesId "{series}" ] .'
            )
            samples += [(series, _utc(r["ts"]), (float(r[role]) - offset) / scale) for r in rows if _present(r[role])]
    return "\n".join(ttl) + "\n", samples


def _proof_role(rows: list[dict]) -> str | None:
    """The first proof role this equipment has at all, status before command (sql/fdd/run_proof.json)."""
    own = spec()["own"]
    return next((r for r in [*own["status"], *own["command"]] if any(_present(row.get(r)) for row in rows)), None)


def direct_history(ds) -> tuple[list[str], list[tuple]]:
    """The dataset's own SI rows, with run proof resolved from the equipment's own proof roles as a host would."""
    roles = [c for c in ds.history[0] if c not in {"equipment_id", "ts"} | DERIVED]
    by_equipment: dict[str, list[dict]] = {}
    for row in _one_row_per_time(ds.history):
        by_equipment.setdefault(row["equipment_id"], []).append(row)
    out = []
    for equipment, rows in by_equipment.items():
        proof = _proof_role(rows)
        for row in rows:
            values = [float(row[r]) if _present(row[r]) else None for r in roles]
            out.append((equipment, _utc(row["ts"]), *values, row[proof] if proof and _present(row[proof]) else None))
    return ["equipment_id", "timestamp_utc", *roles, RUN_PROOF_COLUMN], out


def _load(con, table: str, columns: list[str], rows: list[tuple]) -> None:
    con.execute(f"TRUNCATE {table}")
    with con.cursor().copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)


def _verdicts(con, rule_id: str, names: dict[str, str]) -> dict[tuple, dict[str, Any]]:
    """Rows keyed by equipment (and sensor), numbers as floats."""
    cur = con.execute(PACK["rules"][rule_id]["sql"].rstrip().rstrip(";"))
    columns = [d.name for d in cur.description]
    out: dict[tuple, dict[str, Any]] = {}
    for values in cur.fetchall():
        row = dict(zip(columns, values))
        row = {k: names.get(v, v) if isinstance(v, str) else v for k, v in row.items()}
        key = (row["equipment_id"], row.get("series_id") or "")
        if key in out:
            raise AssertionError(f"{rule_id}: duplicate row {key}")
        out[key] = {k: float(v) if isinstance(v, (int, float)) or hasattr(v, "as_tuple") else v for k, v in row.items()}
    return out


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-7)
    return a == b


#: Metrics over one point. The bindings bring that point alone, so there is no row in a gap where the equipment's other points have one, and
#: these two count time from row to row. The direct path gets the same rows here.
ZONE_METRICS = ("FAULT-ELAPSED-HOURS", "ZONE-COMFORT-PCT")


def compare_paths(
    con, *, equips: int, days: int, profile: str, seed: int = 0, only: frozenset[str] | None = None
) -> dict[str, Any]:
    """Run all 92 rules (or ``only`` some) both ways on ``con`` (an empty database). Returns counts, timings and every difference."""
    ds = generate(seed, equips, days, profile)
    turtle, samples = model_and_samples(ds)
    seconds: dict[str, float] = {}

    def timed(name: str, start: float) -> None:
        seconds[name] = seconds.get(name, 0.0) + time.perf_counter() - start

    with tempfile.TemporaryDirectory() as tmp:
        model = Path(tmp) / "model.ttl"
        model.write_text(turtle, encoding="utf-8")
        manifest = catalog_manifest([model], Path(tmp), site_id=SITE)
        start = time.perf_counter()
        shifty_db = sqlite3.connect(ing.refresh_shifty_database(model, manifest.shape_files, Path(tmp) / "shifty.sqlite"))
        timed("shacl", start)
        start = time.perf_counter()
        tables = ing.ingest_from_shifty(shifty_db, manifest=manifest, model_path=model)
        shifty_db.close()
        timed("ingest", start)
    start = time.perf_counter()
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, SITE)
    timed("sync", start)

    con.execute("SET TimeZone = 'UTC'")
    con.execute(PACK["helpers_sql"])
    con.execute(INPUTS_DDL.read_text(encoding="utf-8"))
    con.execute(
        "CREATE TABLE historian_samples (site_id text, external_ref_id text, timestamp_utc timestamptz, value double precision)"
    )
    _load(con, "historian_samples", ["site_id", "external_ref_id", "timestamp_utc", "value"], [(SITE, *s) for s in samples])
    con.execute("CREATE INDEX ON historian_samples (site_id, external_ref_id)")
    con.execute("ANALYZE historian_samples")
    for table in ("weather", "utility_interval", "utility_monthly"):
        rows = getattr(ds, table)
        if rows:
            columns = [c for c in rows[0]]
            _load(
                con,
                table,
                ["timestamp_utc" if c == "ts" else c for c in columns],
                [tuple(_utc(r[c]) if c == "ts" else r[c] for c in columns) for r in rows],
            )

    names = {r["equipment_id"]: r["label"] for r in tables.equipment}
    eligible = {(r["computation_id"], r["equipment_uri"]) for r in tables.validation_status if r["conforms"]}
    label = {r["equipment_uri"]: r["label"] for r in tables.equipment}
    catalog = load_catalog()
    columns, rows = direct_history(ds)
    window = tuple(_utc(ms) for ms in ds.history_window_ms())
    report: dict[str, Any] = {"rules": 0, "rows": 0, "faulted_rows": 0, "samples": len(samples), "differences": []}
    for rule in catalog["rules"]:
        rule_id = rule["id"]
        if only and rule_id not in only:
            continue
        sweep = catalog["sensor_sweep_roles"].get(rule_id)
        assessed = {label[uri] for comp, uri in eligible if comp == rule_id}
        if not assessed:
            report["differences"].append({"rule": rule_id, "not_assessed": "no equipment is eligible, so nothing was compared"})
        direct = [r for r in rows if r[0] in assessed]
        if rule_id in ZONE_METRICS:
            direct = [r for r in direct if r[columns.index("zone_air_temperature")] is not None]
        _load(con, "history", columns, direct)
        if sweep:
            _load(
                con,
                "sensor_history",
                ["equipment_id", "series_id", "sensor_role", "unit", "timestamp_utc", "value"],
                [
                    (r["equipment_id"], f"{r['equipment_id']}/{role}", role, ing.target_si_unit(role), _utc(r["ts"]), r[role])
                    for r in _one_row_per_time(ds.history)
                    for role in sweep
                    if _present(r.get(role))
                ],
            )
            bound = {(r["equipment_id"], role) for r in ds.history for role in sweep if _present(r.get(role))}
            _load(
                con,
                "sweep_series",
                ["equipment_id", "series_id", "sensor_role", "unit", "window_start", "window_end"],
                [(e, f"{e}/{role}", role, ing.target_si_unit(role), *window) for e, role in sorted(bound)],
            )
        start = time.perf_counter()
        expected = _verdicts(con, rule_id, {})
        timed("rules_direct", start)

        con.execute("TRUNCATE history, sensor_history, sweep_series")  # the bindings path gets nothing from the direct one
        start = time.perf_counter()
        con.execute(history_insert_sql(rule_id, samples="historian_samples", window=window))
        timed("load_from_bindings", start)
        start = time.perf_counter()
        actual = _verdicts(con, rule_id, names)
        timed("rules_bindings", start)

        report["rules"] += 1
        report["rows"] += len(expected)
        report["faulted_rows"] += sum(1 for r in expected.values() if (r.get("fault_hours") or 0) > 0)
        if set(expected) != set(actual):
            report["differences"].append({"rule": rule_id, "missing": sorted(set(expected) - set(actual))[:3], "extra": sorted(set(actual) - set(expected))[:3]})
            continue
        for key, want in expected.items():
            got = actual[key]
            bad = {c: (want[c], got[c]) for c in want if c != "equipment_id" and not _same(want[c], got[c])}
            if bad:
                report["differences"].append({"rule": rule_id, "key": key, "columns": bad})
    report["seconds"] = {k: round(v, 2) for k, v in seconds.items()}
    return report


def main(argv: list[str] | None = None) -> int:
    from pg_disposable import database

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--equips", type=int, default=4)
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--profile", choices=("basic", "edge", "inject"), default="basic")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args(argv)
    with database() as con:
        report = compare_paths(con, equips=args.equips, days=args.days, profile=args.profile, seed=args.seed)
    print(json.dumps(report, indent=1, default=str))
    return 1 if report["differences"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
