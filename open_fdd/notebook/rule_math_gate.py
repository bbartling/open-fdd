"""Gating text of the parity notebooks: what the shipped SQL (pack-postgres.json) does before a sample can count, per rule.

``gate`` describes the SQL only. ``pdiff`` names, in one sentence, where the pandas twin gates differently. ``confirm`` replaces the
generic confirmation sentence when the SQL confirms in its own way. The generator adds the run-proof sentence for rules the catalog
marks as gated, and checks that every rule whose SQL has a startup holdoff (``startup_ok``) or a mode delay (``mode_stable``) says so here.
"""
GATE: dict = {}


def G(rid, gate, pdiff="", confirm=None):
    GATE[rid] = dict(gate=gate, pdiff=pdiff, confirm=confirm)


# ---------------------------------------------------------------- shared phrases (SQL)
FAN_1 = ("The supply fan must be on: its status above 0.05, else its command above 0.05 (`FAN_ON_MIN`); with neither point bound the fan is assumed on (a box has no fan of its own: its proof is the feeding unit's or the airflow).")
FAN_U = ("The supply fan must be on: its status above 0.05, else its command above 0.05 (`FAN_ON_MIN`). With neither point bound the fan state is "
         "unknown, not on and not off: the sample does not count, and the rule is not assessed (no fault hours, no covered time).")
FAN_0 = FAN_U
HOLD_RUN = ("Startup holdoff of 10 min: the fan must have been on at this sample and the previous one (the first sample of the series never counts).")
HOLD_FAN = ("Startup holdoff of 10 min: the fan must also have been on at the previous sample, and the first sample of the series never counts.")
MODE = ("Guideline 36 mode delay: the fan must also have been on at the previous sample (10 min).")
COV = "If the fan is on in less than 5 % of the samples, the rule reports 0 fault hours."
NO_FAN = "No fan test: any sample counts."
NOT_GATED = "Not gated by run proof or by a fan test."
P_HOLD = ("The pandas twin also skips the first 10 min after each start (2 samples), which the SQL does not; "
          "this is not a listed known difference.")

# ---------------------------------------------------------------- AHU air side
G("AHU-DUCTHI", "Not gated by run proof. The fan state is the status above 0.05, else the command above 0.05; with neither point bound the fan state is "
  "unknown and the pressure itself must prove the fan runs (the third case of the equation).")
G("AHU-SATDEV", f"{FAN_0} {HOLD_FAN}")
G("AHU-SIMUL", FAN_U)
for _r in ("AHU-OA-DMP-POS", "AHU-CLG-VLV-POS", "AHU-HTG-VLV-POS"):
    G(_r, f"{FAN_0} Not gated by run proof.")
G("CMD-1", "Not gated by run proof or by the fan: the command/status mismatch is itself the signal. Both points must be present at the sample.")
G("COIL-PERF", FAN_U)
G("FILTER-LOAD", "The supply fan must be on: its status above 0.05, else its command above 0.05; with neither point bound the fan is assumed on. "
  f"{HOLD_FAN}")
G("VLV-1", FAN_U)
G("DMP-1", FAN_U, "The pandas twin also lets a damper command above 1 % stand in for a fan signal.")

# ---------------------------------------------------------------- Guideline 36 FC1-FC15
for _r in ("FC1", "FC2", "FC10", "FC11", "FC12", "FC13-SAT-HIGH"):
    G(_r, f"{FAN_U} {MODE} {COV}")
for _r in ("FC3", "FC8", "FC9"):
    G(_r, f"{FAN_U} {MODE} {HOLD_FAN} {COV}")
G("FC5", f"{FAN_U} {MODE} {HOLD_FAN} {COV}")
G("FC6", f"{FAN_U} {MODE} The first sample of the series never counts. The supply fan command must also be bound. {COV}",
  "The pandas twin clips a negative estimated outdoor-air fraction to 0 before the comparison; the SQL uses the raw fraction.")
