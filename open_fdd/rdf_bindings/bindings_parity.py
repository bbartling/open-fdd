"""Synthetic direct-bindings vs RDF-derived bindings parity (#2119 checkbox 3).

Compares row identity, assessment, and FC1 fault_hours across:
relational catalog bindings, Shifty shape tables, and persisted ``fdd.rdf_*`` projection.
"""
from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from open_fdd.binding.model import load_catalog
from open_fdd.binding.turtle import read_turtle
from open_fdd.ontology_audit import shape_maps as sm
from open_fdd.rdf_bindings import ingest as ing
from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.subject import derive_subject_id

SPIKE_SITE_ID = "generic-site-1"

# Literal relational tuples — not produced by ``read_turtle`` / catalog marker scoring.
_INDEPENDENT_FC1_DIRECT: dict[str, list[tuple[str, str, str | None]]] = {
    "ahu-fc1-full": [
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-full", "discharge_air_static_pressure", "ts-dsp-full"),
        (
            f"{sm.SPIKE_EQUIP_NS}ahu-fc1-full",
            "discharge_air_static_pressure_setpoint",
            "ts-dsp-sp-full",
        ),
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-full", "supply_fan_speed_command", "ts-vfd-full"),
    ],
    "ahu-fc1-sensors-only": [
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-sensors-only", "discharge_air_static_pressure", "ts-dsp-full"),
        (
            f"{sm.SPIKE_EQUIP_NS}ahu-fc1-sensors-only",
            "discharge_air_static_pressure_setpoint",
            "ts-dsp-sp-full",
        ),
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-sensors-only", "supply_fan_speed_command", "ts-vfd-full"),
    ],
    "ahu-fc1-missing": [
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-missing", "discharge_air_static_pressure", None),
        (
            f"{sm.SPIKE_EQUIP_NS}ahu-fc1-missing",
            "discharge_air_static_pressure_setpoint",
            "ts-dsp-sp-miss",
        ),
        (f"{sm.SPIKE_EQUIP_NS}ahu-fc1-missing", "supply_fan_speed_command", "ts-vfd-miss"),
    ],
}

# Other spike Shifty FC1 shape rows persisted alongside the pilot equipment.
_SPIKE_FC1_EXTRA_ROLE_REFS: dict[str, list[tuple[str, str | None]]] = {
    "ahu-collision-east": [
        ("discharge_air_static_pressure", "ts-dsp-collision-east"),
        ("discharge_air_static_pressure_setpoint", None),
        ("supply_fan_speed_command", None),
    ],
    "ahu-collision-west": [
        ("discharge_air_static_pressure", "ts-dsp-collision-west"),
        ("discharge_air_static_pressure_setpoint", None),
        ("supply_fan_speed_command", None),
    ],
    "ahu-fc3-dup-oat": [
        ("discharge_air_static_pressure", None),
        ("discharge_air_static_pressure_setpoint", None),
        ("supply_fan_speed_command", None),
    ],
    "ahu-fc3-full": [
        ("discharge_air_static_pressure", None),
        ("discharge_air_static_pressure_setpoint", None),
        ("supply_fan_speed_command", None),
    ],
}

CASE_IDS: tuple[str, ...] = (
    "BP-01-fc1-fault-assessed",
    "BP-02-fc1-measured-zero-healthy",
    "BP-03-fc1-missing-required",
    "BP-04-fc1-absent-proof",
    "BP-05-fc3-ambiguous-bindings",
    "BP-06-fc1-no-eligible-intervals",
    "BP-07-fc1-partial-coverage",
    "BP-08-sv-absent-proof-pilot",
)


@dataclass(frozen=True)
class BindingIdentityRow:
    site_id: str
    equipment_uri: str
    computation_id: str
    role: str
    subject_id: str
    external_ref_id: str | None
    target_si_unit: str | None

    def key(self) -> tuple[str, str, str, str, str]:
        return (
            self.site_id,
            self.equipment_uri,
            self.computation_id,
            self.role,
            self.subject_id,
        )


@dataclass(frozen=True)
class Fc1ParityOutcome:
    path: str
    equipment_uri: str
    assessment: str
    fault_hours: float | None
    reason_code: str | None = None
    bindings: tuple[BindingIdentityRow, ...] = ()
    site_fc1_inventory: tuple[BindingIdentityRow, ...] = ()

    def forbid_healthy_zero_when_unassessed(self) -> None:
        if self.assessment != "ASSESSED" and self.fault_hours == 0.0:
            raise AssertionError(
                f"{self.path}: missing or blocked input must not surface as fault_hours=0 "
                f"(got assessment={self.assessment!r})"
            )


