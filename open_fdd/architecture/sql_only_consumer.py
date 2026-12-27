"""Clean SQL-only consumer proof for 5.2.0 (#2119).

Executes distributed artifacts (rules bundle zip + wheel pack/analytics SQL), not the in-repo
``sql/fdd/render_rule`` convenience path. No RDF, no ``fdd.rdf_*`` projection tables, no preloaded building metadata.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_PERMANENT_PREFIXES = ("fdd.rdf_",)
# Optional reference-core tables (schema/core.duckdb.sql). Standalone SQL-only consumers must not load them.
OPTIONAL_CORE_TABLES = frozenset(
    {"fdd.point", "fdd.rule_result", "fdd.rule_config", "fdd.schema_meta", "fdd.input_sample"}
)
FORBIDDEN_IMPORTS = ("shifty", "pyshacl", "rdflib", "open_fdd.rdf_bindings", "open_fdd.ontology_audit.shape_maps")
FORBIDDEN_PACKAGES = ("shifty", "pyshacl", "rdflib", "pyoxigraph")
# Packaged under open_fdd/data/*.sql but not RCx analytics queries.
_WHEEL_NON_ANALYTICS_SQL = frozenset({"core", "rdf_projection", "fault_correlation", "history_align"})


def _wheel_json(name: str) -> dict:
    raw = resources.files("open_fdd").joinpath(f"data/{name}").read_text(encoding="utf-8")
    return json.loads(raw)


def expected_fdd_rule_ids() -> list[str]:
    return sorted(r["id"] for r in _wheel_json("fdd-catalog.json")["rules"])


def expected_analytics_ids() -> list[str]:
    """Artifact-backed inventory: every ``open_fdd/data/<stem>.sql`` analytics mirror (not ``CASES``)."""
    data = resources.files("open_fdd").joinpath("data")
    stems: list[str] = []
    for entry in data.iterdir():
        if not entry.name.endswith(".sql"):
            continue
        stem = entry.name[:-4]
        if stem in _WHEEL_NON_ANALYTICS_SQL:
            continue
        stems.append(stem)
    return sorted(stems)


def verify_analytics_leg_covers_wheel_inventory() -> list[str]:
    from open_fdd.parity.analytics_leg import CASES, SKIPPED

    wheel = set(expected_analytics_ids())
    covered = set(CASES) | set(SKIPPED)
    problems: list[str] = []
    if wheel - covered:
        problems.append(f"wheel analytics not in CASES or SKIPPED: {sorted(wheel - covered)}")
    if covered - wheel:
        problems.append(f"CASES/SKIPPED name analytics not in wheel: {sorted(covered - wheel)}")
    return problems


def wheel_pack_rule_ids() -> list[str]:
    pack = _wheel_json("pack-postgres.json")
    return sorted(pack["rules"])


def analytics_wheel_sql_stems() -> list[str]:
    """Every analytics query shipped as ``open_fdd/data/<stem>.sql``."""
    data = resources.files("open_fdd").joinpath("data")
    out: list[str] = []
    for name in expected_analytics_ids():
        path = data.joinpath(f"{name}.sql")
        if not path.is_file():
            raise FileNotFoundError(f"missing wheel analytics SQL open_fdd/data/{name}.sql")
        out.append(name)
    return out


def assert_clean_consumer_environment(*, strict_packages: bool | None = None) -> list[str]:
    import importlib.util

    if strict_packages is None:
        strict_packages = os.environ.get("OPENFDD_SQL_CONSUMER_STRICT_PACKAGES") == "1"
    problems: list[str] = []
    for mod in FORBIDDEN_IMPORTS:
        if mod in sys.modules:
            problems.append(f"forbidden import already loaded: {mod}")
    if strict_packages:
        for pkg in FORBIDDEN_PACKAGES:
            if importlib.util.find_spec(pkg) is not None:
                problems.append(f"forbidden package installed: {pkg}")
    return problems


def _catalog_tables(con) -> list[tuple[str, str]]:
    return [
        (str(schema), str(name))
        for schema, name in con.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema NOT IN ('information_schema', 'pg_catalog')"
        ).fetchall()
    ]


def assert_standalone_bundle_catalog(con, *, label: str) -> list[str]:
    """Standalone path: no ``fdd.*`` optional core tables and no RDF projection tables."""
    problems: list[str] = []
    for schema, name in _catalog_tables(con):
        qual = f"{schema}.{name}"
        low = qual.lower()
        schema_low = schema.lower()
        if schema_low != "main" and (low in OPTIONAL_CORE_TABLES or schema_low == "fdd"):
            problems.append(f"{label}: optional Open-FDD catalog table {qual}")
        for pref in FORBIDDEN_PERMANENT_PREFIXES:
            if pref in low or name.lower().startswith("rdf_"):
                problems.append(f"{label}: forbidden projection table {qual}")
    return problems


def assert_no_projection_tables(con, *, label: str) -> list[str]:
    """Backward-compatible alias for RDF checks only (prefer ``assert_standalone_bundle_catalog``)."""
    problems: list[str] = []
    for schema, name in _catalog_tables(con):
        qual = f"{schema}.{name}".lower()
        for pref in FORBIDDEN_PERMANENT_PREFIXES:
            if pref in qual or name.lower().startswith("rdf_"):
                problems.append(f"{label}: forbidden table {schema}.{name}")
    return problems


def build_rules_bundle_unpacked(tmp: Path) -> Path:
    """Build ``open-fdd-rules-<version>.zip`` and return the unpack directory (release layout)."""
    script = ROOT / "scripts" / "build_rules_bundle.py"
    out = tmp / "bundle_dist"
    out.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [sys.executable, str(script), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"build_rules_bundle failed: {proc.stderr or proc.stdout}")
    zips = list(out.glob("open-fdd-rules-*.zip"))
    if len(zips) != 1:
        raise RuntimeError(f"expected one rules zip under {out}, got {zips}")
    unpack = tmp / "bundle_unpacked"
    unpack.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zips[0]) as zf:
        zf.extractall(unpack)
    manifest_path = unpack / "rules-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError("rules-manifest.json missing from bundle")
    return unpack


def _standalone_duckdb_from_bundle(unpacked: Path, duckdb: Any):
    """Rules-bundle standalone consumer: helpers + scratch input tables only (no optional core)."""
    con = duckdb.connect(":memory:")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET TimeZone = 'UTC'")
    for rel in ("helpers/duckdb.sql", "schema/inputs.sql"):
        con.execute((unpacked / rel).read_text(encoding="utf-8"))
    con.execute("SET enable_external_access = false")
    return con


def _duckdb_with_optional_core_bundle(unpacked: Path, duckdb: Any):
    """Negative-control loader: optional ``fdd.*`` core tables (must fail standalone catalog checks)."""
    con = duckdb.connect(":memory:")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET TimeZone = 'UTC'")
    for rel in ("schema/core.duckdb.sql", "schema/input_sample.sql", "helpers/duckdb.sql", "schema/inputs.sql"):
        con.execute((unpacked / rel).read_text(encoding="utf-8"))
    con.execute("SET enable_external_access = false")
    return con


def verify_standalone_negative_control(unpacked: Path) -> list[str]:
    """Loading optional core must be detected before any rule SQL runs."""
    duckdb = __import__("duckdb")
    con = _duckdb_with_optional_core_bundle(unpacked, duckdb)
    problems = assert_standalone_bundle_catalog(con, label="negative_control_with_core")
    con.close()
    if not problems:
        return ["negative control failed: optional core tables not detected after schema/core.duckdb.sql"]
    return []


_FC1_QUICKSTART_INSERT = """
INSERT INTO history (
  equipment_id, timestamp_utc, operating_status,
  supply_fan_operating_status, supply_fan_speed_command,
  discharge_air_static_pressure, discharge_air_static_pressure_setpoint
)
SELECT 'AHU-1', TIMESTAMPTZ '2026-01-01 00:00:00+00' + i * INTERVAL '5 minutes',
  1, 1, 100, 80, 323
