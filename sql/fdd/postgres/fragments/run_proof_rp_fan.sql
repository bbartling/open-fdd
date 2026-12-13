-- Run-proof + missing-fan skip gate (#1608, #1916). Emits rp.no_run_proof per equipment.
-- Gate on and no proof bound, or neither supply-fan status nor command bound: SKIP (fault_hours NULL).
-- #2008 Option A ORs required-role-all-null into the output wrapper (skip.skip_equipment), not here.
rp AS (
  -- Run proof (#1608): the input role operating_status is resolved from the model (own status, own command, feeding equipment).
  -- With the gate on and no proof bound at all, the equipment is SKIPPED: fault_hours NULL, covered_hours 0.
  -- Likewise with no supply-fan status and no supply-fan command bound at all (#1916): the fan state is unknown, never assumed on.
  SELECT equipment_id,
    CASE WHEN ({{REQUIRE_RUN_PROOF}} >= 0.5 AND COUNT(operating_status) = 0)
           OR COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0 THEN 1 ELSE 0 END AS no_run_proof
  FROM history
  GROUP BY equipment_id
)
