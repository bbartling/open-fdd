-- Operating chain ({> textbook_filter_load_operating}).
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
),
h AS (
  SELECT operating_status, equipment_id, timestamp_utc,
    filter_air_pressure_delta, supply_fan_electric_power, discharge_air_volume_flow_rate,
    CASE
      WHEN supply_fan_operating_status IS NOT NULL THEN CASE WHEN supply_fan_operating_status > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      WHEN supply_fan_command IS NOT NULL THEN CASE WHEN supply_fan_command > {{FAN_ON_MIN}} THEN 1 ELSE 0 END
      ELSE 1
    END AS fan_on,
    EXTRACT(EPOCH FROM (
      LEAD(timestamp_utc) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc) - timestamp_utc
    )) AS dt_seconds
  FROM history
),
started AS (
  -- #1758 startup holdoff (pandas operational_gate.apply_startup_delay): a sample counts only once the fan has been on
  -- for STARTUP_DELAY_ROWS samples in a row, this one included; the first sample of the series counts as a start.
  SELECT
    *,
    CASE
      WHEN MIN(COALESCE(fan_on, 0)) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) = 1
       AND COUNT(*) OVER (PARTITION BY equipment_id ORDER BY timestamp_utc
             ROWS BETWEEN {{STARTUP_DELAY_ROWS_PRECEDING}} PRECEDING AND CURRENT ROW) > {{STARTUP_DELAY_ROWS_PRECEDING}}
      THEN 1 ELSE 0
    END AS startup_ok
  FROM h
),
avail AS (
  SELECT equipment_id,
    CASE WHEN COUNT(filter_air_pressure_delta) > 0 THEN 'filter_dp'
         WHEN COUNT(supply_fan_electric_power) > 0 AND COUNT(discharge_air_volume_flow_rate) > 0 THEN 'fan_effort'
         ELSE 'no_filter_inputs' END AS path
  FROM started
  GROUP BY equipment_id
),
flow_rank AS (
  SELECT equipment_id, discharge_air_volume_flow_rate,
    ROW_NUMBER() OVER (PARTITION BY equipment_id ORDER BY discharge_air_volume_flow_rate) AS rn,
    COUNT(*) OVER (PARTITION BY equipment_id) AS n
  FROM started
  WHERE fan_on = 1 AND discharge_air_volume_flow_rate IS NOT NULL
),
flow_ref AS (
  SELECT equipment_id, MIN(discharge_air_volume_flow_rate) AS flow_ref
  FROM flow_rank
  WHERE rn * 10 >= n * 9
  GROUP BY equipment_id
),
e AS (
  SELECT
    started.*,
    fr.flow_ref,
    CASE WHEN started.fan_on = 1 AND started.supply_fan_electric_power > 0.0 AND started.discharge_air_volume_flow_rate > 0.0
          AND started.discharge_air_volume_flow_rate >= {{FLOW_FRAC}} * fr.flow_ref
         THEN started.supply_fan_electric_power / started.discharge_air_volume_flow_rate ELSE NULL END AS effort,
    CASE WHEN started.fan_on = 1 AND started.supply_fan_electric_power > 0.0 AND started.discharge_air_volume_flow_rate > 0.0
          AND started.discharge_air_volume_flow_rate >= {{FLOW_FRAC}} * fr.flow_ref THEN
      CASE
        WHEN started.discharge_air_volume_flow_rate < 0.1 * fr.flow_ref THEN 0
        WHEN started.discharge_air_volume_flow_rate < 0.2 * fr.flow_ref THEN 1
        WHEN started.discharge_air_volume_flow_rate < 0.3 * fr.flow_ref THEN 2
        WHEN started.discharge_air_volume_flow_rate < 0.4 * fr.flow_ref THEN 3
        WHEN started.discharge_air_volume_flow_rate < 0.5 * fr.flow_ref THEN 4
        WHEN started.discharge_air_volume_flow_rate < 0.6 * fr.flow_ref THEN 5
        WHEN started.discharge_air_volume_flow_rate < 0.7 * fr.flow_ref THEN 6
        WHEN started.discharge_air_volume_flow_rate < 0.8 * fr.flow_ref THEN 7
        WHEN started.discharge_air_volume_flow_rate < 0.9 * fr.flow_ref THEN 8
        WHEN started.discharge_air_volume_flow_rate < 1.0 * fr.flow_ref THEN 9
        WHEN started.discharge_air_volume_flow_rate < 1.1 * fr.flow_ref THEN 10
        WHEN started.discharge_air_volume_flow_rate < 1.2 * fr.flow_ref THEN 11
        ELSE 12
      END
    ELSE NULL END AS flow_bin
  FROM started
  LEFT JOIN flow_ref fr ON fr.equipment_id = started.equipment_id
),
effort_rank AS (
  SELECT equipment_id, flow_bin, effort,
    ROW_NUMBER() OVER (PARTITION BY equipment_id, flow_bin ORDER BY effort) AS rn,
    COUNT(*) OVER (PARTITION BY equipment_id, flow_bin) AS n
  FROM e
  WHERE effort IS NOT NULL
),
effort_base AS (
  SELECT equipment_id, flow_bin, MIN(effort) AS effort_base
  FROM effort_rank
  WHERE rn * 10 >= n
  GROUP BY equipment_id, flow_bin
),
bin_hours AS (
  SELECT equipment_id, flow_bin,
    SUM(CASE WHEN dt_seconds > 0.0 AND dt_seconds <= ({{MAX_GAP_HOURS}} * 3600.0)
             THEN dt_seconds ELSE 0.0 END) / 3600.0 AS hours
  FROM e
  WHERE effort IS NOT NULL
  GROUP BY equipment_id, flow_bin
),
bins AS (
  SELECT bh.equipment_id, bh.flow_bin, bh.hours, eb.effort_base
  FROM bin_hours bh
  JOIN effort_base eb ON eb.equipment_id = bh.equipment_id AND eb.flow_bin = bh.flow_bin
  WHERE bh.hours >= 1.0
),
baseline_hours AS (
  SELECT equipment_id, SUM(hours) AS hours
  FROM bins
  GROUP BY equipment_id
),
assess AS (
  SELECT av.equipment_id,
    CASE WHEN av.path = 'no_filter_inputs' THEN 'no_filter_inputs'
         WHEN av.path = 'fan_effort' AND COALESCE(bh.hours, 0.0) < 4.0 THEN 'insufficient_baseline'
         ELSE 'assessed' END AS assessment,
    av.path
  FROM avail av
  LEFT JOIN baseline_hours bh ON bh.equipment_id = av.equipment_id
)
