-- FC4 hourly operating-state entry counts (requires prior h CTE with oa_d, clg, htg, fan_on).
modes AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    h.operating_status,
    DATE_TRUNC('hour', h.timestamp_utc) AS clock_hour,
    CASE
      WHEN COALESCE(fan_on, 0) = 0 THEN 0
      WHEN COALESCE(htg, 0) > {{HTG_ON_MIN}}
           AND COALESCE(clg, 0) < {{CLG_INACTIVE_MAX}}
           AND COALESCE(oa_d, 0) <= {{ECON_MIN_POS}} THEN 5
      WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
           AND COALESCE(clg, 0) < {{CLG_INACTIVE_MAX}}
           AND COALESCE(oa_d, 0) > {{ECON_MIN_POS}} THEN 2
      WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
           AND COALESCE(clg, 0) >= {{CLG_INACTIVE_MAX}}
           AND COALESCE(oa_d, 0) > {{ECON_MIN_POS}} THEN 3
      WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
           AND COALESCE(clg, 0) >= {{CLG_INACTIVE_MAX}}
           AND COALESCE(oa_d, 0) <= {{ECON_MIN_POS}} THEN 4
      ELSE 1
    END AS op_mode,
    mode_known,
    mode_on,
    CASE WHEN {{REQUIRE_RUN_PROOF}} < 0.5 THEN 1 WHEN h.operating_status > 0.05 THEN 1 ELSE 0 END AS proven
  FROM h
),
entries AS (
  SELECT
    equipment_id,
    timestamp_utc,
    clock_hour,
    op_mode,
    CASE
      WHEN op_mode = 0 THEN 0
      WHEN LAG(op_mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) IS NULL THEN 0
      WHEN op_mode <> LAG(op_mode) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) THEN 1
      ELSE 0
    END AS is_entry
  FROM modes
  WHERE proven = 1
),
hourly_counts AS (
  SELECT
    equipment_id,
    clock_hour,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 1 THEN 1 ELSE 0 END) AS entries_min_oa,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 2 THEN 1 ELSE 0 END) AS entries_econ,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 3 THEN 1 ELSE 0 END) AS entries_econ_mech,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 4 THEN 1 ELSE 0 END) AS entries_mech,
    SUM(CASE WHEN is_entry = 1 AND op_mode = 5 THEN 1 ELSE 0 END) AS entries_htg
  FROM entries
  GROUP BY equipment_id, clock_hour
),
hourly AS (
  SELECT
    m.equipment_id,
    m.timestamp_utc,
    m.operating_status,
    m.mode_known,
    m.mode_on,
    COALESCE(hc.entries_min_oa, 0) AS entries_min_oa,
    COALESCE(hc.entries_econ, 0) AS entries_econ,
    COALESCE(hc.entries_econ_mech, 0) AS entries_econ_mech,
    COALESCE(hc.entries_mech, 0) AS entries_mech,
    COALESCE(hc.entries_htg, 0) AS entries_htg
  FROM modes m
  LEFT JOIN hourly_counts hc
    ON hc.equipment_id = m.equipment_id AND hc.clock_hour = m.clock_hour
)
