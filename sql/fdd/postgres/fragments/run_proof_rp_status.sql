-- Run-proof skip gate without the missing-fan arm (#1608). Emits rp.no_run_proof per equipment.
-- Used by TRIM / VAV / plant families that do not treat unbound supply-fan status+command as SKIP.
-- Gate on and no proof bound: SKIP (fault_hours NULL, covered_hours 0).
-- #2008 Option A ORs required-role-all-null into the output wrapper (skip.skip_equipment), not here.
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  SELECT equipment_id,
    CASE WHEN {{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
)
