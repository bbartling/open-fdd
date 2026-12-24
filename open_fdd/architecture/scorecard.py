"""Architecture scorecard evaluation for Open-FDD 5.2.0 (#2118 / #2119)."""
from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field

from open_fdd.architecture.ddl_inventory import (
    ROOT,
    count_create_table_in_tree,
    mirror_bytes_match,
    permanent_tables_in_sql,
    sha256_path,
)

MANIFEST_PATH = ROOT / "open_fdd" / "data" / "architecture_scorecard.json"


def load_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


@dataclass
class ScorecardReport:
    problems: list[str] = field(default_factory=list)
    criteria: dict[int, bool] = field(default_factory=dict)
    inventory: dict[str, object] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.problems and all(self.criteria.values())

    def summary(self) -> str:
        lines = [
            f"permanent_core={self.inventory.get('permanent_core_count')}",
            f"rdf_projection={self.inventory.get('rdf_projection_count')}",
            f"combined={self.inventory.get('combined_permanent_count')}",
        ]
        for cid in sorted(self.criteria):
            mark = "ok" if self.criteria[cid] else "FAIL"
            lines.append(f"criterion_{cid}: {mark}")
        if self.problems:
            lines.append("problems: " + "; ".join(self.problems[:12]))
            if len(self.problems) > 12:
                lines.append(f"... +{len(self.problems) - 12} more")
        return "\n".join(lines)


def _criterion_ok(report: ScorecardReport, cid: int, cond: bool, msg: str) -> None:
    report.criteria[cid] = cond
    if not cond:
        report.problems.append(msg)


