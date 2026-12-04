"""Gating text of the parity notebooks: what the shipped SQL (pack-postgres.json) does before a sample can count, per rule.

``gate`` describes the SQL only. ``pdiff`` names, in one sentence, where the pandas twin gates differently. ``confirm`` replaces the
generic confirmation sentence when the SQL confirms in its own way. The generator adds the run-proof sentence for rules the catalog
marks as gated, and checks that every rule whose SQL has a startup holdoff (``startup_ok``) or a mode delay (``mode_stable``) says so here.
"""
GATE: dict = {}


def G(rid, gate, pdiff="", confirm=None):
    GATE[rid] = dict(gate=gate, pdiff=pdiff, confirm=confirm)


# ---------------------------------------------------------------- shared phrases (SQL)
FAN_1 = ("The supply fan must be on: its status above 0.05, else its command above 0.5; with neither point bound the fan is assumed on.")
FAN_0 = ("The supply fan must be on: its status above 0.05, else its command above 0.5; with neither point bound the sample does not count.")
HOLD_FAN = ("Startup holdoff of 10 min: the fan must also have been on at the previous sample, and the first sample of the series never counts.")
MODE = ("Guideline 36 mode delay: the fan must also have been on at the previous sample (10 min).")
COV = "If the fan is on in less than 5 % of the samples, the rule reports 0 fault hours."
NO_FAN = "No fan test: any sample counts."
NOT_GATED = "Not gated by run proof or by a fan test."
P_HOLD = ("The pandas twin also skips the first 10 min after each start (2 samples), which the SQL does not; "
          "this is not a listed known difference.")

# ---------------------------------------------------------------- AHU air side
G("AHU-DUCTHI", "Not gated by run proof. The fan state is the status above 0.05, else the command above 0.5; with neither point bound the fan state is "
  "unknown and the pressure itself must prove the fan runs (the third case of the equation).")
G("AHU-SATDEV", f"{FAN_0} {HOLD_FAN}")
G("AHU-SIMUL", FAN_1)
G("CMD-1", "Not gated by run proof or by the fan: the command/status mismatch is itself the signal. Both points must be present at the sample.")
G("COIL-PERF", FAN_1)
G("FILTER-LOAD", "The supply fan must be on: its status above 0.05, else its command above 0.01; with neither point bound the fan is assumed on. "
  f"{HOLD_FAN}")
G("VLV-1", FAN_1)
G("DMP-1", FAN_1, "The pandas twin also lets a damper command above 1 % stand in for a fan signal.")

# ---------------------------------------------------------------- Guideline 36 FC1-FC15
for _r in ("FC1", "FC2", "FC10", "FC11", "FC12", "FC13-SAT-HIGH"):
    G(_r, f"{FAN_1} {MODE} {COV}")
for _r in ("FC3", "FC8", "FC9"):
    G(_r, f"{FAN_1} {MODE} {HOLD_FAN} {COV}")
G("FC5", f"{FAN_1} {MODE} {HOLD_FAN} {COV}")
G("FC6", f"{FAN_1} {MODE} The first sample of the series never counts. The supply fan command must also be bound. {COV}",
  "The pandas twin clips a negative estimated outdoor-air fraction to 0 before the comparison; the SQL uses the raw fraction.")
G("FC4", "Only run-proven samples enter the state sequence. The fan value (its status above 0.05 counts as 1, else its command) must be at least 0.5, "
  "otherwise the sample is the fan-off state, which is never counted as an entry. No mode delay or startup holdoff. " + COV)
G("FC7", "No mode delay or startup holdoff. The fan value (its status above 0.05 counts as 1, else its command, else 0) must be above 0.5 at the sample. " + COV,
  P_HOLD)
G("FC14", f"{FAN_1} {MODE} The supply fan command must also be at least 0.5 (an unbound command counts as 0). {COV}",
  "Listed known difference: the pandas twin uses a different fan proof and also names the inactive states (economizer open with the valve "
  "below its limit, or cooling on with the damper at minimum or full), with a signed inlet-minus-outlet drop instead of the absolute difference.")
G("FC15", f"{FAN_1} {MODE} The supply fan command must also be at least 0.5 (an unbound command counts as 0). {COV}",
  "Not a listed difference: the pandas twin uses a signed inlet-minus-outlet drop and its own inactive-state list instead of "
  "'both valves at most 1 %', so the two engines can disagree on a real coil (see the review notes).")

# ---------------------------------------------------------------- economizer and outdoor air
G("ECON-1", "The supply fan must be on: its command above 0.01, else its status above 0.5; with neither bound the sample does not count. No startup holdoff.",
  "The pandas twin checks the fan status before the command and skips the first 10 min after each fan start.")