@dataclass(frozen=True)
class BindingsParityExpected:
    assessment: str
    fault_hours: float | None = None
    reason_substring: str | None = None
    compare_engines: bool = True
    independent_oracle: bool = False
    fault_hours_tol: float = 0.05


def _catalog_fc1_bindings(equip_local: str) -> list[tuple[str, str, str | None]]:
    model_path, _ = sm.spike_data_paths()
    model = read_turtle(model_path)
    cat = sm.catalog_rule_bindings(model, "FC1")
    if equip_local not in cat:
        return []
    focus = sm.equip_focus_iri(equip_local)
    return sm.binding_rows_from_map({focus: cat[equip_local]}, by_focus_iri=True)


def _direct_fc1_bindings(case_id: str, equip_local: str) -> list[tuple[str, str, str | None]]:
    """Relational bindings specified independently of the Turtle catalog scorer."""
    del case_id
    try:
        return list(_INDEPENDENT_FC1_DIRECT[equip_local])
    except KeyError as exc:
        raise KeyError(f"no independent direct FC1 fixture for {equip_local!r}") from exc


def _optional_catalog_aligns_with_independent(equip_local: str) -> None:
    """Guard that spike Turtle still matches the independent direct pilot (optional path)."""
    if equip_local == "ahu-fc1-missing":
        return
    independent = sorted(_INDEPENDENT_FC1_DIRECT[equip_local])
    catalog = sorted(_catalog_fc1_bindings(equip_local))
    assert catalog == independent, (equip_local, catalog, independent)


def _fc1_history_load_kwargs(case_id: str) -> dict[str, Any]:
    if case_id == "BP-04-fc1-absent-proof":
        return {
            "omit_run_proof_defaults": (
                "supply_fan_operating_status",
                "supply_fan_command",
                "operating_status",
            ),
            "constants": {},
        }
    return {}


def _series_factory(kind: str) -> Mapping[str, Sequence[tuple[datetime, float]]]:
    if kind == "fc1_fault":
        return sm.spike_fc1_point_series(fault=True)
    if kind == "fc1_healthy_zero":
        return sm.spike_fc1_point_series(fault=False)
    if kind == "empty":
        return {}
    if kind == "fc1_partial":
        full = sm.spike_fc1_point_series(fault=True)
        out: dict[str, list[tuple[datetime, float]]] = {}
        for ts_id, samples in full.items():
            out[ts_id] = list(samples[:2])
        return out
    if kind == "fc1_fan_off":
        series = sm.spike_fc1_point_series(fault=True)
        start = datetime(2024, 6, 3, 14, 0, tzinfo=timezone.utc)
        fan: list[tuple[datetime, float]] = []
        for i in range(24):
            fan.append((start + timedelta(minutes=5 * i), 0.0))
        series["ts-fan-status-full"] = fan
        series.setdefault("ts-fan-cmd-full", fan)
        return series
    raise KeyError(kind)


def expected_for_case(case_id: str) -> BindingsParityExpected:
    table: dict[str, BindingsParityExpected] = {
        "BP-01-fc1-fault-assessed": BindingsParityExpected(
            "ASSESSED", independent_oracle=True
        ),
        "BP-02-fc1-measured-zero-healthy": BindingsParityExpected("ASSESSED", 0.0),
        "BP-03-fc1-missing-required": BindingsParityExpected(
            "NOT_ASSESSED", None, compare_engines=False
        ),
        "BP-04-fc1-absent-proof": BindingsParityExpected(
            "NOT_ASSESSED", None, compare_engines=False
        ),
        "BP-05-fc3-ambiguous-bindings": BindingsParityExpected(
            "NOT_ASSESSED", None, reason_substring="AMBIGUOUS", compare_engines=False
        ),
        "BP-06-fc1-no-eligible-intervals": BindingsParityExpected("NOT_ASSESSED", None),
        "BP-07-fc1-partial-coverage": BindingsParityExpected(
            "ASSESSED", independent_oracle=True
        ),
        "BP-08-sv-absent-proof-pilot": BindingsParityExpected(
            "NOT_ASSESSED", None, reason_substring="MISSING_RUN_PROOF", compare_engines=False
        ),
    }
    return table[case_id]


