-- WX-1: outdoor-air step exceeds gap-scaled SPIKE_LIMIT
WITH {{> textbook_wx1_lag}},
base AS (
  SELECT
    equipment_id,
    timestamp_utc,
    CAST(CASE
      WHEN outdoor_air_intake_temperature IS NULL OR prev_oa_t IS NULL THEN 0
      WHEN ABS(outdoor_air_intake_temperature - prev_oa_t) > (
        {{SPIKE_LIMIT}} * CASE
          WHEN back_dt_seconds IS NULL OR back_dt_seconds <= {{POLL_SECONDS}} THEN 1.0
          ELSE back_dt_seconds / {{POLL_SECONDS}}
        END
      ) THEN 1
      ELSE 0
    END AS INT) AS raw_fault
  FROM h
),
{{> textbook_simple_confirm_tail}}
{{> output_simple}}
