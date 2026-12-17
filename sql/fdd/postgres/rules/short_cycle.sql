-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- short_cycle.sql — Boiler / compressor short cycling (#1781): too many starts in the trailing hour, or repeated
-- on-times shorter than MIN_ON_SECONDS, read from proven run status (never a command).
--
-- Proof, the first candidate that is ever on (> 0.05), else the first one bound: boiler_operating_status, compressor_operating_status,
-- chiller_operating_status, chiller_electric_current > MECH_AMPS_MIN, chiller_electric_power > MECH_POWER_KW_MIN. None bound -> assessment
-- 'no_run_status': fault_hours NULL, covered_hours 0 (never a silent pass).
--
-- Duty-aware: a status sample is the on-fraction of its interval (NF resamples a 0/1 status by AVERAGE, so a bucket
-- holds a duty, never a max). Duty <= 0.05 is off, >= 0.95 is on for the whole interval, anything between is a
-- partial sample that must hold a start or a stop. Starts are the FEWEST consistent with the duties: one on-period
-- (cycle) spans whole-on samples and can begin or end only inside a partial sample, so in a run of non-off samples a
-- partial sample closes the cycle that is already open and the next sample opens a new one. A cycle's start counts
-- when it is seen (an off sample before it, or a stop inside the run); its on-time is the duty-weighted held time.
-- A completed cycle (start and stop both seen) shorter than MIN_ON_SECONDS is a short cycle.
--
-- A sample is in fault when, over the trailing hour (t - 3600 s, t], starts > MAX_STARTS_PER_HOUR or short cycles
-- >= MIN_SHORT_CYCLES. No confirmation delay: the counts already span the hour. On a trend coarser than
-- MAX_INTERVAL_SECONDS the counts are floors: a sample whose hour holds such an interval is fault time when the
-- floor reaches the threshold (assessment 'coarse_floor'), and otherwise unknown (not covered). Nothing covered ->
-- 'insufficient_trend' (NOT ASSESSED).
WITH {{> short_cycle_proof_chain}},
{{> short_cycle_duty_events}},
{{> short_cycle_judgment}}
{{> short_cycle_output}}