def _binding_row_from_role_ref(
    site_id: str,
    equipment_uri: str,
    role: str,
    external_ref_id: str | None,
    *,
    computation_id: str = "FC1",
) -> BindingIdentityRow:
    return BindingIdentityRow(
        site_id=site_id,
        equipment_uri=equipment_uri,
        computation_id=computation_id,
        role=role,
        subject_id=derive_subject_id(site_id, external_ref_id) if external_ref_id else "",
        external_ref_id=external_ref_id,
        target_si_unit=ing.target_si_unit(role),
    )


def _spike_fc1_role_refs_by_equip_local() -> dict[str, list[tuple[str, str | None]]]:
    out: dict[str, list[tuple[str, str | None]]] = {}
    for local, tuples in _INDEPENDENT_FC1_DIRECT.items():
        out[local] = [(role, ext) for _equip, role, ext in tuples]
    for local, role_refs in _SPIKE_FC1_EXTRA_ROLE_REFS.items():
        out[local] = list(role_refs)
    return out


def expected_spike_fc1_site_inventory(site_id: str) -> tuple[BindingIdentityRow, ...]:
    """Allowlisted FC1 bindings for the spike Turtle fixture after a full Shifty upsert."""
    rows: list[BindingIdentityRow] = []
    by_local = _spike_fc1_role_refs_by_equip_local()
    for local in sorted(by_local):
        equip = sm.equip_focus_iri(local)
        for role, ext in by_local[local]:
            rows.append(_binding_row_from_role_ref(site_id, equip, role, ext))
    return tuple(sorted(rows, key=lambda r: (r.equipment_uri, r.role, r.subject_id)))


def _binding_rows_from_sql(
    rows: Sequence[Sequence[Any]],
) -> tuple[BindingIdentityRow, ...]:
    return tuple(
        BindingIdentityRow(
            site_id=str(r[0]),
            equipment_uri=str(r[1]),
            computation_id=str(r[2]),
            role=str(r[3]),
            subject_id=str(r[4] or ""),
            external_ref_id=r[5],
            target_si_unit=r[6],
        )
        for r in rows
    )


def assert_spike_fc1_site_binding_inventory(
    *,
    site_id: str,
    persisted: Sequence[BindingIdentityRow],
    allowed: Sequence[BindingIdentityRow] | None = None,
) -> None:
    """Reject foreign-site or unexpected equipment rows in the persisted FC1 inventory."""
    allowed = allowed if allowed is not None else expected_spike_fc1_site_inventory(site_id)

    def sig(row: BindingIdentityRow) -> tuple[Any, ...]:
        return (
            row.site_id,
            row.equipment_uri,
            row.computation_id,
            row.role,
            row.subject_id,
            row.external_ref_id,
            row.target_si_unit,
        )

    foreign_site = [r for r in persisted if r.site_id != site_id]
    assert not foreign_site, ("unexpected foreign-site FC1 rows", foreign_site)
    actual = {sig(r): r for r in persisted}
    allow = {sig(r): r for r in allowed}
    extra = sorted(set(actual) - set(allow))
    assert not extra, ("unexpected persisted FC1 binding rows", extra)
    missing = sorted(set(allow) - set(actual))
    assert not missing, ("missing expected fixture FC1 binding rows", missing)


def _binding_rows_from_tuples(
    tuples: Sequence[tuple[str, str, str | None]],
    *,
    site_id: str,
    computation_id: str,
) -> tuple[BindingIdentityRow, ...]:
    rows: list[BindingIdentityRow] = []
    for equip_uri, role, ext in tuples:
        rows.append(
            BindingIdentityRow(
                site_id=site_id,
                equipment_uri=equip_uri,
                computation_id=computation_id,
                role=role,
                subject_id="",
                external_ref_id=ext,
                target_si_unit=None,
            )
        )
    return tuple(sorted(rows, key=lambda r: r.key()))


def _bindings_from_ingest_tables(
    tables: ing.IngestTables,
    *,
    computation_id: str,
    equipment_uri: str,
) -> tuple[BindingIdentityRow, ...]:
    site = tables.equipment[0]["site_id"] if tables.equipment else ing.load_pilot_manifest().default_site_id
    rows: list[BindingIdentityRow] = []
    for row in tables.point_bindings:
        if row["computation_id"] != computation_id or row["equipment_uri"] != equipment_uri:
            continue
        rows.append(
            BindingIdentityRow(
                site_id=row["site_id"],
                equipment_uri=row["equipment_uri"],
                computation_id=row["computation_id"],
                role=row["role"],
                subject_id=str(row.get("subject_id") or ""),
                external_ref_id=row.get("external_ref_id"),
                target_si_unit=row.get("target_si_unit"),
            )
        )
    return tuple(sorted(rows, key=lambda r: r.key()))


