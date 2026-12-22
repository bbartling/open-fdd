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
FORBIDDEN_IMPORTS = ("shifty", "pyshacl", "rdflib", "open_fdd.rdf_bindings", "open_fdd.ontology_audit.shape_maps")
FORBIDDEN_PACKAGES = ("shifty", "pyshacl", "rdflib", "pyoxigraph")
# Packaged under open_fdd/data/*.sql but not RCx analytics queries.
_WHEEL_NON_ANALYTICS_SQL = frozenset(
    {"core", "rdf_projection", "fault_correlation", "datafusion_weather_asof_equipment"}
)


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


def assert_no_projection_tables(con, *, label: str) -> list[str]:
    rows = con.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_schema NOT IN ('information_schema', 'pg_catalog', 'main')"
    ).fetchall()
    problems: list[str] = []
    for schema, name in rows:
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


def _offline_duckdb_from_bundle(unpacked: Path, duckdb: Any):
    con = duckdb.connect(":memory:")
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    con.execute("SET TimeZone = 'UTC'")
    for rel in ("schema/core.duckdb.sql", "schema/input_sample.sql", "helpers/duckdb.sql", "schema/inputs.sql"):
        con.execute((unpacked / rel).read_text(encoding="utf-8"))
    con.execute("SET enable_external_access = false")
    return con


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
    }
    for table, spec in manifest["input_tables"].items():
        rows = rows_by_table.get(table) or []
        if not rows:
            continue
        names = ", ".join(f'"{c["name"]}"' for c in spec)
        marks = ", ".join("?" * len(spec))
        con.executemany(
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
    con = _offline_duckdb_from_bundle(unpacked, duckdb)
    problems = assert_no_projection_tables(con, label="bundle_duckdb")
    _load_parity_inputs(con, manifest, ds)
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
    con.close()
    for rid, msg in sorted(errors.items()):
        rows_out.append(ComputationRow("fdd_rule", rid, "error", 0, msg))
        problems.append(f"bundle rule {rid}: {msg}")
    expected = sorted(r["rule_id"] for r in manifest["rules"])
    missing = sorted(set(expected) - {r.computation_id for r in rows_out if r.status == "ok"})
    if missing:
        problems.append(f"bundle silent omission: {missing}")
    return rows_out, problems, loaded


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
