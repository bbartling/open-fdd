-- SV-FLATLINE: sensor stuck / flatline.
-- A series is a flatline while its elapsed-time trailing window of FLATLINE_HOURS has
-- (max - min) <= the per-role flat_tol (temperature roles follow FLATLINE_TOL; humidity uses its own),
-- the run proof is on, and the window is long enough. Confirm is CONFIRM_SECONDS of held time.
--
-- Control-context exemption (#2000): for mapped roles (discharge / zone / CHW supply air or water
-- temperature), a flat window is NOT a fault when both hold for the whole window:
--   1) the mapped setpoint is bound and |sensor - sp| <= TRACK_TOL on every sample in the window;
--   2) at least one mapped actuator is bound and its own-timeline range over FLATLINE_SECONDS is
--      >= ACTUATOR_MOVE (PERCENT). Actuator movement is measured on wide history (not only at
--      sparse sensor sample times), then carried as-of to each sensor row.
-- Unbound setpoint or actuators never exempt (conservative: tracking alone cannot tell a stuck
-- sensor sitting at setpoint from a healthy loop). Roles outside the map keep the span-only test.
-- flat_tol remains the orthogonal span / resolution band.
WITH {{> sv_sweep_flatline_through_valid}},
{{> sv_sweep_flatline_signals}},
{{> sv_sweep_streak_scored}}
{{> sv_sweep_per_sensor_select}}
