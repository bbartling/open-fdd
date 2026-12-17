-- SV-STALE: missing data longer than STALE_AFTER_HOURS (no value test; not run-proof gated).
WITH {{> sv_stale_expected}},
{{> sv_stale_intervals}}
{{> sv_stale_select}}