G("FC4", "Five GL36 operating states (minimum OA, economizer, economizer + mechanical, mechanical only, heating) plus fan off (not counted); SQL and pandas share the same thresholds econ_min_pos, clg_inactive_max and htg_on_min. "
   "Only run-proven samples enter the state sequence. The fan must be on (its status above 0.05, else its command above 0.05; with neither bound the state is unknown and the rule is not assessed), "
  "otherwise the sample is the fan-off state, which is never counted as an entry. No mode delay or startup holdoff. "
  "When `operating_mode_status` is bound the mode must be above 0.05; a missing sample carries the last known mode for 1 h, "
  "then the sample is not assessed (no fault, not covered time). " + COV)
G("FC7", "No mode delay. The fan must be on at the sample (status above 0.05, else command above 0.05; with neither bound the fan state is unknown and the rule is not assessed). " + HOLD_RUN + " " + COV)
G("FC14", f"{FAN_U} {MODE} {COV}")
G("FC15", f"{FAN_U} {MODE} No supply fan command gate. The heating valve must be at most its on limit, and the cooling valve and outdoor-air damper must be in one of the three Guideline 36 inactive states of the equation. {COV}")

# ---------------------------------------------------------------- economizer and outdoor air
G("ECON-1", "The supply fan must be on: its status above 0.05, else its command above 0.05; with neither bound the fan state is unknown and the rule is not assessed. " + HOLD_RUN)
G("ECON-2", NO_FAN, "The pandas twin also requires the supply fan to be on.")
G("ECON-3", f"{FAN_U} {HOLD_FAN}")
G("ECON-4", f"{FAN_U} {HOLD_FAN}")
G("ECON-5", f"{FAN_U} {HOLD_FAN} An unbound heating valve counts as 0 %.")
G("ECON-6", f"{FAN_U} {HOLD_FAN}")
G("ECON-7", f"{FAN_U} {HOLD_FAN}")
G("OA-1", f"{FAN_U} {HOLD_FAN}")
G("OAT-METEO", NOT_GATED, "Listed known difference: the SQL takes the weather value from the equipment's web weather column, else from the weather table "
  "(as-of within 25 min); the pandas twin resolves its own web columns.")
G("RESET-1", FAN_U)
G("MECH-OAT-1", "Not gated by run proof or by a fan test; the mechanical-cooling proof is part of the condition.")
G("HW-OAT-1", "Not gated by run proof; the hot-water proof (pump status or supply temperature) is part of the condition. "
  "Equipment with neither proof point, or with no web outdoor temperature, is reported not assessed.")

# ---------------------------------------------------------------- central plant
_CHW_PROOF = ("The plant must be proven on: the first bound of pump status, chiller status (above 0.05), chilled-water flow (above 0.063 L/s), "
              "pump command (above 0.05) and run proof decides; with none bound the sample does not count. No startup holdoff.")
G("CHW-1", "The plant must be proven on: the first bound of pump status, chiller status, chiller current (above 0.5 A), chiller power (above 0.5 kW), "
  "chilled-water flow (above 0.063 L/s) and pump command (above 0.5) decides, else the run proof. Startup holdoff of 15 min: the proof must have "
  "been on for this sample and the two before it, and the first two samples of the series never count.")
G("CHW-2", _CHW_PROOF + " The pump command must also be at least 0.5 (the 'pump at maximum' test).",
  "The pandas twin uses 0.87 as 'pump at maximum' (`pump_hi`, 87 %), not 0.5, so a pump held between 0.5 and 0.87 faults in SQL only.")
G("CHW-3", _CHW_PROOF.replace(" No startup holdoff.", "") + " Startup holdoff of 10 min: the pump or chiller proof must have been on at this sample and the previous one (the first sample of the series never counts).",
  "The pandas twin also requires a chilled-water pump command above 0.01.")
G("CHW-4", _CHW_PROOF.replace("chilled-water flow (above 0.063 L/s), ", "") + " The pump command must also be at least 0.5.",
  "The pandas twin uses 0.87 as 'pump at maximum' (`pump_hi`), not 0.5.")
G("CHW-NOLOAD-1", "Not gated by run proof; the running proof is part of the condition. Equipment with neither satisfaction signal is reported not assessed.",
  "Listed known difference: the pandas twin proves the chiller from typed mechanical-proof roles (status, current, power) instead of "
  "the status-or-command test above.")
_CW = ("Plant proof: the first bound of pump status, chiller status, chilled-water flow (above 0.063 L/s) and chilled-water pump command (above 0.5) "
       "must be on; with none bound the sample counts. No startup holdoff.")
