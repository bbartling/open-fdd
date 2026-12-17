# Textbook SQL fragment library (contract #2107)

Authored templates: **10–20 lines** of visible fault logic. Plumbing lives in `sql/fdd/postgres/fragments/` (`LOADER_FILES` in `render_rule.py`). Expanded SQL is unrestricted. Acceptance: `openfdd_agent_spec/`.

| Role | Fragments |
|---|---|
| Run proof | `run_proof_rp_fan`, `run_proof_rp_status` |
| Operating chain | `textbook_econ1_operating`, `textbook_fc7_operating`, `textbook_chw1_operating` |
| Confirm / output | `textbook_confirm_tail`, `output_gated`, `output_gated_cov` |

Pandas fault math: `open_fdd/rules/textbook_plumbing.py`. CI line check: `scripts/check_authored_sql_lines.py --check`.
