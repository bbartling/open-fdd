// GENERATED COPY of sql/analytics/motor_roles.json by scripts/nf/sync_shared.py: edit the source, then re-run the script.
globalThis.OFDD_MOTOR_ROLES = {
 "version": 1,
 "max_weeks": 52,
 "families": [
  {
   "family": "supply_fan",
   "kind": "fan",
   "status": [
    "supply_fan_operating_status"
   ],
   "command": [
    "supply_fan_command"
   ]
  },
  {
   "family": "return_fan",
   "kind": "fan",
   "status": [],
   "command": [
    "return_fan_command"
   ]
  },
  {
   "family": "cooling_tower_fan",
   "kind": "fan",
   "status": [],
   "command": [
    "cooling_tower_fan_command"
   ]
  },
  {
   "family": "pump",
   "kind": "pump",
   "status": [
    "pump_operating_status"
   ],
   "command": []
  },
  {
   "family": "chilled_water_pump",
   "kind": "pump",
   "status": [
    "chilled_water_pump_operating_status"
   ],
   "command": [
    "chilled_water_pump_command"
   ]
  },
  {
   "family": "condenser_water_pump",
   "kind": "pump",
   "status": [],
   "command": [
    "condenser_water_pump_command"
   ]
  },
  {
   "family": "compressor",
   "kind": "compressor",
   "status": [
    "compressor_operating_status"
   ],
   "command": []
  },
  {
   "family": "chiller",
   "kind": "chiller",
   "status": [
    "chiller_operating_status"
   ],
   "command": [
    "chiller_command"
   ]
  },
  {
   "family": "boiler",
   "kind": "boiler",
   "status": [
    "boiler_operating_status"
   ],
   "command": []
  }
 ]
};
