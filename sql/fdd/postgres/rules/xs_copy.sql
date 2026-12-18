-- XS-COPY: copied temperature pairs move together.
-- Not flatline agreement: pairs must diverge before a copy fault can confirm.
-- Pair gates exclude recirculation-only mixed/return and coil-off discharge copies.
WITH {{> xs_copy_pair_matches}},
{{> textbook_xs_copy_assessment}},
{{> xs_copy_run_spans}},
{{> textbook_xs_copy_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> xs_assessed_streak_final}}
{{> xs_assessed_hours_output}}
