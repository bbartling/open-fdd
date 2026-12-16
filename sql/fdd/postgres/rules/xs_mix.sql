-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- xs_mix.sql — Mixed-air temperature outside outdoor/return mixing envelope.
WITH {{> run_proof_rp_status}},
{{> xs_mix_envelope}},
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> xs_mix_streak_final}}
{{> xs_mix_runproof_output}}
