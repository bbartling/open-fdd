"""Fault-rule text, part B: central plant (chilled water, condenser water, hot water, heat pump), operation (schedules, cycling, hunting), outdoor-air checks."""
from open_fdd.notebook.rule_math_a import MATH, R  # noqa: F401  (R fills the shared MATH dict)

# ---------------------------------------------------------------- chilled water and condenser water
R("CHW-1",
  "The chilled-water return should be several kelvin warmer than the supply. A small temperature difference (low delta-T) forces more pumping and lowers chiller efficiency; it points to bypassing, three-way valves or over-pumped coils.",
  r"""c(t)=T_{chwr}(t)-T_{chws}(t)<\Delta T_{min}""",
  [("T_{chws}, T_{chwr}", "chilled-water supply and return temperature, degC"), (r"\Delta T_{min}", "minimum delta-T", "min_dt")])

R("CHW-2",
  "When the chilled-water pumps run at maximum speed the differential pressure should reach its setpoint. A shortfall means the plant cannot deliver the flow the building asks for: undersized pump, strainer fouling or a failed pump.",
  r"""c(t)=u_{pump}(t)\ge 0.5\ \land\ \Delta P(t)<\Delta P_{sp}(t)-m""",
  [(r"\Delta P, \Delta P_{sp}", "chilled-water differential pressure and its setpoint, Pa"), ("u_{pump}", "chilled-water pump command, 0-1; 0.5 is the fixed 'pump at maximum' limit of the SQL"), ("m", "pressure margin", "dp_margin")])

R("CHW-3",
  "The chilled-water supply temperature should stay within a band around its setpoint. Drifting outside it means the chillers are not holding the plant setpoint, or the sensor is wrong.",
  r"""c(t)=\lvert T_{chws}(t)-T_{chws,sp}(t)\rvert>b""",
  [("T_{chws}, T_{chws,sp}", "chilled-water supply temperature and setpoint, degC"), ("b", "setpoint band", "sp_band")])

R("CHW-4",
  "High flow while the pumps run at maximum means the plant is pushed beyond its design flow, typically from open bypass or valves stuck open.",
  r"""c(t)=u_{pump}(t)\ge 0.5\ \land\ \dot V(t)>\dot V_{hi}""",
  [(r"\dot V", "chilled-water volume flow, L/s"), ("u_{pump}", "chilled-water pump command, 0-1; 0.5 is the fixed 'pump at maximum' limit of the SQL"), (r"\dot V_{hi}", "high flow limit", "flow_hi")])

R("CHW-NOLOAD-1",
  "A chiller that is running while the building is already satisfied wastes energy. The rule needs a proof that the chiller plant runs and a signal that the zones or the air handlers have no remaining load.",
  r"""c(t)=R(t)\ \land\ S(t)>0.5""",
  [("R", "plant running: chiller status, chiller command, chilled-water pump status or chilled-water pump command above 0.05 (any one; unbound points count as off; with none of them bound the sample does not count)"),
   ("S", "load satisfied: `zone_load_satisfied_status` when bound, else `air_handling_unit_load_satisfied_status`, 0/1")],
  note="Without either load-satisfaction point the rule reports not assessed.")

R("TRIM-4",
  "In a trim-and-respond plant the supply setpoint should rise when few zones ask for more cooling. A cold supply with almost no requests means the reset is not working and the chillers run harder than needed. The rule is an advisory.",
  r"""c(t)=T_{chws}(t)<T_{lo}\ \land\ \Sigma_{req}(t)\le r_{lo}""",
  [("T_{chws}", "chilled-water supply temperature, degC"), (r"\Sigma_{req}", "chilled-water reset request count from the zones (must be bound)"), ("T_{lo}", "cold supply limit", "chw_lo"), ("r_{lo}", "request limit", "request_lo")])

