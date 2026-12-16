-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- oat_meteo_fault.sql — BAS OAT vs meteo reference (|Δ| > threshold) + confirm
-- Storage is SI (metric-c-v2): outdoor_air_intake_temperature and the web reference are °C; OAT_ERR is a temperature difference in K.
-- Plumbing: postgres/fragments/oat_meteo_*.sql and wx_oa_asof.sql (#1949 shared point_id).
-- Targeting is registry equipment_kinds (ahu) plus the package stamp applied after this query.
WITH {{> oat_meteo_bindings}},
{{> wx_oa_asof}},
{{> oat_meteo_point_timeline}},
base AS (
  SELECT
    point_id AS equipment_id,
    timestamp_utc,
    cov_known,
    CAST(CASE
      WHEN cov_known = 0 THEN 0
      WHEN ABS(outdoor_air_intake_temperature - ref_oa_t) > {{OAT_ERR}} THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM joined
),
{{> elapsed_hold}},
{{> confirm_streak}},
point_final AS (
  SELECT
    equipment_id AS point_id,
    timestamp_utc,
    held_seconds,
    cov_known,
    CASE WHEN raw_fault = 1 AND streak_elapsed >= {{CONFIRM_SECONDS}} THEN 1 ELSE 0 END AS confirmed
  FROM ranked
),
final AS (
  SELECT
    ep.equipment_id,
    pf.timestamp_utc,
    pf.held_seconds,
    pf.cov_known,
    pf.confirmed
  FROM point_final pf
  JOIN equip_point ep ON ep.point_id = pf.point_id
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
LEFT JOIN (
  SELECT
    point_id,
    SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS fault_hours,
    SUM(CASE WHEN cov_known = 1 THEN held_seconds ELSE 0.0 END) / 3600.0 AS covered_hours,
    100.0 * SUM(CASE WHEN confirmed = 1 THEN held_seconds ELSE 0.0 END)
      / NULLIF(SUM(CASE WHEN cov_known = 1 THEN held_seconds ELSE 0.0 END), 0.0) AS fault_pct
  FROM point_final
  GROUP BY point_id
) ps ON ps.point_id = ep.point_id;
