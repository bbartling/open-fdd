"""DataFusion ``fdd.*`` UDFs match DuckDB macros on the edge inputs from nf-app/tests/duckdb-engine.test.mjs."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACK_PG_PATH = ROOT / "sql" / "fdd" / "generated" / "pack-postgres.json"

pytest.importorskip("datafusion")
pytest.importorskip("duckdb")


def _close(a, b) -> bool:
    if a is None or b is None:
        return (a is None) == (b is None)
    if isinstance(a, float) and isinstance(b, float):
        if math.isnan(a) and math.isnan(b):
            return True
        if not math.isfinite(a) or not math.isfinite(b):
            return a == b
        return a == b or abs(a - b) <= 1e-9 + 1e-6 * max(abs(a), abs(b))
    return a == b


def _helper_exprs() -> list[str]:
    roles = [
        "discharge_air_temperature",
        " discharge_air_temperature ",
        "zone_air_relative_humidity",
        "discharge_air_static_pressure",
        "chilled_water_volume_flow_rate",
        "electric_power",
        "electric_energy",
        "chiller_electric_current",
        "zone_air_co2",
        "discharge_air_temperature_setpoint",
        "supply_fan_operating_status",
        "supply_fan_command",
        "occupancy_status",
        "occupied",
        "occupied_mode",
        "operating_mode_status",
        "unknown_role",
        "",
    ]
    units = [
        "°C",
        "degC",
        "Celsius",
        "%",
        "%RH",
        "percent",
        "Pa",
        "pascal",
        "L/s",
        "kW",
        "kWh",
        "A",
        "ppm",
        "count",
        "degF",
        "",
        None,
    ]
    nums = ["1", " 2.5 ", "-3e2", ".5", "1.", "abc", "", "1e400", "Infinity", "-inf", "1,5"]

    def lit(v) -> str:
        if v is None:
            return "NULL"
        return "'" + str(v).replace("'", "''") + "'"

    exprs: list[str] = []
    for r in roles:
        exprs.extend(
            [
                f"fdd.quantity_for_sql_role({lit(r)})",
                f"fdd.is_expected_constant_sql_role({lit(r)})",
                f"fdd.norm_unit({lit(r)})",
            ]
        )
        for u in units:
            exprs.extend(
                [
                    f"fdd.sweep_assessable_sql_role({lit(r)}, {lit(u)})",
                    f"fdd.mask_sweep_val({lit(r)}, {lit(u)}, 21.5)",
                ]
            )
    for n in nums:
        exprs.append(f"fdd.try_double({lit(n)})")
    return exprs


def test_datafusion_fdd_helpers_match_duckdb_macros() -> None:
    import duckdb
    from datafusion import SessionContext

    from open_fdd.parity.datafusion_helpers import register_fdd_helpers

    exprs = _helper_exprs()
    sql = f"SELECT {', '.join(f'{e} AS c{i}' for i, e in enumerate(exprs))}"

    duck = duckdb.connect(":memory:")
    pack = json.loads(PACK_PG_PATH.read_text(encoding="utf-8"))
    duck.execute(pack["duckdb_helpers_sql"])
    duck_row = duck.execute(sql).fetchone()

    ctx = SessionContext()
    register_fdd_helpers(ctx)
    df_row = list(ctx.sql(sql).to_pydict().values())
    df_row = [col[0] for col in df_row]

    for i, expr in enumerate(exprs):
        assert _close(duck_row[i], df_row[i]), f"{expr}: duckdb={duck_row[i]!r} datafusion={df_row[i]!r}"
