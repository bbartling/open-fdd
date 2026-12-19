-- SCHED-247: proven ON time share must reach ALWAYS_ON_PCT when assessed
WITH {{> sched247_proof_verdict}},
base AS (
  SELECT
    h.equipment_id,
    h.timestamp_utc,
    h.held_seconds,
    h.gap_after,
    CAST(CASE
      WHEN v.assessment = 'assessed'
       AND 100.0 * v.on_seconds / (v.on_seconds + v.off_seconds) >= {{ALWAYS_ON_PCT}}
       AND h.on_bit = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM held h
  JOIN verdict v ON v.equipment_id = h.equipment_id
),
{{> sched247_confirm_final}}
{{> sched247_output}}
