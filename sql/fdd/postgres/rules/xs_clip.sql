-- XS-CLIP: transmitter clipped at a round full-scale step.
-- Instrumentation finding on CO2, duct static, and airflow channels.
-- CO2, static, and flow channels share a fan-gated top-of-range round-step test.
WITH {{> xs_clip_fan_gated_values}},
{{> xs_clip_top_flags}},
{{> textbook_xs_clip_round_flags}},
{{> textbook_xs_clip_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}
