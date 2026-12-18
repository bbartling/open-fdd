"""Expand {{> fragment}} includes in analytics SQL templates (one level, no nesting)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRAGMENTS_DIR = ROOT / "fragments"
_INCLUDE_MARKER_RE = re.compile(r"\{\{>[^}]*\}\}")
_INCLUDE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

LOADER_FILES = (
    "anomaly_series_coverage_plumbing.sql",
    "anomaly_zscore_trailing_window_scored.sql",
    "bas_vs_web_oat_carry_chain.sql",
    "bas_vs_web_points_carry_chain.sql",
    "box_plot_outliers_fan_ranked.sql",
    "box_plot_stats_plumbing.sql",
    "box_plot_stats_whiskers.sql",
    "box_plot_tukey_fences.sql",
    "diurnal_hourly_plumbing.sql",
    "economizer_metrics_timed_inputs.sql",
    "economizer_points_plumbing.sql",
    "economizer_residual_aggregates.sql",
    "mech_bins_oat_binned.sql",
    "mech_bins_output_from.sql",
    "mech_bins_output_metrics.sql",
    "mech_bins_tier_grid.sql",
    "mech_bins_tier_setup.sql",
    "meter_daily_plumbing.sql",
    "motor_weekly_runtime_skipped_plumbing.sql",
    "mv_change_point_daily_plumbing.sql",
    "mwr_aligned_intervals.sql",
    "mwr_oat_carry.sql",
    "mwr_src_chosen_series.sql",
    "mwr_week_occ_slots.sql",
    "mwr_weekly_capped.sql",
    "mwr_weekly_extra_metrics.sql",
    "mwr_weekly_final_rows.sql",
    "mwr_weekly_from_carried.sql",
    "pid_hunting_proxy_plumbing.sql",
    "reset_scatter_plumbing.sql",
    "role_timeseries_plumbing.sql",
    "sensor_stats_plumbing.sql",
    "setpoints_latest_plumbing.sql",
    "zone_comfort_plumbing.sql",
    "zone_percentile_band_plumbing.sql",
    "zsf_asof_plumbing.sql",
)


def _fragment_sql(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == "" or stripped.startswith("--"):
            i += 1
            continue
        break
    return "".join(lines[i:]).rstrip("\n")


def expand_includes(text: str, source_name: str) -> str:
    out, pos = [], 0
    for match in _INCLUDE_MARKER_RE.finditer(text):
        out.append(text[pos : match.start()])
        marker = match.group(0)
        name = marker[3:-2].strip()
        if not _INCLUDE_NAME_RE.fullmatch(name):
            raise ValueError(f"malformed include {marker!r} in {source_name}")
        path = FRAGMENTS_DIR / f"{name}.sql"
        if path.resolve().parent != FRAGMENTS_DIR.resolve() or not path.is_file():
            raise ValueError(f"unknown fragment {name!r} included from {source_name}")
        body = _fragment_sql(path)
        if _INCLUDE_MARKER_RE.search(body) or "{{>" in body:
            raise ValueError(f"nested include in fragment {name!r} (included from {source_name})")
        out.append(body)
        pos = match.end()
    out.append(text[pos:])
    result = "".join(out)
    if "{{>" in result:
        raise ValueError(f"unclosed or leftover include marker in {source_name}")
    return result


def load_template(sql_name: str) -> str:
    path = ROOT / f"{sql_name}.sql"
    text = path.read_text(encoding="utf-8")
    return expand_includes(text, sql_name)
