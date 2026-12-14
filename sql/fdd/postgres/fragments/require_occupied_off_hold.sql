-- Occupied gate with occupancy hold (ADR-015) for VAV-1 ({{> require_occupied_off_hold}}).
-- Uses has_occupancy, occ_known, and occ_unoccupied from hold_equip / hold_asof.
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND has_occupancy = 0
      THEN 0
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND occ_known = 0
      THEN 0
      WHEN {{REQUIRE_OCCUPIED}} >= 0.5
       AND occ_unoccupied = 1
      THEN 0
