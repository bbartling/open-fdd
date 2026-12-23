"""Adapter-only SQL preparation for DataFusion (pack bytes unchanged)."""
from __future__ import annotations

from pathlib import Path

from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion

ROOT = Path(__file__).resolve().parents[2]


def test_parenthesize_is_not_distinct_from_chains() -> None:
    raw = (
        "ON m.sensor_role IS NOT DISTINCT FROM s.sensor_role "
        "AND m.unit IS NOT DISTINCT FROM s.unit"
    )
    out = prepare_rule_sql_for_datafusion(raw)
    assert out == (
        "ON (m.sensor_role IS NOT DISTINCT FROM s.sensor_role) "
        "AND (m.unit IS NOT DISTINCT FROM s.unit)"
    )


def test_rp_scalar_subquery_uses_max() -> None:
    raw = "COALESCE((SELECT rpx.no_run_proof FROM rp rpx WHERE rpx.equipment_id = ss.equipment_id), 1)"
    out = prepare_rule_sql_for_datafusion(raw)
    assert "MAX(rpx.no_run_proof)" in out


def test_pyproject_declares_at_most_one_datafusion_extra() -> None:
    """Guard against duplicate ``[project.optional-dependencies].datafusion`` tables (parallel-merge clobber)."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert text.count("\ndatafusion = [") <= 1
