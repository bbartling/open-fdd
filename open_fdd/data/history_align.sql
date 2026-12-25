-- One clock per equipment: the aligned SELECT over scratch `history` (sql/fdd/input_contract.json history_grain.alignment).
-- Run once after duplicate rows are collapsed and before any rule. Source timestamps are kept; nothing is bucketed.
-- The equipment's clock is the set of rows its own points share. A role sampled on another clock (run proof of the feeding
-- equipment, weather, a point on a second device) is carried onto those rows from its latest earlier sample, never from a later
-- one and never past its cap. A row that holds only other-clock samples is dropped. Aligned history comes back unchanged.
-- {{ALIGN_ROLES}}, {{ALIGN_VALUES}}, {{ALIGN_PIVOT}}, {{ALIGN_COLUMNS}} are filled from the contract columns.
WITH roles AS (
  SELECT * FROM (VALUES {{ALIGN_ROLES}}) AS v(role, is_context, max_age_seconds)
),
samples AS (
  SELECT * FROM (
    SELECT h.equipment_id, h.timestamp_utc, r.role, r.is_context, r.max_age_seconds,
      CASE r.role {{ALIGN_VALUES}} END AS sample_value
    FROM {{ALIGN_SOURCE}} h CROSS JOIN roles r
  ) unpivoted
  WHERE sample_value IS NOT NULL
),
-- Own roles sampled at the same instant, then how often each role is sampled in company.
company AS (
  SELECT samples.*, SUM(1 - is_context) OVER (PARTITION BY equipment_id, timestamp_utc) AS n_own
  FROM samples
),
counted AS (
  SELECT company.*,
    SUM(n_own - 1) OVER (PARTITION BY equipment_id, role) AS shared_samples,
    COUNT(*) OVER (PARTITION BY equipment_id, role) AS n_samples
  FROM company
),
-- The anchor is the own role sampled most often together with the equipment's other own roles.
anchored AS (
  SELECT counted.*,
    FIRST_VALUE(role) OVER (
      PARTITION BY equipment_id ORDER BY is_context, shared_samples DESC, n_samples DESC, role
      ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
    ) AS anchor_role,
    MIN(is_context) OVER (PARTITION BY equipment_id) AS no_own_role
  FROM counted
),
anchor_rows AS (
  SELECT anchored.*,
    MAX(CASE WHEN role = anchor_role THEN 1 ELSE 0 END) OVER (PARTITION BY equipment_id, timestamp_utc) AS on_anchor_row
  FROM anchored
),
own_clock AS (
  SELECT anchor_rows.*,
    CASE WHEN is_context = 0
      AND SUM(on_anchor_row) OVER (PARTITION BY equipment_id, role) >= {{ALIGN_OWN_SHARE}} * n_samples THEN 1 ELSE 0 END AS own_on_clock
  FROM anchor_rows
),
clock_rows AS (
  SELECT own_clock.*, MAX(own_on_clock) OVER (PARTITION BY equipment_id, timestamp_utc) AS on_clock_row
  FROM own_clock
),
clocked AS (
  SELECT equipment_id, timestamp_utc, role, max_age_seconds, sample_value,
    CASE WHEN no_own_role = 1 OR own_on_clock = 1 THEN 1
      WHEN is_context = 1
       AND SUM(on_clock_row) OVER (PARTITION BY equipment_id, role) >= {{ALIGN_CONTEXT_SHARE}} * n_samples THEN 1
      ELSE 0 END AS on_clock
  FROM clock_rows
),
other_clock_only AS (
  SELECT equipment_id, timestamp_utc FROM clocked
  GROUP BY equipment_id, timestamp_utc HAVING MAX(on_clock) = 0
),
kept AS (
  SELECT h.*
  FROM {{ALIGN_SOURCE}} h
  LEFT JOIN other_clock_only x ON x.equipment_id = h.equipment_id AND x.timestamp_utc = h.timestamp_utc
  WHERE x.equipment_id IS NULL
),
off_roles AS (
  SELECT equipment_id, role, MAX(max_age_seconds) AS max_age_seconds FROM clocked
  WHERE on_clock = 0 GROUP BY equipment_id, role
),
timeline AS (
  SELECT equipment_id, role, timestamp_utc, 0 AS is_row, max_age_seconds, sample_value FROM clocked WHERE on_clock = 0
  UNION ALL
  SELECT k.equipment_id, r.role, k.timestamp_utc, 1 AS is_row, r.max_age_seconds, NULL AS sample_value
  FROM kept k JOIN off_roles r ON r.equipment_id = k.equipment_id
),
-- Each row belongs to the latest sample at or before it.
grouped AS (
  SELECT timeline.*, SUM(1 - is_row) OVER (
      PARTITION BY equipment_id, role ORDER BY timestamp_utc, is_row ROWS UNBOUNDED PRECEDING
    ) AS sample_no
  FROM timeline
),
latest AS (
  SELECT equipment_id, role, timestamp_utc, is_row, max_age_seconds,
    MAX(sample_value) OVER (PARTITION BY equipment_id, role, sample_no) AS carried_value,
    MAX(CASE WHEN is_row = 0 THEN timestamp_utc END) OVER (PARTITION BY equipment_id, role, sample_no) AS sample_ts
  FROM grouped
),
carried AS (
  SELECT l.equipment_id, l.timestamp_utc,
    {{ALIGN_PIVOT}}
  FROM latest l
  WHERE l.is_row = 1 AND ROUND(EXTRACT(EPOCH FROM l.timestamp_utc) - EXTRACT(EPOCH FROM l.sample_ts), 3) <= l.max_age_seconds
  GROUP BY l.equipment_id, l.timestamp_utc
),
off_flags AS (
  SELECT equipment_id,
    {{ALIGN_FLAGS}}
  FROM off_roles GROUP BY equipment_id
)
SELECT k.equipment_id, k.timestamp_utc,
  {{ALIGN_COLUMNS}}
FROM kept k
LEFT JOIN off_flags f ON f.equipment_id = k.equipment_id
LEFT JOIN carried c ON c.equipment_id = k.equipment_id AND c.timestamp_utc = k.timestamp_utc