def _fc1_sql_outcome(
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_uri: str,
    path: str,
    load_kwargs: Mapping[str, Any] | None = None,
) -> Fc1ParityOutcome:
    duckdb = __import__("duckdb")
    load_kwargs = dict(load_kwargs or {})
    omit = load_kwargs.pop("omit_run_proof_defaults", ())
    constants = load_kwargs.pop("constants", None)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    if any(ext is None for _, role, ext in bindings if role in required):
        return Fc1ParityOutcome(path, equipment_uri, "NOT_ASSESSED", None)
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_load_history_from_bindings(
        con,
        bindings,
        series,
        omit_run_proof_defaults=omit,
        constants=constants,
    )
    hours = sm.duckdb_fc1_fault_hours(con).get(equipment_uri)
    con.close()
    if hours is None:
        return Fc1ParityOutcome(path, equipment_uri, "NOT_ASSESSED", None, bindings=())
    return Fc1ParityOutcome(path, equipment_uri, "ASSESSED", float(hours), bindings=())


def _independent_oracle_fc1_fault_hours(
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_uri: str,
    load_kwargs: Mapping[str, Any] | None = None,
) -> float | None:
    """Pandas FC1 twin on a wide frame built without ``duckdb_load_history_from_bindings``."""
    import pandas as pd

    from open_fdd.rules.cookbook_catalog import RULES
    from open_fdd.rules.runner import run_cookbook_rule

    load_kwargs = dict(load_kwargs or {})
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    if any(ext is None for _, role, ext in bindings if role in required):
        return None
    role_to_ts = {
        role: ts_id
        for equip, role, ts_id in bindings
        if equip == equipment_uri and ts_id
    }
    const = dict(sm.FC1_RUN_PROOF_DEFAULTS)
    for key in load_kwargs.get("omit_run_proof_defaults", ()):
        const.pop(key, None)
    if load_kwargs.get("constants") is not None:
        const.update(load_kwargs["constants"])
    timestamps: list[datetime] = sorted(
        {
            ts
            for ts_id in role_to_ts.values()
            for ts, _ in series.get(ts_id, ())
        }
    )
    if not timestamps:
        return None
    rows: list[dict[str, Any]] = []
    for ts in timestamps:
        row: dict[str, Any] = {}
        for role in sm.FC1_HISTORY_ROLES:
            if role in const:
                row[role] = const[role]
            elif role in role_to_ts:
                ts_id = role_to_ts[role]
                row[role] = next((float(v) for t, v in series[ts_id] if t == ts), pd.NA)
            else:
                row[role] = pd.NA
        rows.append(row)
    frame = pd.DataFrame(rows, index=pd.DatetimeIndex(timestamps))
    cook = next(r for r in RULES if r.id == "FC1")
    result = run_cookbook_rule(
        cook,
        frame,
        equipment_id=equipment_uri,
        equipment_kind="ahu",
        poll_seconds=300.0,
        require_operational_gates=False,
        skip_weather_merge=True,
    )
    return None if result.fault_hours is None else float(result.fault_hours)


def _fc1_pandas_outcome(
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_uri: str,
    path: str,
) -> Fc1ParityOutcome:
    from open_fdd.architecture.independent_consumer import path_b_pandas

    res = path_b_pandas(series, list(bindings), equipment_id=equipment_uri)
    if res.fault_hours is None:
        return Fc1ParityOutcome(path, equipment_uri, "NOT_ASSESSED", None)
    return Fc1ParityOutcome(path, equipment_uri, "ASSESSED", float(res.fault_hours))


def _fc1_datafusion_outcome(
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    bindings: Sequence[tuple[str, str, str | None]],
    *,
    equipment_uri: str,
    path: str,
) -> Fc1ParityOutcome:
    from open_fdd.architecture.independent_consumer import path_d_datafusion

    res = path_d_datafusion(series, list(bindings), equipment_id=equipment_uri)
    if res.fault_hours is None:
        return Fc1ParityOutcome(path, equipment_uri, "NOT_ASSESSED", None)
    return Fc1ParityOutcome(path, equipment_uri, "ASSESSED", float(res.fault_hours))


def _case_workdir(tmp_dir: Path, label: str) -> Path:
    work = tmp_dir / label.replace("/", "_")
    work.mkdir(parents=True, exist_ok=True)
    return work


