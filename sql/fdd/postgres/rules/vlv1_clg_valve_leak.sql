-- VLV-1: cooling valve leakage with the valve commanded closed.
-- Fault when cooling is commanded off yet discharge air is colder than setpoint or mixed air.
-- SAT_ERR and MAT_LEAK_DELTA are SI temperature deltas on the discharge comparisons.
-- Run proof, confirmation streak, and required-role skip follow the shared textbook tail.
-- fault_pct uses proven-on active_hours as the denominator when run proof is enabled.
-- Valve command at or below 5% is treated as closed for the leakage test.
WITH {{> textbook_vlv1_operating}},
{{> textbook_vlv1_base}},
{{> textbook_confirm_tail}}
{{> output_gated}}
