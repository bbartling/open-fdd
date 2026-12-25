-- One clock per equipment: the aligned SELECT over scratch `history` (sql/fdd/input_contract.json history_grain.alignment).
-- Run once after duplicate rows are collapsed and before any rule. Source timestamps are kept; nothing is bucketed.
-- The equipment's clock is the set of rows its own points share. A role sampled on another clock (run proof of the feeding
-- equipment, weather, a point on a second device) or more slowly than the clock (a setpoint every 30 minutes) is carried onto those
-- rows from its latest earlier sample, never from a later one and never past its cap. A row that holds only other-clock samples is
-- dropped. History already on one clock comes back unchanged.
-- The clock is decided on the wide rows, one column per role; only the roles that move are unpivoted. The lists in {{...}} hold one
-- entry per contract role, numbered in name order: n_ samples, s_ samples in company, p_ present, q_ present on the clock row before,
-- c_ samples on the clock, b_ of those the ones that follow a sample on the clock row before, off_ moved.
WITH roles AS (
  SELECT * FROM (VALUES {{ALIGN_ROLES}}) AS v(role_no, is_context, max_age_seconds, rule_holds)
),
own_rows AS (
  SELECT h.*, {{ALIGN_OWN_COUNT}} AS n_own FROM {{ALIGN_SOURCE}} h
),
company AS (
  SELECT equipment_id,
    {{ALIGN_COMPANY}}
  FROM own_rows GROUP BY equipment_id
),
candidates AS (
  SELECT c.equipment_id, r.role_no,
    CASE r.role_no {{ALIGN_COMPANY_SAMPLES}} END AS n_samples,
    CASE r.role_no {{ALIGN_COMPANY_SHARED}} END AS shared_samples
  FROM company c CROSS JOIN roles r WHERE r.is_context = 0
),
-- The anchor is the own role sampled most often together with the equipment's other own roles.
anchors AS (
  SELECT equipment_id, role_no AS anchor_no FROM (
    SELECT candidates.*,
      ROW_NUMBER() OVER (PARTITION BY equipment_id ORDER BY shared_samples DESC, n_samples DESC, role_no) AS place
    FROM candidates WHERE n_samples > 0
  ) placed WHERE place = 1
),
anchor_rows AS (
  SELECT o.equipment_id, o.timestamp_utc, a.anchor_no, CASE a.anchor_no {{ALIGN_ON_ANCHOR}} END AS on_row,
    {{ALIGN_OWN_PRESENT}}
  FROM own_rows o JOIN anchors a ON a.equipment_id = o.equipment_id
),
anchor_steps AS (
  SELECT anchor_rows.*,
    {{ALIGN_OWN_BEFORE}}
  FROM anchor_rows
  WINDOW w AS (PARTITION BY equipment_id, on_row ORDER BY timestamp_utc)
),
own_counts AS (
  SELECT equipment_id, anchor_no, SUM(on_row) AS n_rows,
    {{ALIGN_OWN_COUNTS}}
  FROM anchor_steps GROUP BY equipment_id, anchor_no
),
-- On the clock: most samples land on its rows, and the role is not sampled more slowly than the clock.
own_off AS (
  SELECT equipment_id,
    {{ALIGN_OWN_OFF}}
  FROM own_counts
),
clock_rows AS (
  SELECT h.equipment_id, h.timestamp_utc, CASE WHEN {{ALIGN_ON_CLOCK}} THEN 1 ELSE 0 END AS on_row,
    {{ALIGN_CONTEXT_PRESENT}}
  FROM {{ALIGN_SOURCE}} h JOIN own_off o ON o.equipment_id = h.equipment_id
),
clock_steps AS (
  SELECT clock_rows.*,
    {{ALIGN_CONTEXT_BEFORE}}
  FROM clock_rows
  WINDOW w AS (PARTITION BY equipment_id, on_row ORDER BY timestamp_utc)
),
context_counts AS (
  SELECT equipment_id, SUM(on_row) AS n_rows,
    {{ALIGN_CONTEXT_COUNTS}}
  FROM clock_steps GROUP BY equipment_id
),
moved AS (
  SELECT o.*,
    {{ALIGN_CONTEXT_OFF}}
  FROM own_off o JOIN context_counts x ON x.equipment_id = o.equipment_id
),
kept AS (
  SELECT h.*
  FROM {{ALIGN_SOURCE}} h LEFT JOIN moved m ON m.equipment_id = h.equipment_id
  WHERE m.equipment_id IS NULL OR {{ALIGN_ANY_ON_CLOCK}} OR NOT ({{ALIGN_ANY_SAMPLE}})
),
off_roles AS (
  SELECT m.equipment_id, r.role_no, r.max_age_seconds, r.rule_holds
  FROM moved m CROSS JOIN roles r
  WHERE CASE r.role_no {{ALIGN_IS_OFF}} END = 1
),
timeline AS (
  SELECT * FROM (
    SELECT h.equipment_id, r.role_no, h.timestamp_utc, 0 AS is_row, r.max_age_seconds, r.rule_holds, CASE r.role_no {{ALIGN_VALUES}} END AS sample_value
    FROM {{ALIGN_SOURCE}} h JOIN off_roles r ON r.equipment_id = h.equipment_id
  ) samples WHERE sample_value IS NOT NULL
  UNION ALL
  SELECT k.equipment_id, r.role_no, k.timestamp_utc, 1 AS is_row, r.max_age_seconds, r.rule_holds, NULL AS sample_value
  FROM kept k JOIN off_roles r ON r.equipment_id = k.equipment_id
),
-- Each row belongs to the latest sample at or before it.
grouped AS (
  SELECT timeline.*, SUM(1 - is_row) OVER (
      PARTITION BY equipment_id, role_no ORDER BY timestamp_utc, is_row ROWS UNBOUNDED PRECEDING
    ) AS sample_no
  FROM timeline
),
latest AS (
  SELECT equipment_id, role_no, timestamp_utc, is_row, max_age_seconds, rule_holds,
    ROW_NUMBER() OVER (PARTITION BY equipment_id, role_no, sample_no ORDER BY timestamp_utc, is_row) AS place,
    MAX(sample_value) OVER (PARTITION BY equipment_id, role_no, sample_no) AS carried_value,
    MAX(CASE WHEN is_row = 0 THEN timestamp_utc END) OVER (PARTITION BY equipment_id, role_no, sample_no) AS sample_ts
  FROM grouped
),
carried AS (
  SELECT l.equipment_id, l.timestamp_utc,
    {{ALIGN_PIVOT}}
  FROM latest l
  WHERE l.is_row = 1 AND ROUND(EXTRACT(EPOCH FROM l.timestamp_utc) - EXTRACT(EPOCH FROM l.sample_ts), 3) <= l.max_age_seconds
    AND (l.rule_holds = 0 OR l.place <= 2)  -- the sample, then the first row at or after it: the rule holds it from there
  GROUP BY l.equipment_id, l.timestamp_utc
)
SELECT k.equipment_id, k.timestamp_utc,
  {{ALIGN_COLUMNS}}
FROM kept k
LEFT JOIN moved m ON m.equipment_id = k.equipment_id
LEFT JOIN carried c ON c.equipment_id = k.equipment_id AND c.timestamp_utc = k.timestamp_utc
