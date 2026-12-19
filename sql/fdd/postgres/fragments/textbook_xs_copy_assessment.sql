-- XS-COPY equipment assessment from bound pairs ({{> textbook_xs_copy_assessment}}).
inputs AS (
  SELECT equipment_id,
    CASE WHEN COUNT(m1) + COUNT(m2) + COUNT(m3) + COUNT(m4) + COUNT(m5) = 0 THEN 'no_pair' ELSE 'assessed' END AS assessment
  FROM m
  GROUP BY equipment_id
)