G("CW-APR-1", _CW.replace(" No startup holdoff.", "") + " The tower fan command must be present. Startup holdoff of 10 min: the pump or chiller proof (else the run proof) must have been on at this sample and the previous one (the first sample of the series never counts).")
G("CW-FAN-1", _CW.replace(" No startup holdoff.", "") + " The tower fan command must be present. Startup holdoff of 10 min: the pump or chiller proof (else the run proof) must have been on at this sample and the previous one (the first sample of the series never counts).")
G("CW-OPT-1", _CW.replace(" No startup holdoff.", "") + " Startup holdoff of 10 min: the pump or chiller proof (else the run proof) must have been on at this sample and the previous one (the first sample of the series never counts).")
G("HP-1", "Compressor proof: the compressor status above 0.05, else the fan status, else the fan command, else unknown (not on). Startup holdoff of 10 min on that "
  "proof (on at this sample and the previous one; the first sample of the series never counts). The fan must also be on (the F term); with neither fan point bound the rule is not assessed.")
G("TRIM-1", "No fan test: any sample with the run proof on counts.",
  "Listed known difference: the SQL faults at a request count at or below the limit, the pandas twin only below it (`<` against `<=`).")
G("TRIM-3", "Plant proof: the first bound of pump status, chiller status, chilled-water flow and chilled-water pump command, else the run proof "
  "(unknown counts as on). Startup holdoff of 10 min on that proof (on at this sample and the previous one; the first sample never counts). "
  "The request count must be bound.")
G("TRIM-4", "Plant proof: the first bound of pump status, chiller status, chilled-water flow and chilled-water pump command, else the run proof "
  "(unknown counts as on). Startup holdoff of 10 min on that proof (on at this sample and the previous one; the first sample never counts). "
  "The request count must be bound.")

# ---------------------------------------------------------------- operation
G("SCHED-1", "Not gated by run proof; the fan status is part of the condition (the fan command is not used).")
G("SCHED-247", "Not gated by run proof; the running bit is part of the condition. Equipment whose proven time covers less than 90 % of the larger of "
  "the window and 24 h is reported not assessed.")
G("SCHED-MOTOR-OFFHRS", "Not gated by run proof; the motor proof is part of the condition. A sample with occupancy, zone share or motor proof unknown is not assessed.")
G("SHORT-CYCLE", "Not gated by run proof; the start count comes from the run status itself.",
  confirm="No confirmation delay: the counts already span the trailing hour.")
G("PID-HUNT-1", "The supply fan must be on (status above 0.05, else command above 0.05; with neither bound the fan state is unknown and the rule is not assessed), and, when "
  "`operating_mode_status` is bound, the mode must be above 0.05; "
  "a missing sample carries the last known mode for 1 h, then the sample is not assessed (no fault, not covered time).",
  "The SQL scores every bound output separately and ORs the results, as the pandas twin does.", confirm="No confirmation delay: the trailing window already spans one hour.")

# ---------------------------------------------------------------- VAV and FCU
G("VAV-1", "Not gated by run proof or by a fan test. Samples with no zone temperature are dropped (the previous sample is held across them).",
  "Listed known difference (null samples and out-of-range values); with no occupancy point bound both the SQL and the pandas twin report the zone not assessed.")
G("VAV-2", "Not gated by run proof or by a fan test.")
G("ZONE-CO2-HI", "Not gated by run proof or by a fan test. Samples with no CO2 reading are dropped (the previous sample is held across them).")
G("ZONE-RH", "Not gated by run proof. A zone humidity sample always counts; a return-air humidity sample counts only while the supply fan is on "
  "(its status above 0.05, else its command above 0.5; with neither point bound the fan is not proven and the sample does not count). Samples with no humidity are dropped.")