def _fc1_rdf_projection_outcome(
    tmp_dir: Path,
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    *,
    equipment_uri: str,
    site_id: str = "generic-site-1",
) -> Fc1ParityOutcome:
    from open_fdd.architecture.gate0_adapter import apply_persistent_ddl, fc1_from_projection, upsert_gate0_from_shifty

    model_path, shapes_path = sm.spike_data_paths()
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    work = _case_workdir(tmp_dir, "rdf-proj")
    shy_path = sm.refresh_result_database(model_path, shapes_path, work / "shy-rdf.sqlite")
    shy_conn = sqlite3.connect(shy_path)
    duckdb = __import__("duckdb")
    con = duckdb.connect()
    try:
        apply_persistent_ddl(con)
        upsert_gate0_from_shifty(
            con,
            shy_conn=shy_conn,
            shape_table=sm.RULE_SHAPE_TABLE["FC1"],
            rule_id="FC1",
            site_id=site_id,
            required_roles=required,
            ts_map=sm.point_timeseries_map(model_path),
            model_path=model_path,
            shapes_path=shapes_path,
            shape_local_name="Fc1Shape",
        )
        select_bindings = """
            SELECT site_id, equipment_uri, computation_id, role, subject_id, external_ref_id, target_si_unit
            FROM fdd.rdf_point_bindings
        """
        proj_bindings = con.execute(
            f"{select_bindings} WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1'"
            " ORDER BY role, subject_id",
            [site_id, equipment_uri],
        ).fetchall()
        binding_rows = _binding_rows_from_sql(proj_bindings)
        site_inventory = _binding_rows_from_sql(
            con.execute(
                f"{select_bindings} WHERE site_id = ? AND computation_id = 'FC1'"
                " ORDER BY equipment_uri, role, subject_id",
                [site_id],
            ).fetchall()
        )
        assessment = fc1_from_projection(
            con,
            site_id=site_id,
            equipment_uri=equipment_uri,
            computation_id="FC1",
            required_roles=required,
            series=series,
        )
        status = con.execute(
            """
            SELECT assessment_status, reason_code FROM fdd.rdf_validation_status
            WHERE site_id = ? AND equipment_uri = ? AND computation_id = 'FC1' AND subject_id = ''
            """,
            [site_id, equipment_uri],
        ).fetchone()
        reason = str(status[1]) if status and status[1] else None
        assess = str(assessment.get("assessment", "NOT_ASSESSED"))
        fh = assessment.get("fault_hours")
        if fh is not None:
            fh = float(fh)
        return Fc1ParityOutcome(
            "rdf_projection",
            equipment_uri,
            assess,
            fh,
            reason_code=reason,
            bindings=binding_rows,
            site_fc1_inventory=site_inventory,
        )
    finally:
        shy_conn.close()
        con.close()


def _shifty_fc1_assessment_row(
    tmp_dir: Path,
    series: Mapping[str, Sequence[tuple[datetime, float]]],
    *,
    equipment_uri: str,
) -> Fc1ParityOutcome:
    duckdb = __import__("duckdb")
    model_path, shapes_path = sm.spike_data_paths()
    work = _case_workdir(tmp_dir, "shifty-assess")
    db_path = sm.refresh_result_database(model_path, shapes_path, work / "shy.sqlite")
    ts_map = sm.point_timeseries_map(model_path)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])
    table = sm.RULE_SHAPE_TABLE["FC1"]
    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    sm.duckdb_attach_sqlite_readonly(con, db_path)
    rows = sm.duckdb_fc1_shifty_assessment(con, table, required, ts_map, series)
    con.close()
    row = next((r for r in rows if r["equipment_id"] == equipment_uri), None)
    if row is None:
        return Fc1ParityOutcome("rdf_shifty", equipment_uri, "NOT_ASSESSED", None)
    fh = row.get("fault_hours")
    return Fc1ParityOutcome(
        "rdf_shifty",
        equipment_uri,
        str(row["assessment"]),
        None if fh is None else float(fh),
    )


