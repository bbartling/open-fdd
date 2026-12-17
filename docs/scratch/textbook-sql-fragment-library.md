# Textbook SQL fragment library (contract #2107)

Authored templates: **10–20 lines** of visible mechanical logic. Expanded SQL is unrestricted. Ratcheting CI: `scripts/check_authored_sql_lines.py --check` (six pilots until Codex approves architecture).

## Fault rules (`sql/fdd/postgres/`)

| Layer | Path |
|---|---|
| Authored template | `rules/*.sql` with `{{> fragment}}` |
| Plumbing | `fragments/*` (`LOADER_FILES` in `render_rule.py`) |
| Pandas visible math | `open_fdd/rules/textbook_plumbing.py` |

Pilot chains: `textbook_econ1_operating`, `textbook_fc7_operating`, `textbook_chw1_operating`; confirm/output: `textbook_confirm_tail`, `output_gated`, `output_gated_cov`.

## Analytics (`sql/analytics/`)

| Query | Authored template | Fragment plumbing |
|---|---|---|
| Zone satisfied fraction | `zone_satisfied_fraction.sql` | `zsf_asof_plumbing` |
| Motor weekly runtime | `motor_weekly_runtime.sql` | `mwr_src_chosen_series`, `mwr_week_occ_slots`, `mwr_oat_weekly_tail` |
| Mech cooling OAT bins | `mech_cooling_oat_bins.sql` | `mech_bins_tier_setup`, `mech_bins_tier_grid`, `mech_bins_oat_binned` |

Expansion: `sql/analytics/render_analytics.py` (repo), `open_fdd/analytics/template_expand.py` + `open_fdd/data/analytics_fragments.json` (wheel). NF hook: `nf-app/hooks/lib/sql-analytics.js` reads `rules/analytics/fragments/`.
