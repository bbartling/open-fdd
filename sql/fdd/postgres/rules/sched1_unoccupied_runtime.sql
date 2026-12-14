-- PostgreSQL adaptation. Render numeric template parameters with render_rule.py.
-- Inputs must be scoped to one tenant/site and cadence; see README.md.
-- sched1_unoccupied_runtime.sql — Excess / wasted unoccupied runtime
-- Storage is SI (metric-c-v2): zone_air_temperature and the ZONE_T_LO / ZONE_T_HI comfort band are °C.
-- Pandas sched1: unoccupied & fan_on. When zone_air_temperature is bound (any non-NULL reading), also
-- require in-band comfort (zone already satisfied). When the role is unbound (column absent or all-NULL),
-- keep the unoccupied + fan test only (#1946 optional role, same as pandas).
-- Partial NULL gaps after the hold window are unknown: not in-band and not covered (ADR-015).
-- Portable occupancy: literal 'unoccupied' OR numeric/boolean falsey (0 / 0.0 / false).
WITH {{> zone_temp_hold_asof}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    CAST(CASE WHEN ze.has_reading = 0 THEN 1 ELSE za.zt_known END AS INT) AS cov_known,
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
            AND ze.has_reading = 0
          THEN 1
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
{{> final_confirmed_cov}}
{{> output_simple_cov}}