def _assert_expected(
    out: Fc1ParityOutcome,
    expected: BindingsParityExpected,
    *,
    oracle_fault_hours: float | None = None,
) -> None:
    out.forbid_healthy_zero_when_unassessed()
    assert out.assessment == expected.assessment, (out.path, out.fault_hours)
    target = oracle_fault_hours if oracle_fault_hours is not None else expected.fault_hours
    if expected.reason_substring:
        assert out.reason_code and expected.reason_substring in out.reason_code, out.reason_code
    if expected.assessment == "NOT_ASSESSED":
        assert out.fault_hours is None, out
        return
    if target is None:
        assert out.fault_hours is None, out
        return
    assert out.fault_hours is not None and math.isfinite(float(out.fault_hours)), out
    tol = expected.fault_hours_tol
    assert abs(float(out.fault_hours) - float(target)) <= tol, (
        f"{out.path}: fault_hours {out.fault_hours} vs expected {target}"
    )


def _assert_engine_agreement(
    sql_h: float | None,
    pandas_h: float | None,
    df_h: float | None,
    *,
    tol: float = 0.05,
) -> None:
    if sql_h is None:
        assert pandas_h is None and df_h is None
        return
    assert pandas_h is not None and df_h is not None
    assert abs(float(sql_h) - float(pandas_h)) <= tol
    assert abs(float(sql_h) - float(df_h)) <= tol


def assert_assessed_fc1_projection_bindings(
    *,
    site_id: str,
    equipment_uri: str,
    direct_bindings: Sequence[tuple[str, str, str | None]],
    projection_rows: Sequence[BindingIdentityRow],
    required_roles: Sequence[str],
    computation_id: str = "FC1",
    full_site_fc1_inventory: Sequence[BindingIdentityRow] | None = None,
) -> None:
    """Exact required-row identity for assessed FC1 (fails if projection is empty or corrupted)."""
    if full_site_fc1_inventory is not None:
        assert_spike_fc1_site_binding_inventory(
            site_id=site_id,
            persisted=full_site_fc1_inventory,
        )
    direct_map = {
        role: (equip, ext)
        for equip, role, ext in direct_bindings
        if equip == equipment_uri
    }
    scoped = [
        r
        for r in projection_rows
        if r.site_id == site_id
        and r.equipment_uri == equipment_uri
        and r.computation_id == computation_id
    ]
    if not scoped:
        raise AssertionError(
            f"assessed FC1 projection has no binding rows for {equipment_uri!r} at site {site_id!r}"
        )

    role_counts: dict[str, int] = {}
    for r in scoped:
        role_counts[r.role] = role_counts.get(r.role, 0) + 1
    extra_roles = sorted(set(role_counts) - set(required_roles))
    assert not extra_roles, ("extra projection roles", extra_roles)
    dup_roles = sorted(role for role, n in role_counts.items() if n > 1)
    assert not dup_roles, ("duplicate projection rows per role", dup_roles)
    missing_roles = sorted(role for role in required_roles if role_counts.get(role, 0) != 1)
    assert not missing_roles, ("missing or ambiguous required roles", missing_roles, scoped)

    by_role = {r.role: r for r in scoped}
    for role in required_roles:
        row = by_role[role]
        equip, direct_ext = direct_map[role]
        assert row.equipment_uri == equip, (role, row.equipment_uri, equip)
        assert row.external_ref_id == direct_ext, (role, row.external_ref_id, direct_ext)
        expected_unit = ing.target_si_unit(role)
        assert row.target_si_unit == expected_unit, (role, row.target_si_unit, expected_unit)
        if direct_ext is not None:
            expected_subject = derive_subject_id(site_id, direct_ext)
            assert row.subject_id == expected_subject, (role, row.subject_id, expected_subject)
        else:
            assert row.external_ref_id is None, (role, row.external_ref_id)


def compare_direct_vs_rdf_binding_ext_ids(
    direct: Sequence[tuple[str, str, str | None]],
    rdf_rows: Sequence[BindingIdentityRow],
    *,
    roles: Sequence[str],
    site_id: str,
    equipment_uri: str,
) -> None:
    """Backward-compatible wrapper — prefer :func:`assert_assessed_fc1_projection_bindings`."""
    assert_assessed_fc1_projection_bindings(
        site_id=site_id,
        equipment_uri=equipment_uri,
        direct_bindings=direct,
        projection_rows=rdf_rows,
        required_roles=roles,
    )


