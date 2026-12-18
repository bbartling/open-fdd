-- FILTER-LOAD: AHU filter fouling (differential pressure or fan-effort advisory path)
WITH {{> run_proof_rp_status}},
{{> filter_load_h}},
{{> fan_startup_holdoff}},
{{> filter_load_avail}},
{{> filter_load_effort_baseline}},
{{> filter_load_assess}},
{{> filter_load_base}},
{{> textbook_confirm_proof_tail}}
{{> filter_load_output}}
