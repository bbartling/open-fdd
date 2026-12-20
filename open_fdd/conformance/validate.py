"""Run pilot conformance: engine outputs must match engineering_oracle_v1."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from open_fdd.conformance.bundle import load_manifest, load_oracle, load_reference_dataset, verify_integrity
from open_fdd.parity import run_adapter
from open_fdd.parity.adapters import EngineAdapter
from open_fdd.parity.dataset import Dataset
from open_fdd.parity.policy import _finite

DEFAULT_ABS_TOL = 1e-4
DEFAULT_REL_TOL = 1e-6


def _row_key(row: dict) -> tuple:
    return (row.get("equipment_id", ""), row.get("series_id", ""), row.get("sensor_role", ""))


def _sort_rows(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=_row_key)


def _numeric_close(a: float, b: float, *, abs_tol: float, rel_tol: float) -> bool:
    if not _finite(a) or not _finite(b):
        return a is None and b is None
    return abs(float(a) - float(b)) <= abs_tol + rel_tol * max(abs(float(a)), abs(float(b)), 1.0)


def compare_rule_rows(
    engine_rows: list[dict],
    oracle_rows: list[dict],
    *,
    abs_tol: float = DEFAULT_ABS_TOL,
    rel_tol: float = DEFAULT_REL_TOL,
) -> list[str]:
    """Return human-readable mismatches (empty list = match)."""
    eng = { _row_key(r): r for r in _sort_rows(engine_rows) }
    ora = { _row_key(r): r for r in _sort_rows(oracle_rows) }
    problems: list[str] = []
    if set(eng) != set(ora):
        missing = sorted(set(ora) - set(eng))
        extra = sorted(set(eng) - set(ora))
        if missing:
            problems.append(f"missing rows: {missing[:5]}{'...' if len(missing) > 5 else ''}")
        if extra:
            problems.append(f"unexpected rows: {extra[:5]}{'...' if len(extra) > 5 else ''}")
    for key in sorted(set(eng) & set(ora)):
        er, orow = eng[key], ora[key]
        cols = sorted(set(er) | set(orow))
        for col in cols:
            ev, ov = er.get(col), orow.get(col)
            if ev == ov:
                continue
            if isinstance(ev, (int, float)) or isinstance(ov, (int, float)):
                if ev is None or ov is None:
                    if not (ev is None and ov is None):
                        problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
                    continue
                if not _numeric_close(float(ev), float(ov), abs_tol=abs_tol, rel_tol=rel_tol):
                    problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
            elif ev != ov:
                problems.append(f"{key} {col}: engine {ev!r} vs oracle {ov!r}")
    return problems


EngineFactory = Callable[[], EngineAdapter]


@dataclass
class ValidationReport:
    ok: bool
    engines: dict[str, str] = field(default_factory=dict)
    skipped_engines: dict[str, str] = field(default_factory=dict)
    rule_mismatches: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    integrity_errors: list[str] = field(default_factory=list)
    unexplained_skips: list[str] = field(default_factory=list)

    def summary(self) -> str:
        flag = "OK" if self.ok else "FAIL"
        parts = [f"conformance: engines={len(self.engines)} ok={'yes' if self.ok else 'no'} -> {flag}"]
        if self.skipped_engines:
            parts.append(f"skipped={list(self.skipped_engines)}")
        if self.rule_mismatches:
            parts.append(f"mismatches={sum(len(v) for v in self.rule_mismatches.values())} engine(s)")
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
    require_engines: Iterable[str] | None = None,
) -> ValidationReport:
    from pathlib import Path

    root = Path(bundle_dir) if bundle_dir is not None else None
    integrity = verify_integrity(root)
    if integrity:
        return ValidationReport(ok=False, integrity_errors=integrity)

    manifest = load_manifest(root)
    oracle_doc = _apply_negative_control(load_oracle(root), manifest, active=negative_control)
    ds = load_reference_dataset(root)
    rule_ids = list(computations or manifest["pilot_computations"])
    oracle_rules = oracle_doc["rules"]

    missing_oracle = [r for r in rule_ids if r not in oracle_rules]
    if missing_oracle:
        return ValidationReport(
            ok=False,
            unexplained_skips=[f"oracle missing rules: {missing_oracle}"],
        )

    factories = engine_factories or default_engine_factories()
    wanted = set(require_engines) if require_engines else set(factories)
    report = ValidationReport(ok=True)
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
            probs = compare_rule_rows(rows.get(rid, []), oracle_rules[rid])
            if probs:
                mismatches[rid] = probs
        if mismatches:
            report.ok = False
            report.rule_mismatches[name] = mismatches
            report.engines[name] = "mismatch"
        else:
            report.engines[name] = "match"

    required = set(require_engines or ())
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
