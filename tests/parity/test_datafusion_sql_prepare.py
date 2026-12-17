"""Adapter-only SQL preparation for DataFusion (pack bytes unchanged)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from open_fdd.parity.datafusion_sql import prepare_rule_sql_for_datafusion, weather_asof_equipment_cte

ROOT = Path(__file__).resolve().parents[2]
REPO_FRAGMENT = ROOT / "sql" / "fdd" / "df-parity" / "fragments" / "weather_asof_equipment.sql"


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


def test_weather_asof_fragment_matches_repo_mirror() -> None:
    from importlib.resources import files

    shipped = files("open_fdd.data").joinpath("datafusion_weather_asof_equipment.sql").read_text(encoding="utf-8")
    assert shipped == REPO_FRAGMENT.read_text(encoding="utf-8")


def test_weather_asof_cte_loads_packaged_sql() -> None:
    cte = weather_asof_equipment_cte(1500)
    assert "weather_asof_equipment AS (" in cte
    assert "1500" in cte


def test_weather_asof_fragment_loads_from_installed_wheel(tmp_path: Path) -> None:
    import os

    wheel_dir = tmp_path / "wheels"
    wheel_dir.mkdir()
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", str(wheel_dir)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    wheel = next(wheel_dir.glob("open_fdd-*.whl"))
    target = tmp_path / "site"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", str(wheel), "--no-deps", "--target", str(target)],
        check=True,
        capture_output=True,
        text=True,
    )
    env = {**os.environ, "PYTHONPATH": str(target)}
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from open_fdd.parity.datafusion_sql import weather_asof_equipment_cte; "
            "assert '1500' in weather_asof_equipment_cte(1500)",
        ],
        env=env,
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_pyproject_declares_at_most_one_datafusion_extra() -> None:
    """Guard against duplicate ``[project.optional-dependencies].datafusion`` tables (parallel-merge clobber)."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert text.count("\ndatafusion = [") <= 1
