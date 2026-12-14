-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- sched1_unoccupied_runtime.sql — Excess / wasted unoccupied runtime
-- Storage is SI (metric-c-v2): zone_air_temperature and the ZONE_T_LO / ZONE_T_HI comfort band are °C.
-- Pandas sched1: unoccupied & fan_on; when zone_air_temperature mapped, also require comfort band
-- (zone already satisfied → optimal-start / bad schedule signal).
-- When zone_air_temperature is absent from history, the runner injects NULL zone_air_temperature (optional role)
-- so behavior matches pandas “no zone → base only”.
-- A NULL zone sample is unknown (ADR-015): hold the last reading for MODE_HOLD_SECONDS, then not assessed.
-- Portable occupancy: literal 'unoccupied' OR numeric/boolean falsey (0 / 0.0 / false).
WITH {{> zone_temp_hold_asof}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CAST(CASE
          WHEN h.occupancy_status IS NULL OR h.supply_fan_operating_status IS NULL THEN 0
          WHEN h.supply_fan_operating_status > {{FAN_ON_MIN}}
            AND (
              LOWER(trim(CAST(h.occupancy_status AS VARCHAR))) IN
                ('unoccupied','unocc','off','false','night','standby','setback','no')
              OR (
                fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) IS NOT NULL
                AND fdd.try_double(trim(CAST(h.occupancy_status AS VARCHAR))) <= 0.05
              )
            )
            AND ze.has_reading > 0
            AND za.zt_known = 1
            AND za.zone_air_temperature >= {{ZONE_T_LO}}
            AND za.zone_air_temperature <= {{ZONE_T_HI}}
          THEN 1
          ELSE 0
        END AS INT) AS raw_fault
  FROM history h
  LEFT JOIN zt_equip ze ON ze.equipment_id = h.equipment_id
  LEFT JOIN zt_asof za ON za.equipment_id = h.equipment_id AND za.timestamp_utc = h.timestamp_utc
),
{{> elapsed_hold}},
{{> confirm_streak}},
{{> skip_required}},
{{> final_confirmed}}
{{> output_simple}}