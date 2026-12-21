"""Run pilot conformance: engine outputs must match engineering_oracle_v1."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from open_fdd.conformance.bundle import BUNDLE_DIR, load_manifest, load_oracle, load_reference_dataset, verify_integrity
from open_fdd.conformance.consumer_integration import run_consumer_integration_cases
from open_fdd.conformance.generic_guard import scan_bundle_tree
from open_fdd.conformance.rdf_reference import validate_rdf_reference
from open_fdd.parity import run_adapter
from open_fdd.parity.adapters import EngineAdapter
from open_fdd.parity.dataset import Dataset
from open_fdd.conformance.rows import compare_rule_rows


EngineFactory = Callable[[], EngineAdapter]


@dataclass
class ValidationReport:
    ok: bool
    engines: dict[str, str] = field(default_factory=dict)
    skipped_engines: dict[str, str] = field(default_factory=dict)
    rule_mismatches: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    integrity_errors: list[str] = field(default_factory=list)
    unexplained_skips: list[str] = field(default_factory=list)
    generic_guard_errors: list[str] = field(default_factory=list)
    rdf_errors: list[str] = field(default_factory=list)
    consumer_case_failures: dict[str, list[str]] = field(default_factory=dict)

    def summary(self) -> str:
        flag = "OK" if self.ok else "FAIL"
        parts = [f"conformance: engines={len(self.engines)} ok={'yes' if self.ok else 'no'} -> {flag}"]
        if self.consumer_case_failures:
            parts.append(f"consumer_cases={sum(1 for v in self.consumer_case_failures.values() if v)} failed")
        if self.skipped_engines:
            parts.append(f"skipped={list(self.skipped_engines)}")
        if self.rule_mismatches:
            parts.append(
                f"rule_mismatches={sum(len(v) for v in self.rule_mismatches.values())} "
                f"across {len(self.rule_mismatches)} engine(s)"
            )
        return "; ".join(parts)


def _apply_negative_control(oracle: dict, manifest: dict, *, active: bool) -> dict:
    if not active:
        return oracle
    nc = manifest.get("negative_control") or {}
    rid = nc.get("rule_id")
    eid = nc.get("equipment_id")
    field = nc.get("field")
    wrong = nc.get("wrong_value")
    if not all([rid, eid, field]):
        return oracle
    rules = {k: [dict(r) for r in v] for k, v in oracle["rules"].items()}
    for row in rules.get(rid, []):
        if row.get("equipment_id") == eid:
            row[field] = wrong
    out = dict(oracle)
    out["rules"] = rules
    return out


def validate_bundle(
    *,
    bundle_dir=None,
    engine_factories: dict[str, EngineFactory] | None = None,
    computations: Sequence[str] | None = None,
    negative_control: bool = False,
    engines: Iterable[str] | None = None,
    require_engines: Iterable[str] | None = None,
    include_consumer_cases: bool = True,
    run_rdf_checks: bool = True,
    run_generic_guard: bool = True,
) -> ValidationReport:
    from pathlib import Path

    root = Path(bundle_dir) if bundle_dir is not None else BUNDLE_DIR
    integrity = verify_integrity(root)
    if integrity:
        return ValidationReport(ok=False, integrity_errors=integrity)

    report = ValidationReport(ok=True)
    if run_generic_guard:
        report.generic_guard_errors = scan_bundle_tree(root)
        if report.generic_guard_errors:
            report.ok = False
    if run_rdf_checks:
        report.rdf_errors = validate_rdf_reference(root)
        if report.rdf_errors:
            report.ok = False

    manifest = load_manifest(root)
    oracle_doc = _apply_negative_control(load_oracle(root), manifest, active=negative_control)
    ds = load_reference_dataset(root)
    rule_ids = list(computations or manifest["pilot_computations"])
    oracle_rules = oracle_doc["rules"]

    missing_oracle = [r for r in rule_ids if r not in oracle_rules]
    if missing_oracle:
        report.ok = False
        report.unexplained_skips.append(f"oracle missing rules: {missing_oracle}")
        return report

    if include_consumer_cases:
        report.consumer_case_failures = run_consumer_integration_cases(
            root,
            site_id=manifest["site_id"],
            pilot_ds=ds,
            oracle_rules=oracle_rules,
        )
        if any(report.consumer_case_failures.values()):
            report.ok = False

    factories = engine_factories or default_engine_factories()
    requested = list(engines) if engines is not None else list(factories)
    required = list(require_engines) if require_engines is not None else list(requested)
    wanted = set(requested)
    for name, factory in factories.items():
        if name not in wanted:
            report.skipped_engines[name] = "not requested"
            continue
        try:
            adapter = factory()
        except Exception as exc:  # noqa: BLE001
            report.skipped_engines[name] = f"unavailable: {exc}"
            continue
        try:
            rows = run_adapter(adapter, ds, rule_ids)
        except Exception as exc:  # noqa: BLE001
            report.ok = False
            report.engines[name] = f"error: {exc}"
            continue

        mismatches: dict[str, list[str]] = {}
        for rid in rule_ids:
            engine_rows = rows.get(rid, [])
            if engine_rows is None:
                mismatches[rid] = [f"{rid}: adapter returned null row list"]
                continue
            if not isinstance(engine_rows, list):
                mismatches[rid] = [f"{rid}: adapter rows must be a list, got {type(engine_rows).__name__}"]
                continue
            probs = compare_rule_rows(engine_rows, oracle_rules[rid])
            if probs:
                mismatches[rid] = probs
        if mismatches:
            report.ok = False
            report.rule_mismatches[name] = mismatches
            report.engines[name] = "mismatch"
        else:
            report.engines[name] = "match"

    for eng in required:
        if eng not in report.engines or report.engines[eng] != "match":
            report.ok = False
            if eng in report.skipped_engines:
                report.unexplained_skips.append(f"required engine {eng} skipped: {report.skipped_engines[eng]}")

    if not report.engines and not report.skipped_engines:
        report.ok = False
        report.unexplained_skips.append("no engines ran")

    return report


def default_engine_factories() -> dict[str, EngineFactory]:
    factories: dict[str, EngineFactory] = {}

    def duckdb() -> EngineAdapter:
        from open_fdd.parity.duckdb_adapter import DuckDBAdapter

        return DuckDBAdapter()

    factories["duckdb"] = duckdb

    def datafusion() -> EngineAdapter:
        import importlib.util

        if importlib.util.find_spec("datafusion") is None:
            raise ImportError("datafusion not installed")
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter

        return DataFusionAdapter()

    factories["datafusion"] = datafusion

    return factories
