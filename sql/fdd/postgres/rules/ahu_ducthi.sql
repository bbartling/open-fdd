-- AHU-DUCTHI: Duct static pressure above setpoint plus margin
-- Equipment scope: one air handler history stream per equipment_id in the scratch table.
-- Fault: discharge_air_static_pressure > setpoint + DUCT_HIGH_MARGIN with fan on or pressure-on proof.
-- Fan gate: supply_fan_operating_status else supply_fan_command; unknown fan uses pressure-on path only.
-- Confirmation and hours plumbing use shared textbook fragments.
-- Units: static pressure and setpoint in Pa (SI); thresholds from the rule registry.
WITH {{> ahu_ducthi_h}},
{{> ahu_ducthi_fault_base}},
{{> textbook_confirm_simple_tail}}
{{> output_simple}}
