-- Pick one mechanical-cooling proof column per equipment ({{> mech_proof_pick}}).
proof_pick AS (
  SELECT equipment_id,
    CASE
      WHEN MAX(compressor_on) = 1 THEN 1 WHEN MAX(chiller_on) = 1 THEN 2
      WHEN MAX(chiller_amps_on) = 1 THEN 3 WHEN MAX(chiller_kw_on) = 1 THEN 4
      WHEN COUNT(compressor_on) > 0 THEN 1 WHEN COUNT(chiller_on) > 0 THEN 2
      WHEN COUNT(chiller_amps_on) > 0 THEN 3 WHEN COUNT(chiller_kw_on) > 0 THEN 4
      ELSE 0
    END AS proof_kind
  FROM h
  GROUP BY equipment_id
)
