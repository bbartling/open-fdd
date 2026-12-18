-- XS-CLIP per-sample fault from round-step flags ({{> textbook_xs_clip_base}}).
base AS (
  SELECT
    a.equipment_id,
    a.timestamp_utc,
    k.assessment,
    CAST(CASE
      WHEN k.k1 = 1 AND a.a1 = 1 THEN 1
      WHEN k.k2 = 1 AND a.a2 = 1 THEN 1
      WHEN k.k3 = 1 AND a.a3 = 1 THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM at_top a
  JOIN clipped k ON k.equipment_id = a.equipment_id
)
