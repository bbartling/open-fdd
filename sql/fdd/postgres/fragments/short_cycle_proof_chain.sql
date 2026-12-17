-- SHORT-CYCLE: pick first bound run-status proof ({{> short_cycle_proof_chain}}).
h AS (
  SELECT
    equipment_id,
    timestamp_utc,
    EXTRACT(EPOCH FROM timestamp_utc) AS epoch_s,
    boiler_operating_status AS c1,
    compressor_operating_status AS c2,
    chiller_operating_status AS c3,
    CASE WHEN chiller_electric_current IS NULL THEN NULL WHEN chiller_electric_current > {{MECH_AMPS_MIN}} THEN 1.0 ELSE 0.0 END AS c4,
    CASE WHEN chiller_electric_power IS NULL THEN NULL WHEN chiller_electric_power > {{MECH_POWER_KW_MIN}} THEN 1.0 ELSE 0.0 END AS c5
  FROM history
),
pick AS (
  SELECT equipment_id,
    CASE
      WHEN MAX(c1) > 0.05 THEN 1 WHEN MAX(c2) > 0.05 THEN 2 WHEN MAX(c3) > 0.05 THEN 3
      WHEN MAX(c4) > 0.05 THEN 4 WHEN MAX(c5) > 0.05 THEN 5
      WHEN COUNT(c1) > 0 THEN 1 WHEN COUNT(c2) > 0 THEN 2 WHEN COUNT(c3) > 0 THEN 3
      WHEN COUNT(c4) > 0 THEN 4 WHEN COUNT(c5) > 0 THEN 5
      ELSE 0
    END AS proof_kind
  FROM h
  GROUP BY equipment_id
),
proof AS (
  SELECT h.equipment_id, h.timestamp_utc, h.epoch_s,
    CASE p.proof_kind WHEN 1 THEN h.c1 WHEN 2 THEN h.c2 WHEN 3 THEN h.c3 WHEN 4 THEN h.c4 WHEN 5 THEN h.c5 ELSE NULL END AS v
  FROM h
  JOIN pick p ON p.equipment_id = h.equipment_id
)