FROM range(25) AS t(i)
"""
# The one line that differs on PostgreSQL: ``range`` is DuckDB's, ``generate_series`` is inclusive.
_FC1_QUICKSTART_INSERT_POSTGRES = _FC1_QUICKSTART_INSERT.replace("range(25) AS t(i)", "generate_series(0, 24) AS t(i)")


def run_bundle_fc1_quickstart_smoke(unpacked: Path) -> list[str]:
    """Runnable bundle-root FC1 example (documented quickstart); expects 2.0 fault hours on AHU-1."""
    duckdb = __import__("duckdb")
    manifest = json.loads((unpacked / "rules-manifest.json").read_text(encoding="utf-8"))
    fc1_entry = next((r for r in manifest["rules"] if r["rule_id"] == "FC1"), None)
    if fc1_entry is None:
        return ["FC1 missing from bundle manifest"]
    sql_rel = fc1_entry["dialects"]["duckdb"]["file"]
    sql_path = unpacked / sql_rel
    if not sql_path.is_file():
        return [f"FC1 SQL missing at {sql_rel}"]
    con = _standalone_duckdb_from_bundle(unpacked, duckdb)
    problems = assert_standalone_bundle_catalog(con, label="fc1_quickstart_before")
    if problems:
        con.close()
        return problems
    con.execute(_FC1_QUICKSTART_INSERT)
    try:
        rows = con.execute(sql_path.read_text(encoding="utf-8")).fetchall()
    except Exception as exc:  # noqa: BLE001
        con.close()
        return [f"FC1 quickstart SQL failed: {exc}"]
    problems = assert_standalone_bundle_catalog(con, label="fc1_quickstart_after")
    con.close()
    if problems:
        return problems
    import math

    def _metric(label: str, raw: Any, *, col_index: int) -> str | None:
        if len(row) <= col_index:
            return f"FC1 quickstart: missing {label} column (row width {len(row)})"
        if raw is None:
            return f"FC1 quickstart: {label} is NULL for AHU-1"
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return f"FC1 quickstart: {label} is not numeric ({raw!r})"
        if not math.isfinite(val):
            return f"FC1 quickstart: {label} is not finite ({raw!r})"
        if abs(val - 2.0) > 1e-6:
            return f"FC1 quickstart: expected 2.0 {label}, got {raw}"
        return None

    for row in rows:
        if str(row[0]) != "AHU-1":
            continue
        for msg in (_metric("fault_hours", row[1], col_index=1), _metric("covered_hours", row[2], col_index=2)):
            if msg:
                return [msg]
        return []
    return ["FC1 quickstart: no result row for AHU-1"]


def _cell_value(row: dict, col: dict) -> Any:
    from datetime import datetime, timezone

    key = "ts" if col["name"] == "timestamp_utc" else col["name"]
    raw = row.get(key)
    if raw is None:
        return None
    if col["type"] == "timestamp":
        return datetime.fromtimestamp(float(raw) / 1000.0, tz=timezone.utc)
    if col["type"] == "text":
        return str(raw)
    val = float(raw)
    import math

    return None if math.isnan(val) else val


def _load_parity_inputs(con, manifest: dict, ds) -> None:
    from open_fdd.parity.zone_fraction import apply_zone_satisfied_fraction_to_history

    rows_by_table = {
        "history": apply_zone_satisfied_fraction_to_history(ds.history),
        "weather": ds.weather,
        "sensor_history": ds.sensor_history,
        "utility_interval": ds.utility_interval,
        "utility_monthly": ds.utility_monthly,
        "input_point": ds.input_point,
    }
    for table, spec in manifest["input_tables"].items():
        rows = rows_by_table.get(table) or []
        if not rows:
            continue
        names = ", ".join(f'"{c["name"]}"' for c in spec)
        postgres = type(con).__module__.startswith("psycopg")
        marks = ", ".join(["%s" if postgres else "?"] * len(spec))
        (con.cursor() if postgres else con).executemany(
            f"INSERT INTO {table} ({names}) VALUES ({marks})",
            [tuple(_cell_value(row, c) for c in spec) for row in rows],
        )


@dataclass
class ComputationRow:
    kind: str
    computation_id: str
    status: str
    row_count: int = 0
    detail: str = ""


@dataclass
class SqlOnlyConsumerReport:
    fdd_rule_ids: list[str] = field(default_factory=list)
    analytics_ids: list[str] = field(default_factory=list)
    computations: list[ComputationRow] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    bundle_rule_count: int = 0
    wheel_pack_rule_count: int = 0
    input_tables_loaded: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems and all(c.status == "ok" for c in self.computations)

    def inventory_dict(self) -> dict[str, object]:
        by_kind: dict[str, list[dict[str, object]]] = {"fdd_rule": [], "analytics": []}
        for row in self.computations:
            by_kind[row.kind].append(
                {
                    "id": row.computation_id,
                    "status": row.status,
                    "row_count": row.row_count,
                    "detail": row.detail or None,
                }
            )
        executed_fdd = {c.computation_id for c in self.computations if c.kind == "fdd_rule"}
        executed_an = {c.computation_id for c in self.computations if c.kind == "analytics"}
        return {
            "fdd_rule_count": len(self.fdd_rule_ids),
            "fdd_rule_ids": self.fdd_rule_ids,
            "analytics_count": len(self.analytics_ids),
            "analytics_ids": self.analytics_ids,
            "bundle_rule_count": self.bundle_rule_count,
            "wheel_pack_rule_count": self.wheel_pack_rule_count,
            "input_tables_loaded": self.input_tables_loaded,
            "executed_fdd_rules": sorted(executed_fdd),
            "executed_analytics": sorted(executed_an),
            "missing_fdd_rules": sorted(set(self.fdd_rule_ids) - executed_fdd),
            "missing_analytics": sorted(set(self.analytics_ids) - executed_an),
            "computations": by_kind,
            "ok": self.ok,
            "problems": self.problems,
        }


def run_bundle_fault_rules(unpacked: Path, *, seed: int = 0, equips: int = 4, days: int = 3) -> tuple[list[ComputationRow], list[str], list[str]]:
    duckdb = __import__("duckdb")
    manifest = json.loads((unpacked / "rules-manifest.json").read_text(encoding="utf-8"))
    from open_fdd.parity import generate

    ds = generate(seed, equips, days, "basic")
    problems = verify_standalone_negative_control(unpacked)
    con = _standalone_duckdb_from_bundle(unpacked, duckdb)
    problems.extend(assert_standalone_bundle_catalog(con, label="bundle_inventory_before"))
    _load_parity_inputs(con, manifest, ds)
    con.execute((unpacked / "schema/align_history.sql").read_text(encoding="utf-8"))
    loaded = [t for t in manifest["input_tables"] if con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] > 0]
    rows_out: list[ComputationRow] = []
    errors: dict[str, str] = {}
    for rule in manifest["rules"]:
        rid = rule["rule_id"]
        sql_path = unpacked / rule["dialects"]["duckdb"]["file"]
        if not sql_path.is_file():
            errors[rid] = f"missing bundle SQL {sql_path.name}"
            continue
        sql = sql_path.read_text(encoding="utf-8")
        if "{{" in sql or "{{>" in sql:
            errors[rid] = "bundle SQL still contains template markers"
            continue
        try:
            cur = con.execute(sql)
            n = cur.fetchall()
            rows_out.append(ComputationRow("fdd_rule", rid, "ok", len(n)))
        except Exception as exc:  # noqa: BLE001
            errors[rid] = f"{type(exc).__name__}: {exc}"
    problems.extend(assert_standalone_bundle_catalog(con, label="bundle_inventory_after"))
    con.close()
    for rid, msg in sorted(errors.items()):
        rows_out.append(ComputationRow("fdd_rule", rid, "error", 0, msg))
        problems.append(f"bundle rule {rid}: {msg}")
    expected = sorted(r["rule_id"] for r in manifest["rules"])
    missing = sorted(set(expected) - {r.computation_id for r in rows_out if r.status == "ok"})
    if missing:
        problems.append(f"bundle silent omission: {missing}")
    return rows_out, problems, loaded


def run_bundle_on_postgres(unpacked: Path, con: Any, *, seed: int = 0, equips: int = 4, days: int = 3) -> tuple[dict[str, int], list[str]]:
    """The same consumer path on an empty PostgreSQL 14+ database: helper functions, temporary inputs, shipped rule files.

    ``con`` is an autocommit psycopg connection. Returns rows per rule and the problems found; any permanent table is one.
    """
    from open_fdd.parity import generate

    manifest = json.loads((unpacked / "rules-manifest.json").read_text(encoding="utf-8"))
    sql = {r["rule_id"]: (unpacked / r["dialects"]["postgresql"]["file"]).read_text(encoding="utf-8") for r in manifest["rules"]}
    con.execute("SET TimeZone = 'UTC'")
    for rel in ("helpers/postgres.sql", "schema/inputs.sql"):
        con.execute((unpacked / rel).read_text(encoding="utf-8"))

    problems: list[str] = []
    con.execute(_FC1_QUICKSTART_INSERT_POSTGRES)
    quickstart = [tuple(row[:3]) for row in con.execute(sql["FC1"]).fetchall()]
    if quickstart != [("AHU-1", 2.0, 2.0)]:
        problems.append(f"FC1 quickstart: expected AHU-1 with 2.0 of 2.0 hours, got {quickstart}")
    con.execute("TRUNCATE history")

    ds = generate(seed, equips, days, "basic")
    _load_parity_inputs(con, manifest, ds)
    con.execute((unpacked / "schema/align_history.sql").read_text(encoding="utf-8"))
    rows: dict[str, int] = {}
    for rule_id, text in sorted(sql.items()):
        try:
            rows[rule_id] = len(con.execute(text).fetchall())
        except Exception as exc:  # noqa: BLE001 - reported per rule
            problems.append(f"bundle rule {rule_id}: {type(exc).__name__}: {exc}")
    permanent = con.execute(
        "SELECT schemaname || '.' || tablename FROM pg_tables "
        "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') AND schemaname NOT LIKE 'pg_temp%'"
    ).fetchall()
    problems.extend(f"permanent table created: {name}" for (name,) in permanent)
    return rows, problems


def verify_wheel_pack_inventory() -> list[str]:
    problems: list[str] = []
    catalog_ids = set(expected_fdd_rule_ids())
    pack_ids = set(wheel_pack_rule_ids())
    if pack_ids != catalog_ids:
        problems.append(
            f"wheel pack-postgres.json rules {len(pack_ids)} != fdd-catalog {len(catalog_ids)}: "
            f"missing={sorted(catalog_ids - pack_ids)[:5]} extra={sorted(pack_ids - catalog_ids)[:5]}"
        )
    pack = _wheel_json("pack-postgres.json")
    if not pack.get("duckdb_helpers_sql"):
        problems.append("wheel pack missing duckdb_helpers_sql")
    return problems


def run_wheel_analytics(*, seed: int = 0, equips: int = 4, days: int = 3) -> tuple[list[ComputationRow], list[str]]:
    from open_fdd.parity import generate
    from open_fdd.parity.analytics_leg import run_analytics

    analytics_wheel_sql_stems()
    ds = generate(seed, equips, days, "basic")
    rep = run_analytics(ds, engines=("duckdb",))
    rows: list[ComputationRow] = []
    problems: list[str] = []
    for qid, qrep in sorted(rep.get("queries", {}).items()):
        verdict = qrep.get("verdict", "error")
        engines = qrep.get("engines", {})
        eng = engines.get("duckdb", {})
        if verdict == "match":
            n = int(eng.get("rows", eng.get("sql_rows", 0)))
            rows.append(ComputationRow("analytics", qid, "ok", n))
        else:
            detail = qrep.get("error") or eng.get("error") or f"verdict={verdict}"
            rows.append(ComputationRow("analytics", qid, "error", 0, str(detail)))
            problems.append(f"analytics {qid}: {detail}")
    expected = set(expected_analytics_ids())
    ran = {r.computation_id for r in rows if r.status == "ok"}
    missing = sorted(expected - ran)
    if missing:
        problems.append(f"analytics silent omission: {missing}")
    if not rep.get("ok", False):
        problems.append("analytics_leg report not ok")
    return rows, problems


def run_minimal_pandas_fc1() -> list[str]:
    """Subset consumer path: ``pip install open-fdd[oracle]`` only (no DuckDB engine extra required)."""
    import importlib.util

    if importlib.util.find_spec("duckdb") is not None:
        return ["minimal pandas check refused: duckdb is installed"]
    from open_fdd.parity import generate, reference

    if os.environ.get("OPENFDD_SQL_CONSUMER_STRICT_PACKAGES") == "1":
        for pkg in FORBIDDEN_PACKAGES:
            if importlib.util.find_spec(pkg) is not None:
                return [f"minimal pandas check refused: {pkg} is installed"]
    ds = generate(0, 2, 1, "basic")
    ref = reference(ds, rules=["FC1"])
    if "FC1" not in ref or not ref["FC1"]:
        return ["pandas reference returned no FC1 rows"]
    problems: list[str] = []
    for equip_id, item in ref["FC1"].items():
        status = str(item.get("status", ""))
        if status.startswith("ERROR"):
            problems.append(f"FC1 equipment {equip_id}: {status}")
            continue
        if item.get("pandas") is None:
            problems.append(f"FC1 equipment {equip_id}: no numeric pandas result (status={status!r})")
    if problems:
        return problems
    pack = _wheel_json("pack-postgres.json")
    fc1_sql = (pack.get("rules") or {}).get("FC1", {}).get("sql", "")
    if not fc1_sql.strip():
        return ["wheel pack-postgres.json missing rendered FC1 SQL"]
    return []


def evaluate_sql_only_consumer(*, include_bundle: bool = True, include_analytics: bool = True) -> SqlOnlyConsumerReport:
    report = SqlOnlyConsumerReport()
    report.fdd_rule_ids = expected_fdd_rule_ids()
    report.analytics_ids = expected_analytics_ids()
    report.wheel_pack_rule_count = len(wheel_pack_rule_ids())
    report.problems.extend(assert_clean_consumer_environment())
    report.problems.extend(verify_wheel_pack_inventory())
    report.problems.extend(verify_analytics_leg_covers_wheel_inventory())

    if include_bundle:
        with tempfile.TemporaryDirectory(prefix="ofdd-rules-bundle-") as tmp:
            unpacked = build_rules_bundle_unpacked(Path(tmp))
            manifest = json.loads((unpacked / "rules-manifest.json").read_text(encoding="utf-8"))
            report.bundle_rule_count = int(manifest["rule_count"])
            if report.bundle_rule_count != len(report.fdd_rule_ids):
                report.problems.append(
                    f"bundle rule_count {report.bundle_rule_count} != catalog {len(report.fdd_rule_ids)}"
                )
            report.problems.extend(run_bundle_fc1_quickstart_smoke(unpacked))
            bundle_rows, bundle_problems, loaded = run_bundle_fault_rules(unpacked)
            report.computations.extend(bundle_rows)
            report.problems.extend(bundle_problems)
            report.input_tables_loaded = loaded

    if include_analytics:
        an_rows, an_problems = run_wheel_analytics()
        report.computations.extend(an_rows)
        report.problems.extend(an_problems)

    executed_fdd = {c.computation_id for c in report.computations if c.kind == "fdd_rule" and c.status == "ok"}
    if include_bundle:
        missing_fdd = sorted(set(report.fdd_rule_ids) - executed_fdd)
        if missing_fdd:
            report.problems.append(f"inventory missing fdd rules after run: {missing_fdd}")
    executed_an = {c.computation_id for c in report.computations if c.kind == "analytics" and c.status == "ok"}
    if include_analytics:
        missing_an = sorted(set(report.analytics_ids) - executed_an)
        if missing_an:
            report.problems.append(f"inventory missing analytics after run: {missing_an}")

    return report
