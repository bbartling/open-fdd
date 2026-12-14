-- Shared occupied-gate arms for zone comfort rules ({{> require_occupied_off}}).
-- Drop into CAST(CASE ... END) before ELSE band_fault. Uses has_occupancy and
-- occupancy_status from the enclosing SELECT; {{REQUIRE_OCCUPIED}} is a rule token.
-- has_occupancy is the whole-equipment partition (every row), matching pandas
-- zone_comfort_occupied_mask column-wide notna().any(). NULL occupancy_status is
-- not treated as unoccupied (only explicit unoccupied labels or numeric <= 0.05).
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND has_occupancy = 0
      THEN 0
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND occupancy_status IS NOT NULL
       AND (
         LOWER(trim(CAST(occupancy_status AS VARCHAR))) IN
           ('unoccupied','unocc','off','false','night','standby','setback','no')
         OR (
           fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) IS NOT NULL
           AND fdd.try_double(trim(CAST(occupancy_status AS VARCHAR))) <= 0.05
         )
       )
      THEN 0
