-- GL36 FC4 operating state (#1907): one assessed state per fan-on sample (PERCENT inputs).
-- 0 = fan off (not counted); 1 = minimum OA; 2 = economizer; 3 = economizer + mechanical; 4 = mechanical only; 5 = heating.
CASE
  WHEN COALESCE(fan_on, 0) = 0 THEN 0
  WHEN COALESCE(htg, 0) > {{HTG_ON_MIN}}
       AND COALESCE(clg, 0) < {{CLG_INACTIVE_MAX}}
       AND COALESCE(oa_d, 0) <= {{ECON_MIN_POS}} THEN 5
  WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
       AND COALESCE(clg, 0) < {{CLG_INACTIVE_MAX}}
       AND COALESCE(oa_d, 0) > {{ECON_MIN_POS}} THEN 2
  WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
       AND COALESCE(clg, 0) >= {{CLG_INACTIVE_MAX}}
       AND COALESCE(oa_d, 0) > {{ECON_MIN_POS}} THEN 3
  WHEN COALESCE(htg, 0) <= {{HTG_ON_MIN}}
       AND COALESCE(clg, 0) >= {{CLG_INACTIVE_MAX}}
       AND COALESCE(oa_d, 0) <= {{ECON_MIN_POS}} THEN 4
  -- Overlap samples (heating plus cooling, or heating with damper open) count as state 1 on purpose.
  ELSE 1
END
