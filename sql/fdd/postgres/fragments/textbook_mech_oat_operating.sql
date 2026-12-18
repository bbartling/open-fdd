-- Operating chain ({{> textbook_mech_oat_operating}}).
{{> wx_oa_asof}},
h AS (
  SELECT h.equipment_id, h.timestamp_utc,
    {{> mech_oat_weather_asof}}
    {{> mech_proof_role_columns}}
  FROM history h
  LEFT JOIN wx_oa_asof wx_oa ON wx_oa.timestamp_utc = h.timestamp_utc
),
{{> mech_proof_pick}}
