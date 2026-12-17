"""Notebook-facing pandas excerpts for textbook analytics pilots (full twins run in compare())."""

MOTOR_WEEKLY_RUNTIME = '''# Weekly on-hours: normalized command/status > 5%, valid gap <= 3600 s
on = _is_on(ser).astype(float)          # fraction 0-1, on above 0.05
dur = interval_durations(idx, max_gap_seconds=ELAPSED_MAX_GAP_SECONDS, ...)
hours = on * (dur / 3600.0)
weekly = hours.groupby(week_keys).sum()   # run_hours per equipment / signal / week
'''

MECH_COOLING_OAT_BINS = '''# Mechanical proof on, then bin runtime by outdoor-air temperature
run = mech_cooling_run_mask(mapped, ...)   # on: norm > 5% or value > proof threshold
dur = interval_durations(run.index, ...)
rows = _bin_runtime_rows(oat=oat, mask=run, ...)   # SUM duration into OAT bins [h]
'''

ZONE_SATISFIED_FRACTION = '''# At each grid time: share of zones with lo <= zone_air_temperature <= hi
valid = asof_join(zones, grid_times)
frac = valid.groupby("t_ms").apply(lambda g: (g.value.between(lo, hi)).mean())
'''

TEXTBOOK_PANDAS_SOURCE = {
    "motor_weekly_runtime": MOTOR_WEEKLY_RUNTIME,
    "mech_cooling_oat_bins": MECH_COOLING_OAT_BINS,
    "zone_satisfied_fraction": ZONE_SATISFIED_FRACTION,
}