G("ZONE-TEMP-SP", "Not gated by run proof or by a fan test. Samples with no zone temperature are dropped (the previous sample is held across them).")
G("VAV-3", FAN_1 + " The airflow point must be bound.")
G("VAV-4", "The supply fan must be on: its status above 0.05, else its command above 0.05 (`FAN_ON_MIN`); with no fan point, an airflow above 23.6 L/s (the 50 CFM proof) counts as running, and no airflow is not running. "
  "When `operating_mode_status` is bound the mode must be above 0.05; a missing sample carries the last known mode for 1 h, then the sample is not assessed (no fault, not covered time).",
  "After a gate break (fan off, mode off or unknown) the SQL restarts the sustain time and the pandas twin does not (#1959).",
  confirm="Two stages: the condition must first hold without interruption for the sustain time H (`sustain_hours`, default 1.5 h); "
          "the sustained state must then hold a further 15 min (fixed, not a tuning parameter). A data gap longer than one hour restarts both counts.")
G("VAV-5", FAN_1)
G("VAV-6", "Operating-mode gate: when the cooling operating mode status is bound it must be above 0.05, else the sample does not count; unbound counts as on. " + NO_FAN, "The pandas twin also requires the supply fan to be on.")
G("VAV-7", "The supply fan must be on: its status above 0.05, else its command above 0.05 (`FAN_ON_MIN`); with no fan point, an airflow above 23.6 L/s (the 50 CFM proof) counts as running, and no airflow is not running.")
G("VAV-AHU-LEAVE", f"{FAN_1} {HOLD_FAN}")
G("VAV-REHEAT-LEAK", FAN_1 + " The airflow point must be bound.")
G("VAV-REHEAT", f"{FAN_1} {HOLD_FAN}")
_FCU = "The fan must be on: its status above 0.05, else its command above 0.05 (`FAN_ON_MIN`); with neither point bound the sample does not count."
for _r in ("FCU-CLG-COIL", "FCU-CO2-DAMPER", "FCU-DAMPER-POS", "FCU-HTG-COIL", "FCU-VALVE-PASS-HTG"):
    G(_r, _FCU + " Not gated by run proof.")
G("FCU-VALVE-PASS-CLG", _FCU + " Not gated by run proof.",
  "Listed known difference: the pandas quality layer drops out-of-range zone temperatures that the SQL scores as given.")
G("FCU-DEADBAND", NOT_GATED, confirm="No confirmation delay: the rule adds up the time the condition is true.")
G("FCU-MODE-CYCLE", NOT_GATED, confirm="No confirmation delay: every sample after the count reaches the limit is fault time.")
G("FCU-SENSOR-NULL", NOT_GATED, confirm="No confirmation delay: a window-level rule.")

# ---------------------------------------------------------------- sensors, cross-sensor, weather
_EN = ("A sensor sample counts only while the equipment is energized: the latest run proof at or before the sample, at most 1 h old, is on.")
G("SV-RANGE", _EN, confirm="A fault is reported only after the reading has stayed out of range for **5 min** (the default `confirm_min`); "
  "a data gap longer than 30 min ends the episode, and only its first 30 min count.")
G("SV-SPIKE", _EN + " The sensor must be energized in at least 5 % of its samples.",
  confirm="A fault is reported only after the condition has held for **5 min** (the default `confirm_min`); a gap longer than 30 min ends the episode.")
G("SV-FLATLINE", _EN, confirm="The series must be flat across the whole window H, with no gap longer than 30 min inside it; a flagged sample is then "
  "confirmed after a further 5 min (fixed).")
G("SV-RATE", _EN, "Listed known difference: the pandas twin uses separate startup, steady and shutdown rate profiles with median and persistence logic; "
  "the SQL has the one steady limit and the two-interval test.",
  confirm="A fault is reported only after the condition has held for **10 min** (the default `confirm_min`); a data gap longer than one hour ends the episode.")
G("SV-STALE", "Not gated by run proof: data must arrive whether or not the equipment runs.",
  confirm="No confirmation delay: the threshold is itself the wait. Only the part of a gap beyond the threshold is fault time.")
G("XS-CLIP", "Not gated by run proof. Static pressure and airflow samples count only while the fan runs (status above 0.05, else command above 0.05, "
  "else run proof above 0.05); CO2 always counts.", confirm="No confirmation delay (`confirm_min` 0).")
G("XS-COPY", "Not gated by run proof or by a fan test.")
G("XS-MIX", "The supply fan must be on: its status above 0.05, else its command above 0.05; with neither point bound the fan is assumed on.")
G("WX-1", NOT_GATED)
