-- XS-MIX: mixed-air temperature outside the outdoor/return mixing envelope.
-- Instrumentation / sensor placement finding against the physical mixing bounds.
-- Envelope uses outdoor and return air with MIX_BAND tolerance while the unit is proven on.
-- Weather fills outdoor air when the intake temperature role is unbound on a sample.
WITH {{> textbook_xs_mix_operating}},
{{> textbook_xs_mix_base}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> xs_mix_streak_final}}
{{> xs_mix_runproof_output}}
