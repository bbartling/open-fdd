-- PID-HUNT-1: suspected control-output hunting (instrumentation / controls finding).
-- Rolling WINDOW_HOURS metrics per bound analog output, OR across outputs.
-- Scores each bound analog output; span, variation, cycles, and reversals within WINDOW_HOURS.
-- Operating mode and fan run proof gate eligible samples before confirmation.
-- Fault hours integrate confirmed raw faults; active_hours denominates fault_pct.
-- Control outputs use PERCENT-scale columns; thresholds are percent points.
WITH {{> textbook_pid_hunt_operating}},
{{> textbook_pid_hunt_elapsed_hold}},
{{> confirm_streak}},
{{> final_confirmed_proof_active}}
{{> textbook_pid_hunt_hours}}
