-- SCHED-247: proven ON time share must reach ALWAYS_ON_PCT (time-weighted).
-- Qualifier: proven_on / (proven_on + proven_off) >= ALWAYS_ON_PCT with completeness >= 0.9 * max(window, 24 h).
-- Fault hours accumulate confirmed proven-ON samples after the equipment qualifies.
-- Each sample uses ranked motor status/command proof from sched247_proof_verdict.
-- Confirmed streak length is CONFIRM_SECONDS on proven-ON samples only when the verdict passes.
-- Output rolls fault_hours from confirmed proven-ON intervals when the qualifier holds.
-- Storage is SI: ALWAYS_ON_PCT is a percent of proven run time (95 means 95%).
-- Expanded verdict math lives in sched247_proof_verdict.sql.
WITH {{> sched247_proof_verdict}},
{{> sched247_confirm_final}}
{{> sched247_output}}
