-- FILTER-LOAD fan-effort baselines (needs started from fan_startup_holdoff) ({{> filter_load_effort_baseline}}).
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
    -- the reading this unit is judged by, and its airflow when it reports one
    CASE WHEN av.path = 'filter_dp' AND started.filter_air_pressure_delta IS NULL THEN 0
         WHEN av.path = 'fan_effort' AND started.supply_fan_electric_power IS NULL THEN 0
         WHEN fr.flow_ref IS NOT NULL AND started.discharge_air_volume_flow_rate IS NULL THEN 0
         ELSE 1 END AS inputs_seen,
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
  JOIN avail av ON av.equipment_id = started.equipment_id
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
)