def run_fc1_bindings_parity_case(case_id: str, tmp_dir: Path) -> dict[str, Any]:
    """Run one FC1 case; return summary dict for tests and CI logs."""
    expected = expected_for_case(case_id)
    equip_by_case = {
        "BP-01-fc1-fault-assessed": "ahu-fc1-full",
        "BP-02-fc1-measured-zero-healthy": "ahu-fc1-full",
        "BP-03-fc1-missing-required": "ahu-fc1-missing",
        "BP-04-fc1-absent-proof": "ahu-fc1-sensors-only",
        "BP-06-fc1-no-eligible-intervals": "ahu-fc1-full",
        "BP-07-fc1-partial-coverage": "ahu-fc1-full",
    }
    series_kind = {
        "BP-01-fc1-fault-assessed": "fc1_fault",
        "BP-02-fc1-measured-zero-healthy": "fc1_healthy_zero",
        "BP-03-fc1-missing-required": "fc1_fault",
        "BP-04-fc1-absent-proof": "fc1_fault",
        "BP-06-fc1-no-eligible-intervals": "empty",
        "BP-07-fc1-partial-coverage": "fc1_partial",
    }
    equip_local = equip_by_case[case_id]
    equipment_uri = sm.equip_focus_iri(equip_local)
    series = _series_factory(series_kind[case_id])
    bindings = _direct_fc1_bindings(case_id, equip_local)
    _optional_catalog_aligns_with_independent(equip_local)
    load_kwargs = _fc1_history_load_kwargs(case_id)
    rule = next(r for r in load_catalog()["rules"] if r["id"] == "FC1")
    required = list(rule.get("required_roles") or [])

    sql_out = _fc1_sql_outcome(
        series,
        bindings,
        equipment_uri=equipment_uri,
        path="direct_sql",
        load_kwargs=load_kwargs,
    )
    work = _case_workdir(tmp_dir, case_id)
    rdf_out = _fc1_rdf_projection_outcome(
        work, series, equipment_uri=equipment_uri, site_id=SPIKE_SITE_ID
    )
    shifty_out = _shifty_fc1_assessment_row(work, series, equipment_uri=equipment_uri)

    oracle_h = (
        _independent_oracle_fc1_fault_hours(
            series, bindings, equipment_uri=equipment_uri, load_kwargs=load_kwargs
        )
        if expected.independent_oracle
        else None
    )
    if expected.independent_oracle:
        assert oracle_h is not None, "independent oracle could not assess fixture"
    _assert_expected(sql_out, expected, oracle_fault_hours=oracle_h)
    _assert_expected(rdf_out, expected, oracle_fault_hours=oracle_h)
    _assert_expected(shifty_out, expected, oracle_fault_hours=oracle_h)

    if expected.assessment == "ASSESSED":
        assert_assessed_fc1_projection_bindings(
            site_id=SPIKE_SITE_ID,
            equipment_uri=equipment_uri,
            direct_bindings=bindings,
            projection_rows=rdf_out.bindings,
            required_roles=required,
            full_site_fc1_inventory=rdf_out.site_fc1_inventory,
        )

    if case_id == "BP-07-fc1-partial-coverage" and sql_out.fault_hours is not None:
        full_series = _series_factory("fc1_fault")
        full_bindings = _direct_fc1_bindings("BP-01-fc1-fault-assessed", "ahu-fc1-full")
        full_out = _fc1_sql_outcome(
            full_series, full_bindings, equipment_uri=equipment_uri, path="direct_sql_full"
        )
        assert full_out.fault_hours is not None and sql_out.fault_hours < full_out.fault_hours

    tol = expected.fault_hours_tol
    if expected.compare_engines and expected.assessment == "ASSESSED":
        py_out = _fc1_pandas_outcome(series, bindings, equipment_uri=equipment_uri, path="pandas")
        df_out = _fc1_datafusion_outcome(series, bindings, equipment_uri=equipment_uri, path="datafusion")
        _assert_expected(py_out, expected, oracle_fault_hours=oracle_h)
        _assert_expected(df_out, expected, oracle_fault_hours=oracle_h)
        _assert_engine_agreement(sql_out.fault_hours, py_out.fault_hours, df_out.fault_hours, tol=tol)
        if sql_out.fault_hours is not None and shifty_out.fault_hours is not None:
            assert abs(float(shifty_out.fault_hours) - float(sql_out.fault_hours)) <= tol
        if rdf_out.fault_hours is not None and sql_out.fault_hours is not None:
            assert abs(float(rdf_out.fault_hours) - float(sql_out.fault_hours)) <= tol

    return {
        "case_id": case_id,
        "equipment_uri": equipment_uri,
        "expected_assessment": expected.assessment,
        "direct_sql_fault_hours": sql_out.fault_hours,
        "rdf_projection_fault_hours": rdf_out.fault_hours,
        "rdf_shifty_fault_hours": shifty_out.fault_hours,
    }


