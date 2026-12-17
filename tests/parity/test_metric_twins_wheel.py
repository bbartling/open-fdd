"""Metric twins must read packaged defaults from an installed wheel (#2098 / CodeRabbit)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_WHEEL_SMOKE = """
from open_fdd.parity.metric_ids import METRIC_RULE_IDS
from open_fdd.parity.metric_twins import reference_metric_rule
import pandas as pd

idx = pd.date_range("2026-01-01", periods=3, freq="5min", tz="UTC")
df = pd.DataFrame(
    {
        "zone_air_temperature": [21.0, 22.0, 21.5],
        "supply_fan_command": [0.2, 0.2, 0.0],
    },
    index=idx,
)
frames = {"E1": df}
hist = [{"ts": 0, "electric_power": 1.0, "electric_energy": 1.0}]
util_i = [{"ts": 0, "electric_energy": 1.0}]
util_m = [{"billing_period": "2026-01", "electric_energy": 1.0}]
for rid in sorted(METRIC_RULE_IDS):
    reference_metric_rule(
        rid,
        frames=frames,
        history=hist,
        utility_interval=util_i,
        utility_monthly=util_m,
    )
print("OK", len(METRIC_RULE_IDS))
"""


def test_reference_metric_rules_from_installed_wheel_outside_repo(tmp_path: Path) -> None:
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
        [sys.executable, "-c", _WHEEL_SMOKE],
        env=env,
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "OK 6"
