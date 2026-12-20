-- Cooling demand from valve open or selected mechanical proof (requires h + proof_pick).
demand AS (
  SELECT h.*,
    CASE
      WHEN h.clg IS NOT NULL AND h.clg > {{CLG_OPEN_MIN}} THEN 1
      WHEN pp.proof_kind = 1 AND h.compressor_on = 1 THEN 1
      WHEN pp.proof_kind = 2 AND h.chiller_on = 1 THEN 1
      WHEN pp.proof_kind = 3 AND h.chiller_amps_on = 1 THEN 1
      WHEN pp.proof_kind = 4 AND h.chiller_kw_on = 1 THEN 1
      ELSE 0
    END AS cooling_demand
  FROM h
  JOIN proof_pick pp ON pp.equipment_id = h.equipment_id
)