R("CW-OPT-1",
  "A cooling tower cannot cool water below the wet-bulb temperature plus its approach. Condenser water that is much colder means the tower is over-cooled (wasted fan energy) or the temperature or weather inputs are off.",
  r"""c(t)=T_{cws}(t)<T_{wb}(t)+a-s""",
  [("T_{cws}", "condenser-water supply temperature, degC"), ("T_{wb}", "web wet-bulb temperature, degC"), ("a", "design approach", "cw_approach"), ("s", "slack below target", "cw_slack")])

R("CW-APR-1",
  "With the tower fans at full speed the leaving water should be close to the wet-bulb temperature. A large gap (the approach) means the tower is degraded, or the wet-bulb or condenser-water sensor is wrong.",
  r"""c(t)=u_{fan}(t)\ge 0.5\ \land\ T_{cws}(t)-T_{wb}(t)>a_{max}""",
  [("T_{cws}, T_{wb}", "condenser-water supply and web wet-bulb temperature, degC"), ("u_{fan}", "tower fan command, 0-1 (full speed)"), ("a_{max}", "maximum approach at full fan", "approach_max")])

R("CW-FAN-1",
  "Fans at full speed while the condenser water is far above wet-bulb plus the design approach are chasing a temperature the tower cannot reach: the fan energy is wasted.",
  r"""c(t)=u_{fan}(t)\ge 0.5\ \land\ T_{cws}(t)>T_{wb}(t)+a+e""",
  [("T_{cws}, T_{wb}", "condenser-water supply and web wet-bulb temperature, degC"), ("u_{fan}", "tower fan command, 0-1"), ("a", "design approach", "cw_approach"), ("e", "excess beyond the approach", "excess_beyond_approach")])

# ---------------------------------------------------------------- hot water and heat pumps
R("HW-OAT-1",
  "A hot-water plant should be off when it is warm outside. Heating that runs above the outdoor-temperature cutoff wastes fuel and often hides a missing lockout.",
  r"""c(t)=T_{wx}(t)>T_{max}\ \land\ \big(s_{pump}(t)>0.05\ \lor\ T_{hws}(t)>T_{on}\big)""",
  [("T_{wx}", "web outdoor dry-bulb (equipment weather column, else the site weather table within 25 min), degC"), ("s_{pump}", "hot-water pump status, 0/1"), ("T_{hws}", "hot-water supply temperature, degC"), ("T_{max}", "outdoor cutoff", "hw_oat_min"), ("T_{on}", "supply temperature that proves the plant is on", "hw_on_min")])

R("TRIM-3",
  "The hot-water supply setpoint should fall when few zones ask for more heat. A hot supply with almost no requests means the reset is not working and the boilers run harder than needed. The rule is an advisory.",
  r"""c(t)=T_{hws}(t)>T_{hi}\ \land\ \Sigma_{req}(t)\le r_{lo}""",
  [("T_{hws}", "hot-water supply temperature, degC"), (r"\Sigma_{req}", "hot-water reset request count from the zones (must be bound)"), ("T_{hi}", "hot supply limit", "hwst_hi"), ("r_{lo}", "request limit", "request_lo")])

R("HP-1",
  "In heating mode the heat pump should blow warm air. Cold discharge while the zone is cold and the fan runs means a failed compressor, refrigerant problem or reversing valve fault.",
  r"""c(t)=F(t)\ \land\ T_z(t)<T_{cold}\ \land\ T_{sa}(t)<T_{min}""",
  [("T_z, T_{sa}", "zone and discharge air temperature, degC"), ("F", "fan on"), ("T_{cold}", "zone cold limit", "zone_cold"), ("T_{min}", "minimum discharge temperature", "min_sat")])

