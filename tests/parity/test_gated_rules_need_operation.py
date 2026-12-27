"""A rule gated by run proof never passes on time it did not see the equipment run (every rule that reports ``active_hours``)."""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
pytest.importorskip("pandas")

from open_fdd.parity import Policy, compare, generate  # noqa: E402
from open_fdd.parity.duckdb_adapter import DuckDBAdapter  # noqa: E402
from open_fdd.parity.pandas_ref import reference  # noqa: E402

PACK = json.loads((Path(__file__).resolve().parents[2] / "sql/fdd/generated/pack-postgres.json").read_text(encoding="utf-8"))
GATED = sorted(rule for rule, spec in PACK["rules"].items() if "active_hours" in (spec.get("output_columns") or []))
PROOF = ("operating_status", "supply_fan_operating_status", "supply_fan_command", "supply_fan_speed_command", "pump_operating_status",
         "chilled_water_pump_command", "chiller_operating_status", "compressor_operating_status", "boiler_operating_status")


def _day(case):
    """One unit with every role. ``off``: never runs. ``silent``: runs the second half, every other input stops 90 minutes before.
    ``brief``: runs the last 45 minutes, under the 5 % floor of the GL36 rules. ``live``: runs the second half, all inputs there."""
    ds = generate(0, 1, 1, "basic")
    unit = ds.equipment[0]["equipment_id"]
    rows = [dict(r) for r in ds.history if r["equipment_id"] == unit]
    start = {"off": len(rows), "brief": len(rows) - 10}.get(case, len(rows) // 2)
    for i, row in enumerate(rows):
        for role in PROOF:
            if role in row:
                row[role] = (100.0 if role == "supply_fan_speed_command" else 1.0) * (i >= start)
        if case == "silent" and i >= start - 18:
            row.update({k: None for k, v in row.items() if k not in PROOF and isinstance(v, (int, float)) and not k.startswith("ts")})
    return dataclasses.replace(ds, history=rows, equipment=ds.equipment[:1]), unit


def _engines():
    yield "duckdb", DuckDBAdapter
    try:
        from open_fdd.parity.datafusion_adapter import DataFusionAdapter
    except ImportError:
        return
    yield "datafusion", DataFusionAdapter


@pytest.fixture(scope="module", params=("off", "silent", "brief", "live"))
def day(request):
    ds, unit = _day(request.param)
    ref, sql = reference(ds, GATED), {}
    for name, cls in _engines():
        adapter = cls()
        adapter.load(ds)
        try:
            sql[name] = adapter.run(GATED)
        finally:
            adapter.close()
    return request.param, ds, unit, ref, sql


def test_the_list_holds_every_family():
    assert {"FC1", "FC4", "COIL-PERF", "XS-MIX", "VAV-4", "VAV-6", "FILTER-LOAD", "PID-HUNT-1", "CHW-1", "TRIM-1"} <= set(GATED)
    assert len(GATED) >= 50


@pytest.mark.parametrize("rule", GATED)
def test_no_result_without_operation_seen(day, rule):
    case, _ds, unit, ref, sql = day
    twin = ref[rule][unit]
    for engine, rows in sql.items():
        row = rows[rule][0]
        active = float(row["active_hours"] or 0.0)
        if case in ("off", "silent"):
            assert active == 0.0 and row["fault_hours"] is None and row["fault_pct"] is None, (engine, row)
            assert row.get("assessment") != "assessed", (engine, row)
            assert twin["pandas"] is None, twin
        elif row["fault_hours"] is not None:
            assert active > 0.0, (engine, row)


def test_engines_agree(day):
    case, _ds, _unit, ref, sql = day
    if case in ("off", "silent"):
        for engine, rows in sql.items():
            verdict = compare(rows, ref, Policy.default("basic", stress=True))
            assert verdict.ok, (engine, verdict.to_dict()["proof_mismatches"], verdict.to_dict()["unexpected_rules"])