def run_fc3_ambiguous_case(tmp_dir: Path) -> dict[str, Any]:
    """FC3 dup-OAT: catalog may score one point; Shifty blocks ambiguous binding."""
    case_id = "BP-05-fc3-ambiguous-bindings"
    expected = expected_for_case(case_id)
    equip_local = "ahu-fc3-dup-oat"
    equipment_uri = sm.equip_focus_iri(equip_local)
    model_path, shapes_path = sm.spike_data_paths()
    model = read_turtle(model_path)
    catalog = sm.catalog_rule_bindings(model, "FC3")
    direct = sm.binding_rows_from_map(
        {equipment_uri: catalog.get(equip_local, {})}, by_focus_iri=True
    )
    duckdb = __import__("duckdb")
    work = _case_workdir(tmp_dir, case_id)
    db_path = sm.refresh_result_database(model_path, shapes_path, work / "fc3-shy.sqlite")
    conn = sqlite3.connect(db_path)
    table = sm.RULE_SHAPE_TABLE["FC3"]
    conforms = sm.conforms_by_focus(conn, table).get(equipment_uri, False)
    conn.close()
    assert conforms is False

    tables, _, shy_conn = ing.run_pilot_ingest(_case_workdir(tmp_dir, "pilot-ingest"))
    shy_conn.close()
    status = next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == equipment_uri and r["computation_id"] == "FC3"
    )
    ingest_bindings = _bindings_from_ingest_tables(tables, computation_id="FC3", equipment_uri=equipment_uri)
    direct_rows = _binding_rows_from_tuples(
        direct, site_id=tables.equipment[0]["site_id"], computation_id="FC3"
    )
    assert status["assessment_status"] == rc.ASSESSMENT_NOT_ASSESSED
    assert status["reason_code"] == rc.AMBIGUOUS_ROLE_BINDING
    _assert_expected(
        Fc1ParityOutcome("pilot_ingest", equipment_uri, "NOT_ASSESSED", None, reason_code=status["reason_code"]),
        expected,
    )
    if direct_rows and ingest_bindings:
        assert {r.external_ref_id for r in direct_rows if r.external_ref_id} != {
            r.external_ref_id for r in ingest_bindings if r.external_ref_id
        }, "ambiguous ingest must not mirror ambiguous catalog historian pick"
    return {"case_id": case_id, "reason_code": status["reason_code"], "conforms": status["conforms"]}


def run_sv_absent_proof_pilot_case(tmp_dir: Path) -> dict[str, Any]:
    case_id = "BP-08-sv-absent-proof-pilot"
    expected = expected_for_case(case_id)
    equipment_uri = sm.equip_focus_iri("ahu-sv-solo")
    tables, _, shy_conn = ing.run_pilot_ingest(_case_workdir(tmp_dir, "sv-pilot"))
    shy_conn.close()
    status = next(
        r
        for r in tables.validation_status
        if r["equipment_uri"] == equipment_uri and r["computation_id"] == "SV-RANGE"
    )
    eligible = ing.eligible_bindings_for_rule(tables, "SV-RANGE")
    assert not [r for r in eligible if r["equipment_uri"] == equipment_uri]
    assert status["assessment_status"] == rc.ASSESSMENT_NOT_ASSESSED
    _assert_expected(
        Fc1ParityOutcome(
            "pilot_ingest",
            equipment_uri,
            status["assessment_status"],
            None,
            reason_code=status.get("reason_code"),
        ),
        expected,
    )
    return {
        "case_id": case_id,
        "reason_code": status.get("reason_code"),
        "eligible_sensor_rows": len(eligible),
    }


def run_all_bindings_parity_cases(tmp_dir: Path) -> dict[str, dict[str, Any]]:
    """Execute the full synthetic catalog (serial)."""
    results: dict[str, dict[str, Any]] = {}
    for case_id in CASE_IDS:
        if case_id == "BP-05-fc3-ambiguous-bindings":
            results[case_id] = run_fc3_ambiguous_case(tmp_dir)
        elif case_id == "BP-08-sv-absent-proof-pilot":
            results[case_id] = run_sv_absent_proof_pilot_case(tmp_dir)
        else:
            results[case_id] = run_fc1_bindings_parity_case(case_id, tmp_dir)
    return results


def inventory_json() -> str:
    """Machine-readable case list for CI logs."""
    doc = {
        "case_ids": list(CASE_IDS),
        "expected": {cid: expected_for_case(cid).__dict__ for cid in CASE_IDS},
    }
    return json.dumps(doc, indent=2, sort_keys=True)
