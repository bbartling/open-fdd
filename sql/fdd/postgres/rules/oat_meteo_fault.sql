-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- oat_meteo_fault.sql — BAS OAT vs meteo reference (|Δ| > threshold) + confirm
-- Storage is SI (metric-c-v2): outdoor_air_intake_temperature and the web reference are °C; OAT_ERR is a temperature difference in K.
-- Plumbing: postgres/fragments/oat_meteo_*.sql and wx_oa_asof.sql (#1949 shared point_id).
-- Targeting is registry equipment_kinds (ahu) plus the package stamp applied after this query.
WITH {{> oat_meteo_bindings}},
{{> wx_oa_asof}},
{{> oat_meteo_point_timeline}},
{{> oat_meteo_point_hold_confirm}},
point_scores AS (
  SELECT
    point_id,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(held_seconds) / 3600.0 AS covered_hours,
    100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END)
      / NULLIF(SUM(held_seconds), 0.0) AS fault_pct
  FROM scored
  GROUP BY point_id
),
final AS (
  SELECT ep.equipment_id, s.timestamp_utc, s.held_seconds, s.confirmed
  FROM scored s
  JOIN equip_point ep ON ep.point_id = s.point_id
)
SELECT
  ep.equipment_id,
  ep.point_id AS subject_point_id,
  CASE WHEN COALESCE(sh.n_equip, 1) > 1 THEN 1 ELSE 0 END AS shared_point,
  ps.fault_hours,
  ps.covered_hours,
  ps.fault_pct
FROM equip_point ep
LEFT JOIN share sh ON sh.point_id = ep.point_id
LEFT JOIN point_scores ps ON ps.point_id = ep.point_id;
