-- FILTER-LOAD per-sample fault ({{> filter_load_base}}).
base AS (
  SELECT e.equipment_id, e.timestamp_utc,
    CAST(CASE
      WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COALESCE(operating_status, 0) <= 0.05 THEN 0
      WHEN e.fan_on = 0 THEN 0
      WHEN e.startup_ok = 0 THEN 0
      WHEN a.assessment = 'assessed' AND a.path = 'filter_dp' THEN CASE
        WHEN e.filter_air_pressure_delta IS NOT NULL AND e.filter_air_pressure_delta >= 0.0 AND e.filter_air_pressure_delta <= 2500.0 AND e.filter_air_pressure_delta > {{DP_DIRTY}}
         AND (e.flow_ref IS NULL OR (e.discharge_air_volume_flow_rate IS NOT NULL AND e.discharge_air_volume_flow_rate >= {{FLOW_FRAC}} * e.flow_ref)) THEN 1
        ELSE 0 END
      WHEN a.assessment = 'assessed' AND a.path = 'fan_effort' THEN CASE
        WHEN e.effort IS NOT NULL AND b.effort_base IS NOT NULL AND e.effort > {{EFFORT_RATIO}} * b.effort_base THEN 1
        ELSE 0 END
      ELSE 0
    END AS INT) AS raw_fault,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN e.operating_status > 0.05 THEN 1 ELSE 0 END AS proof_active
  FROM e
  JOIN assess a ON a.equipment_id = e.equipment_id
  LEFT JOIN bins b ON b.equipment_id = e.equipment_id AND b.flow_bin = e.flow_bin
)
