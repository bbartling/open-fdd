-- Operating chain for pilot rule (textbook_chw1_operating).
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
h AS (
  SELECT
    operating_status,
    equipment_id,
    timestamp_utc,
    supply_chilled_water_temperature, return_chilled_water_temperature,
    chilled_water_pump_command AS pump,
    chiller_operating_status,
    chiller_electric_current,
    chiller_electric_power,
    chilled_water_volume_flow_rate,
    pump_operating_status
  FROM history
),
proof AS (
  SELECT
    *,
    CASE
      WHEN pump_operating_status IS NOT NULL THEN CASE WHEN pump_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_operating_status IS NOT NULL THEN CASE WHEN chiller_operating_status > 0.05 THEN 1 ELSE 0 END
      WHEN chiller_electric_current IS NOT NULL THEN CASE WHEN chiller_electric_current > 0.5 THEN 1 ELSE 0 END
      WHEN chiller_electric_power IS NOT NULL THEN CASE WHEN chiller_electric_power > 0.5 THEN 1 ELSE 0 END
      WHEN chilled_water_volume_flow_rate IS NOT NULL THEN CASE WHEN chilled_water_volume_flow_rate > 0.0630902 THEN 1 ELSE 0 END
      WHEN pump IS NOT NULL THEN CASE WHEN pump > 0.5 THEN 1 ELSE 0 END
      WHEN operating_status IS NOT NULL THEN CASE WHEN operating_status > 0.05 THEN 1 ELSE 0 END
      ELSE NULL
    END AS proof_on
  FROM h
),
started AS (
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(proof_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM proof
)