# ---------------------------------------------------------------- operation: schedules, cycling, hunting
R("SCHED-1",
  "A fan running while the building is unoccupied and the zone is already comfortable is wasted runtime: the schedule or optimal start is set too early. Without a zone temperature the rule flags any unoccupied fan runtime.",
  r"""c(t)=U(t)\ \land\ s(t)>0.05\ \land\ \big(T_z\ \text{unknown}\ \lor\ T_{lo}\le T_z(t)\le T_{hi}\big)""",
  [("U", "unoccupied: occupancy label (unoccupied, off, night, setback, ...) or numeric value at most 0.05"), ("s", "supply fan status, 0/1"), ("T_z", "zone air temperature, degC"),
   ("T_{lo}", "comfort low", "comfort_low"), ("T_{hi}", "comfort high", "comfort_high")])

R("SCHED-247",
  "Fans and pumps that run nearly all of the time, without any off period, usually have lost their schedule. The rule looks at the whole window, not at single samples.",
  r"""c(t)=\mathbb{1}\big[x(t)=1\big]\cdot\mathbb{1}\Big[100\,\frac{T_{on}}{T_{on}+T_{off}}\ge p\Big]""",
  [("x", "running bit: the first bound of supply fan, pump, chilled-water pump, chiller and compressor status and chiller current (above 0.05), else tower fan command (above 0.5), supply fan command (above 0.05) and chilled-water pump command (above 0.5)"),
   ("T_{on}, T_{off}", "on and off time over the window, s (each sample holds until the next, at most 1 h)"), ("p", "always-on share", "always_on_pct")],
  note="Assessed only when the known on and off time covers at least 90 % of the larger of the window and 24 h; otherwise the rule reports not assessed.")

R("SCHED-MOTOR-OFFHRS",
  "A motor that runs while the building is unoccupied and the zones are already satisfied is wasted runtime. The zone-satisfied share is supplied by the FDD hook from the zone temperatures.",
  r"""c(t)=U(t)\ \land\ x(t)=1\ \land\ z(t)\ge 100\,f_{min}""",
  [("U", "unoccupied: occupancy label (unoccupied, off, night, setback, ...) or numeric value at most 0.05"),
   ("x", "motor on: the first bound of supply fan, pump, chilled-water pump, chiller and compressor status (above 0.05), else supply fan command (above 0.05), then chilled-water pump, condenser-water pump and tower fan command (above 0.5)"),
   ("z", "share of zones satisfied, %"), ("f_{min}", "required satisfied fraction, 0-1", "zone_sat_fraction")])

R("SHORT-CYCLE",
  "Equipment that starts too often, or runs only briefly each time, wears out and wastes energy. The rule counts starts from the run proof over the trailing hour.",
  r"""c(t)=N_{start}(t)>N_{max}\ \lor\ N_{short}(t)\ge N_{min}""",
  [("v", "run proof, chosen per equipment: the first of boiler, compressor and chiller status, chiller current above 5 A and chiller power above 1 kW that is ever above 0.05 in the window, else the first one bound; at most 0.05 is off, at least 0.95 is on"),
   ("N_{start}", "starts in the trailing hour (t - 1 h, t]"), ("N_{short}", "completed on-periods in the trailing hour whose on-time is below the minimum"), ("N_{max}", "allowed starts per hour", "max_starts_per_hour"),
   ("N_{min}", "short cycles that trigger the fault", "min_short_cycles"), ("t_{on}", "minimum on-time that separates a short cycle", "min_on_seconds")],
  note="A trailing hour that contains a sample interval longer than 15 min cannot resolve cycles: it is not counted as covered unless it already faults. Equipment with none of the proof points is reported not assessed.")

