"""Single roster for textbook pilot fault/analytics rules (tests + fixture generator)."""

PILOT_RULES = (
    "econ1_stuck_closed.sql",
    "fc7_sat_low_heating.sql",
    "chw1_low_dt.sql",
    "cw_apr_1.sql",
    "cw_fan_1.sql",
    "cw_opt_1.sql",
    "hp1_discharge_cold.sql",
    "hw_oat_1.sql",
    "oat_meteo_fault.sql",
    "reset1_sat_oa_reset.sql",
    "sched1_unoccupied_runtime.sql",
    "sched247_always_on.sql",
    "sched_motor_offhrs.sql",
    "short_cycle.sql",
    "util_interval_fault.sql",
    "util_monthly_fault.sql",
    "wx1_oa_spike.sql",
)
PILOT_ANALYTICS = (
    "zone_satisfied_fraction.sql",
    "motor_weekly_runtime.sql",
    "mech_cooling_oat_bins.sql",
)
