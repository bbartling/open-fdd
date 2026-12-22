"""FC1 education notebook copy sourced from canonical rule artifacts."""
from __future__ import annotations

from typing import Callable

import pandas as pd

from open_fdd.notebook.render import _fmt_algo, _placeholder_values, render_sql
from open_fdd.rules.cookbook_catalog import FAN_ON_MIN, fan_on_mask, norm_cmd


def fc1_fan_hi_fraction(tuning: dict) -> float:
    """Match SQL ``fan_for_hi >= 100.0 - EPS_VFD_SPD`` without ``1.0 - eps/100`` float noise."""
    return (100.0 - float(tuning.get("eps_vfd_spd", 13.0))) / 100.0


def vfd_err_fraction(tuning: dict) -> float:
    """Fraction twin of catalog ``eps_vfd_spd`` percent (0–50)."""
    return max(0.0, 1.0 - fc1_fan_hi_fraction(tuning))


def sql_fc1_fan_speed_satisfied(*, speed_percent: float, eps_vfd_percent: float) -> bool:
    """Twin of ``fan_for_hi >= 100.0 - EPS_VFD_SPD`` with SI history columns in percent."""
    return speed_percent >= 100.0 - eps_vfd_percent


def fc1_sql_pack_fault_fires(
    *,
    speed_percent: float,
    tuning: dict,
    poll_seconds: float = 300.0,
    history_rows: int = 24,
) -> bool:
    """Whether shipped FC1 SQL (``render_sql`` + DuckDB pack) records fault_hours for a steady speed window."""
    from datetime import datetime, timedelta, timezone

    duckdb = __import__("duckdb")
    from open_fdd.ontology_audit import shape_maps as sm

    con = duckdb.connect()
    sm.duckdb_install_pack_helpers(con)
    start = datetime(2024, 6, 3, 14, 0, tzinfo=timezone.utc)
    con.execute(
        """
        CREATE TABLE history (
            equipment_id VARCHAR,
            timestamp_utc TIMESTAMPTZ,
            discharge_air_static_pressure DOUBLE,
            discharge_air_static_pressure_setpoint DOUBLE,
            supply_fan_speed_command DOUBLE,
            supply_fan_operating_status DOUBLE,
            operating_status DOUBLE,
            supply_fan_command DOUBLE
        )
        """
    )
    for i in range(history_rows):
        ts = start + timedelta(seconds=poll_seconds * i)
        con.execute(
            "INSERT INTO history VALUES (?, ?, 80.0, 323.0, ?, 1.0, 1.0, 1.0)",
            ["eq", ts, float(speed_percent)],
        )
    sql = render_sql("FC1", tuning, poll_seconds=poll_seconds)
    row = con.execute(sql).fetchone()
    con.close()
    if not row:
        return False
    fault_hours = float(row[1])
    return fault_hours > 0.0


def fc1_notebook_tuning_fractions(tuning: dict) -> tuple[float, float]:
    err = float(tuning["eps_dsp"])
    return err, fc1_fan_hi_fraction(tuning)


def fc1_pandas_params_from_catalog(tuning: dict) -> dict:
    """Parameter dict for :func:`open_fdd.rules.cookbook_catalog.fc1` (percent → fraction)."""
    p = dict(tuning)
    fan_hi = fc1_fan_hi_fraction(tuning)
    p["fan_hi"] = fan_hi
    p["eps_vfd_spd"] = vfd_err_fraction(tuning)
    return p


def fc1_education_sql_display(*, poll_seconds: float = 300.0) -> str:
    """Gated ``raw_fault`` expression with shipped thresholds (no ``{{> }}`` plumbing)."""
    values = _placeholder_values("FC1", None, poll_seconds)
    rr = _fmt_algo(values["REQUIRE_RUN_PROOF"])
    eps_dsp = _fmt_algo(values["EPS_DSP"])
    eps_vfd = _fmt_algo(values["EPS_VFD_SPD"])
    return (
        "-- staged supplies fan_on, mode_stable, and run-proof columns (canonical fc1_duct_static_low.sql)\n"
        "SELECT equipment_id, timestamp_utc,\n"
        "  CAST(CASE\n"
        f"    WHEN {rr} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0\n"
        "    WHEN COALESCE(fan_on, 0) = 0 THEN 0\n"
        "    WHEN COALESCE(mode_stable, 1) = 0 THEN 0\n"
        "    WHEN discharge_air_static_pressure IS NOT NULL\n"
        "     AND discharge_air_static_pressure_setpoint IS NOT NULL\n"
        f"     AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - {eps_dsp}\n"
        f"     AND fan_for_hi >= 100.0 - {eps_vfd}\n"
        "    THEN 1 ELSE 0 END AS INT) AS raw_fault\n"
        "FROM staged\n"
        "-- Pack engines apply confirm_streak and output_gated_cov after raw_fault."
    )


def fc1_notebook_require_run_proof(tuning: dict | None = None, *, poll_seconds: float = 300.0) -> float:
    """Shipped ``REQUIRE_RUN_PROOF`` for FC1 (matches :func:`fc1_education_sql_display`)."""
    values = _placeholder_values("FC1", tuning, poll_seconds)
    return float(values["REQUIRE_RUN_PROOF"])


def fc1_pandas_equation_display() -> str:
    """Core FC1 fault mask (parameter lookup lives in the notebook setup cell)."""
    return (
        "speed = norm_cmd(d['supply_fan_speed_command'])\n"
        "fan = fan_on_mask(d)\n"
        "run_proof_ok = (require_run_proof < 0.5) | (d['operating_status'].fillna(0) > 0.05)\n"
        "raw = (\n"
        "    d['discharge_air_static_pressure'].notna()\n"
        "    & d['discharge_air_static_pressure_setpoint'].notna()\n"
        "    & (d['discharge_air_static_pressure'] < d['discharge_air_static_pressure_setpoint'] - err)\n"
        "    & (fan > FAN_ON_MIN)\n"
        "    & (speed >= fan_hi)\n"
        ")\n"
        "fault = raw.fillna(False) & mode_stable(d) & run_proof_ok"
    )


def evaluate_fc1_displayed_fault(
    d: pd.DataFrame,
    *,
    err: float,
    fan_hi: float,
    mode_stable: Callable[[pd.DataFrame], pd.Series],
    require_run_proof: float = 1.0,
) -> pd.Series:
    """``exec`` the exact pandas snippet string from the education notebook markdown."""
    namespace: dict = {
        "d": d,
        "err": err,
        "fan_hi": fan_hi,
        "require_run_proof": require_run_proof,
        "mode_stable": mode_stable,
        "norm_cmd": norm_cmd,
        "FAN_ON_MIN": FAN_ON_MIN,
        "fan_on_mask": fan_on_mask,
    }
    exec(fc1_pandas_equation_display(), namespace, namespace)  # noqa: S102
    fault = namespace["fault"]
    if not isinstance(fault, pd.Series):
        raise TypeError("displayed snippet must bind a pandas Series named fault")
    return fault


def fc1_education_markdown() -> str:
    sql = fc1_education_sql_display()
    py = fc1_pandas_equation_display()
    return (
        "FC1 gated fault logic (canonical ``base`` CTE thresholds from the tuning catalog):\n\n"
        f"```sql\n{sql}\n```\n\n"
        "Pandas twin core (``err``, ``fan_hi``, ``mode_stable`` from the setup cell):\n\n"
        f"```python\n{py}\n```\n\n"
        "The engines cell applies a brief fan restart so ``mode_stable`` suppresses faults during the holdoff."
    )