R("PID-HUNT-1",
  "A control output (damper or valve, 0-100 %) that swings back and forth repeatedly indicates a hunting control loop. It wears actuators and wastes energy; it is a suspicion, not proof that the tuning is wrong.",
  r"""c(t)=S(t)\ge S_{min}\ \land\ TV(t)\ge TV_{min}\ \land\ \frac{TV(t)}{2S(t)}\ge n_{min}\ \land\ N_{rev}(t)\ge N_{rev,min}""",
  [("y", "one control output, scored on its own: the outdoor-air damper command, the cooling valve command, the heating valve command or the damper position, %. Each bound output is tested separately and the results are ORed"),
   ("S", "span (maximum minus minimum) of y over the trailing window, %"), ("TV", "total variation: sum of absolute sample changes of y (changes below the 1 % deadband are ignored), %"),
   ("N_{rev}", "direction reversals of y in the window"), ("S_{min}", "minimum span", "minimum_span_pct"), ("TV_{min}", "minimum total variation", "total_variation_fault_pct"),
   ("n_{min}", "minimum equivalent cycles", "minimum_equivalent_cycles"), ("N_{rev,min}", "minimum reversals", "minimum_reversals"), ("W", "window length (12 samples at 5-minute data)", "window_hours")],
  note="At least 10 of the 12 window samples (80 %) must be present. A sample is a fault when any one bound output is hunting.")

# ---------------------------------------------------------------- outdoor air and reset
R("MECH-OAT-1",
  "Below about 15.6 degC outdoors, free cooling should do the work. Proven compressor or chiller cooling at those temperatures is outside the intended operating band.",
  r"""c(t)=T_{wx}(t)<T_{max}\ \land\ M(t)""",
  [("T_{wx}", "web outdoor dry-bulb (equipment weather column, else the site weather table within 25 min), degC"), ("M", "mechanical cooling proven. One proof is chosen per equipment: the first of compressor status (above 0.05), chiller status (above 0.05), chiller current (above 5 A) and chiller power (above 1 kW) that is ever on in the window, else the first one bound"), ("T_{max}", "outdoor limit", "mech_oat_max")])

R("OA-1",
  "A low estimated outdoor-air fraction means too little fresh air, with a lower limit set by the ventilation design. Estimated from the mixed, return and outdoor temperatures when they differ enough.",
  r"""c(t)=\lvert T_{ra}-T_{oa}\rvert>g\ \land\ f(t)<f_{min},\qquad f=100\,\frac{T_{ma}-T_{ra}}{T_{oa}-T_{ra}}""",
  [("T_{ma}, T_{ra}, T_{oa}", "mixed, return and outdoor air temperature, degC"), ("f", "estimated outdoor-air fraction, %"), ("f_{min}", "minimum outdoor-air fraction", "min_oa_frac"), ("g", "minimum |return - outdoor|", "oat_rat_guard")])

R("OAT-METEO",
  "The building's outdoor-air sensor should read about the same as the weather service. A large difference means a sensor in the sun or a draft, a wrong mapping or a stale weather feed.",
  r"""c(t)=\big\lvert T_{oa}(t)-T_{wx}(\tau(t))\big\rvert>\varepsilon""",
  [("T_{oa}", "building outdoor-air sensor, degC"), (r"T_{wx}(\tau)", "latest web dry-bulb temperature at or before t, within the weather cadence (20 min) plus a 5 min margin"), (r"\varepsilon", "allowed difference", "oat_err")])

R("RESET-1",
  "A supply-air-temperature reset moves the setpoint with the outdoor temperature. This rule compares the setpoint with a straight reset line (the reference supply setpoint plus the slope times the outdoor deviation from the reference) and flags a setpoint that does not follow it.",
  r"""c(t)=\Big\lvert T_{sp}(t)-\big[T_{ref}+s\,(T_{oa}(t)-T_{oa,ref})\big]\Big\rvert>\varepsilon""",
  [("T_{sp}", "supply air temperature setpoint, degC"), ("T_{oa}", "outdoor air temperature, degC"), ("T_{ref}", "supply setpoint at the reference outdoor temperature", "reset_sat_at_ref"),
   ("T_{oa,ref}", "reference outdoor temperature", "reset_oat_ref"), ("s", "reset slope, K per K (the parameter is in %)", "reset_slope"), (r"\varepsilon", "allowed error", "reset_err")])