G("ECON-2", NO_FAN, "The pandas twin also requires the supply fan to be on.")
G("ECON-3", f"{FAN_1} {HOLD_FAN}")
G("ECON-4", f"{FAN_1} {HOLD_FAN}")
G("ECON-5", f"{FAN_1} An unbound heating valve counts as 0 %.", P_HOLD)
G("ECON-6", FAN_1, P_HOLD)
G("ECON-7", f"{FAN_1} {HOLD_FAN}")
G("OA-1", f"{FAN_1} {HOLD_FAN}")
G("OAT-METEO", NOT_GATED, "Listed known difference: the SQL takes the weather value from the equipment's web weather column, else from the weather table "
  "(as-of within 25 min); the pandas twin resolves its own web columns.")
G("RESET-1", FAN_1)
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
G("CHW-3", _CHW_PROOF,
  "The pandas twin also requires a chilled-water pump command above 0.01 and skips the first 10 min after each start.")
G("CHW-4", _CHW_PROOF.replace("chilled-water flow (above 0.063 L/s), ", "") + " The pump command must also be at least 0.5.",
  "The pandas twin uses 0.87 as 'pump at maximum' (`pump_hi`), not 0.5.")
G("CHW-NOLOAD-1", "Not gated by run proof; the running proof is part of the condition. Equipment with neither satisfaction signal is reported not assessed.",
  "Listed known difference: the pandas twin proves the chiller from typed mechanical-proof roles (status, current, power) instead of "
  "the status-or-command test above.")
_CW = ("Plant proof: the first bound of pump status, chiller status, chilled-water flow (above 0.063 L/s) and chilled-water pump command (above 0.5) "
       "must be on; with none bound the sample counts. No startup holdoff.")
G("CW-APR-1", _CW + " The tower fan command must be present.",
  "Listed known difference: the pandas twin skips the first 10 min after each plant start.")
G("CW-FAN-1", _CW + " The tower fan command must be present.",
  "Listed known difference: the pandas twin skips the first 10 min after each plant start.")
G("CW-OPT-1", _CW, P_HOLD)
G("HP-1", "Compressor proof: the compressor status above 0.05, else the fan status, else the fan command, else assumed on. Startup holdoff of 10 min on that "
  "proof (on at this sample and the previous one; the first sample of the series never counts). The fan must also be on (the F term).")
G("TRIM-1", "No fan test: any sample with the run proof on counts.",
  "Listed known difference: the pandas twin also requires the supply fan to be proven on.")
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
G("PID-HUNT-1", "The supply fan must be on (status above 0.05, else command above 0.5; assumed on when neither is bound), and, when "
  "`operating_mode_status` is bound, the mode must be above 0.05.",
  "Not a listed difference: the pandas twin scores every bound output separately and ORs the results, while the SQL follows one blended series "
  "(see the note above).", confirm="No confirmation delay: the trailing window already spans one hour.")

# ---------------------------------------------------------------- VAV and FCU
G("VAV-1", "Not gated by run proof or by a fan test. Samples with no zone temperature are dropped (the previous sample is held across them).",
  "Listed known difference (null samples and out-of-range values); in addition the pandas twin reports not assessed when no occupancy point "
  "is bound, where the SQL treats the zone as occupied.")
G("VAV-2", "Not gated by run proof or by a fan test.")
G("VAV-3", FAN_1 + " The airflow point must be bound.")
G("VAV-4", FAN_1,
  confirm="Two stages: the condition must first hold without interruption for the sustain time H (`sustain_hours`, default 1.5 h); "
          "the sustained state must then hold a further 15 min (fixed, not a tuning parameter). A data gap longer than one hour restarts both counts.")
G("VAV-5", FAN_1)
G("VAV-6", NO_FAN, "The pandas twin also requires the supply fan to be on.")
G("VAV-7", FAN_1, "Not a listed difference: the pandas below-minimum branch does not require the airflow to be above the air-flowing limit, "
  "so a box reading near zero flow below its minimum faults in pandas only.")
G("VAV-AHU-LEAVE", f"{FAN_1} {HOLD_FAN}")
G("VAV-REHEAT", FAN_1, "Listed known difference: the pandas twin skips the first 10 min after each fan start.")
_FCU = "The fan must be on: its status above 0.05, else its command above 0.5; with neither point bound the sample does not count."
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
G("XS-CLIP", "Not gated by run proof. Static pressure and airflow samples count only while the fan runs (status above 0.05, else command above 0.01, "
  "else run proof above 0.05); CO2 always counts.", confirm="No confirmation delay (`confirm_min` 0).")
G("XS-COPY", "Not gated by run proof or by a fan test.")
G("XS-MIX", "The supply fan must be on: its status above 0.05, else its command above 0.01; with neither point bound the fan is assumed on.")
G("WX-1", NOT_GATED)