def evaluate_scorecard() -> ScorecardReport:
    manifest = load_manifest()
    budgets = manifest["budgets"]
    report = ScorecardReport()

    core_path = ROOT / manifest["canonical_ddl"]["reference_core"]
    rdf_path = ROOT / manifest["canonical_ddl"]["optional_rdf_projection"]
    core_tables = permanent_tables_in_sql(core_path)
    rdf_tables = permanent_tables_in_sql(rdf_path)
    expected_core = [t.lower() for t in manifest["reference_core_tables"]]
    expected_rdf = [t.lower() for t in manifest["rdf_projection_tables"]]

    report.inventory = {
        "permanent_core_tables": core_tables,
        "permanent_core_count": len(core_tables),
        "rdf_projection_tables": rdf_tables,
        "rdf_projection_count": len(rdf_tables),
        "combined_permanent_count": len(core_tables) + len(rdf_tables),
        "core_sql_sha256": sha256_path(core_path),
        "rdf_projection_sql_sha256": sha256_path(rdf_path),
        "scratch_relations": manifest["transient_inventories"]["scratch_relations"]["keys"],
        "shifty_intermediate_prefixes": manifest["transient_inventories"]["shifty_intermediate_prefixes"],
        "host_adapter_views": manifest["transient_inventories"]["host_adapter_views"],
    }

    # Criterion 1: budgets
    c1 = (
        core_tables == sorted(expected_core)
        and rdf_tables == sorted(expected_rdf)
        and len(core_tables) <= budgets["reference_core_permanent_tables_max"]
        and len(rdf_tables) <= budgets["optional_rdf_projection_permanent_tables_max"]
        and len(core_tables) + len(rdf_tables) <= budgets["full_reference_permanent_tables_max"]
    )
    extensions = {name.lower(): entry["ddl"] for name, entry in manifest["optional_extensions"].items()}
    report.inventory["optional_extension_tables"] = sorted(extensions)
    shipped = {
        table
        for path in sorted((ROOT / "open_fdd").rglob("*.sql"))
        for table in permanent_tables_in_sql(path)
        if table.startswith("fdd.")
    }
    unlisted = sorted(shipped - set(core_tables) - set(rdf_tables) - set(extensions))
    c1 = c1 and len(extensions) <= budgets["optional_extension_permanent_tables_max"]
    _criterion_ok(report, 1, c1 and not unlisted, f"permanent DDL inventory or budget cap failed; not in the manifest: {unlisted}")

    # Criterion 2: no per-rule DDL
    rule_ddl = count_create_table_in_tree(ROOT / "sql/fdd/postgres/rules", "*.sql")
    analytic_ddl = count_create_table_in_tree(ROOT / "sql/analytics", "*.sql")
    c2 = not rule_ddl and not analytic_ddl
    _criterion_ok(report, 2, c2, f"CREATE TABLE in authored SQL: {rule_ddl + analytic_ddl}")

    # Criterion 3: single source mirrors
    mirror_problems = mirror_bytes_match(
        manifest["canonical_ddl"]["reference_core"],
        manifest["wheel_mirrors"]["reference_core"],
    ) + mirror_bytes_match(
        manifest["canonical_ddl"]["optional_rdf_projection"],
        manifest["wheel_mirrors"]["optional_rdf_projection"],
    )
    from open_fdd.architecture.ddl_inventory import mirror_file_bytes

    roles_json = ROOT / "roles/openfdd-roles.json"
    wheel_roles = ROOT / "open_fdd/data/openfdd-roles.json"
    if not roles_json.is_file():
        mirror_problems.append("missing canonical roles/openfdd-roles.json")
    elif not wheel_roles.is_file():
        mirror_problems.append("missing wheel mirror open_fdd/data/openfdd-roles.json")
    elif mirror_file_bytes(roles_json) != mirror_file_bytes(wheel_roles, canonical_target=roles_json):
        mirror_problems.append("openfdd-roles.json wheel mirror stale")
    c3 = not mirror_problems
    _criterion_ok(report, 3, c3, "; ".join(mirror_problems) or "canonical schema mirror mismatch")

    # Criterion 4: RDF / SHACL / Shifty remain optional extras
    import importlib.util

    shifty_installed = importlib.util.find_spec("shifty") is not None
    try:
        import open_fdd.rules.runner  # noqa: F401

        c4 = True
    except Exception as exc:  # noqa: BLE001
        c4 = False
        _criterion_ok(report, 4, c4, f"core import requires RDF stack: {exc}")
    else:
        _criterion_ok(report, 4, c4, "open_fdd core import failed")
    report.inventory["shifty_installed"] = shifty_installed

    # Criterion 5: SQL consumer path has zero Open-FDD permanent tables requirement
    contract = ROOT / "open_fdd/data/host_artifact_contract.json"
    c5 = contract.is_file() and budgets["standalone_sql_permanent_openfdd_tables"] == 0
    _criterion_ok(report, 5, c5, "standalone SQL budget must stay at 0 permanent Open-FDD tables")

    # Criterion 6: the wheel ships the Python package only
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    packages = pyproject["tool"]["setuptools"]["packages"]["find"]["include"]
    _criterion_ok(report, 6, packages == ["open_fdd*"], f"the wheel must ship open_fdd only, not {packages}")

    # Criterion 7: an existing historian plugs in through one view
    host = json.loads(contract.read_text(encoding="utf-8")) if contract.is_file() else {}
    storage = host.get("storage_host_boundary", {})
    c7 = any("fdd.input_sample" in item for item in storage.get("host_brings", []))
    _criterion_ok(report, 7, c7, "host_artifact_contract does not name the fdd.input_sample view")

    # Criterion 8: exactly-once SI in core schema
    core_text = core_path.read_text(encoding="utf-8")
    c8 = "si_scale" in core_text and "si_offset" in core_text and "value_si = value * si_scale + si_offset" in core_text
    _criterion_ok(report, 8, c8, "core.sql missing SI conversion contract")

    # Criterion 9: binding precedence in input contract
    ic_path = ROOT / "sql/fdd/input_contract.json"
    ic = json.loads(ic_path.read_text(encoding="utf-8")) if ic_path.is_file() else {}
    c9 = isinstance(ic.get("binding_precedence"), (list, dict)) and len(ic.get("binding_precedence") or []) > 0
    _criterion_ok(report, 9, c9, "input_contract.json missing binding_precedence")

    # Criterion 10: honest eligibility / missing-data semantics in portable DDL + published scorecard
    rdf_text = rdf_path.read_text(encoding="utf-8")
    gate0_schema = ROOT / "open_fdd/rdf_bindings/contract/gate0_schema.json"
    gate0_text = gate0_schema.read_text(encoding="utf-8") if gate0_schema.is_file() else ""
    scorecard_doc = ROOT / "docs/architecture-scorecard.md"
    doc_text = scorecard_doc.read_text(encoding="utf-8") if scorecard_doc.is_file() else ""
    c10 = (
        "subject_id" in rdf_text
        and "binding_subject_map" in rdf_text
        and "NOT_ASSESSED" in doc_text
        and "ELIGIBLE" in doc_text
        and "subject_id" in gate0_text
    )
    _criterion_ok(report, 10, c10, "scorecard doc or rdf_projection missing NOT_ASSESSED semantics")

    # Criterion 11: no parallel JSON building model in portable artifacts
    bma = host.get("building_model_authority", {})
    forbidden = bma.get("forbidden_pilot_additions", [])
    c11 = any("hand-maintained" in str(x).lower() for x in forbidden)
    _criterion_ok(report, 11, c11, "building_model_authority guard missing")

    # Criterion 12: atomic, repeatable install
    install = storage.get("install", {})
    c12 = all(install.get(key) for key in ("idempotent", "atomic", "refuses"))
    _criterion_ok(report, 12, c12, "host_artifact_contract storage install terms incomplete")

    # Criterion 13: no platform code in core (#2073)
    boundary_spec = importlib.util.spec_from_file_location("_core_boundary", ROOT / manifest["core_boundary_check"])
    boundary_check = importlib.util.module_from_spec(boundary_spec)
    boundary_spec.loader.exec_module(boundary_check)
    boundary_problems = boundary_check.repository_problems()
    _criterion_ok(report, 13, not boundary_problems, "; ".join(boundary_problems[:6]))

    return report
