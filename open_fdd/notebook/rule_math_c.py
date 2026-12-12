"""Fault-rule text, part C: VAV, FCU, sensor validation, weather and utility, summary metrics, trim advisories, cooling valve leakage."""
from open_fdd.notebook.rule_math_a import unused  # noqa: F401
from open_fdd.notebook.rule_math_b import MATH, R  # noqa: F401

# ---------------------------------------------------------------- VAV
R("VAV-1",
  "The zone temperature should stay inside the comfort band while the zone is occupied. Unoccupied setback is checked by VAV-2.",
  r"""c(t)=O(t)\ \land\ \big(T_z(t)<T_{lo}\ \lor\ T_z(t)>T_{hi}\big)""",
  [("T_z", "zone air temperature, degC"), ("O", "occupied: true unless the occupancy point says unoccupied (an unoccupied label such as unoccupied, off, night or setback, or a numeric value of 0.05 or less); an unknown occupancy sample counts as occupied; with no occupancy point bound the equipment is not assessed"),
   ("T_{lo}", "comfort low", "zone_t_lo"), ("T_{hi}", "comfort high", "zone_t_hi")],
  note="With `require_occupied` set to 0 the occupancy test is skipped and every sample is scored.")

R("ZONE-CO2-HI",
  "Carbon dioxide that stays high in an occupied zone is a common sign of too little ventilation per person. The default level is an indicator in the spirit of ASHRAE 62.1 practice (about 700 ppm above a typical outdoor level), not a 62.1 limit; set it per site.",
  r"""c(t)=O(t)\ \land\ \mathrm{CO_2}(t)>C_{hi}""",
  [(r"\mathrm{CO_2}", "zone carbon dioxide, ppm"), ("O", "occupied: true unless the occupancy point says unoccupied (an unoccupied label such as unoccupied, off, night or setback, or a numeric value of 0.05 or less); an unknown occupancy sample counts as occupied; with no occupancy point bound the equipment is not assessed"),
   ("C_{hi}", "high CO2 limit", "co2_high_ppm")],
  note="A sample with no CO2 reading is unknown: it is neither a fault nor covered time. With `require_occupied` set to 0 the occupancy test is skipped.")

R("ZONE-RH",
  "Relative humidity outside a band in an occupied space risks comfort, mold (too high) and static or dry air (too low). 30 to 60 %RH is a commonly used range; healthcare spaces follow ASHRAE 170 and differ, so tune the band per site.",
  r"""c(t)=O(t)\ \land\ J(t)\ \land\ \big(\phi(t)<\phi_{lo}\ \lor\ \phi(t)>\phi_{hi}\big)""",
  [(r"\phi", "relative humidity, %RH: the zone humidity when bound, else the return-air humidity of an air handler"), ("O", "occupied: true unless the occupancy point says unoccupied (an unoccupied label such as unoccupied, off, night or setback, or a numeric value of 0.05 or less); an unknown occupancy sample counts as occupied; with no occupancy point bound the equipment is not assessed"),
   ("J", "judged: always for a zone humidity sample; for a return-air sample only while the supply fan is on (status above 0.05, else command above 0.5; no fan point means not on)"),
   (r"\phi_{lo}", "humidity low", "rh_lo"), (r"\phi_{hi}", "humidity high", "rh_hi")],
  note="A sample with no humidity reading is unknown, never a fault. With `require_occupied` set to 0 the occupancy test is skipped.")

R("ZONE-TEMP-SP",
  "A zone that sits well away from its own setpoint while occupied is not being conditioned: the plant, the box or the sensor has a problem. VAV-1 scores a fixed comfort band; this rule scores the miss against the zone's cooling and heating setpoints, so a setback-aware or reset setpoint is respected. ASHRAE 55 sets the comfort range.",
  r"""c(t)=O(t)\ \land\ \big(T_z(t)>T_{clg}(t)+\delta\ \lor\ T_z(t)<T_{htg}(t)-\delta\big)""",
  [("T_z", "zone air temperature, degC"), ("O", "occupied: true unless the occupancy point says unoccupied (an unoccupied label such as unoccupied, off, night or setback, or a numeric value of 0.05 or less); an unknown occupancy sample counts as occupied; with no occupancy point bound the equipment is not assessed"),
   ("T_{clg}, T_{htg}", "zone cooling and heating air temperature setpoints, degC; a side with no setpoint of its own uses the single zone air temperature setpoint, and a side with neither is not judged"),
   (r"\delta", "tolerance beyond the setpoint, K", "temp_tol")],
  note="A sample with no zone temperature is unknown, never a fault. With `require_occupied` set to 0 the occupancy test is skipped.")

R("VAV-2",
  "At night the zone should drop to its heating setback. A zone that stays warm while unoccupied wastes heating energy or reveals a stuck damper or reheat valve.",
  r"""c(t)=U(t)\ \land\ T_z(t)>T_{sb}""",
  [("T_z", "zone air temperature, degC"), ("U", "unoccupied: occupancy label (unoccupied, off, night, setback, ...) or numeric value at most 0.05"), ("T_{sb}", "setback limit", "setback_hi")])

R("VAV-3",
  "Reheating the supply air on a hot day is wasted energy: it points to an overcooled supply, a bad zone setpoint or a leaking reheat valve.",
  r"""c(t)=\dot V(t)>q_{on}\ \land\ T_{oa}(t)>T_{hot}\ \land\ h(t)>h_{max}""",
  [(r"\dot V", "box airflow, L/s"), ("T_{oa}", "outdoor air temperature, degC"), ("h", "reheat valve command, %"), ("q_{on}", "air-flowing limit (the airflow point must be bound)", "flow_on_min"),
   ("T_{hot}", "warm-weather outdoor limit", "reheat_oat"), ("h_{max}", "reheat valve limit", "reheat_pct")])

R("VAV-4",
  "A damper that never leaves the fully open position cannot control the zone. Stuck-open dampers over-ventilate or waste fan energy and are reported only after the damper has stayed open for a long time.",
  r"""c(t)=\dot V(t)>q_{on}\ \land\ d(t)>d_{open}\quad\text{held without interruption for}\ H""",
  [("d", "VAV damper position, %"), (r"\dot V", "box airflow, L/s (an unbound airflow counts as 0)"), ("q_{on}", "air-flowing limit", "flow_on_min"), ("d_{open}", "fully open threshold", "full_open_pct"),
   ("H", "sustain time before the condition counts", "sustain_hours")])

R("VAV-5",
  "A closed damper should pass almost no air. Flow well above that while the damper is nearly shut means the airflow sensor reads high (biased) or the damper position feedback is wrong.",
  r"""c(t)=\dot V(t)>\dot V_{bias}\ \land\ d(t)<d_{closed}""",
  [(r"\dot V", "box airflow, L/s"), ("d", "damper position, %"), (r"\dot V_{bias}", "implausible flow", "flow_bias"), ("d_{closed}", "damper treated as closed", "damper_closed_max")])

R("VAV-6",
  "When it is cool outside the air handler can supply cool air, so reheat should not be open. Reheat while free cooling is available wastes heating and cooling energy.",
  r"""c(t)=C(t)\ \land\ T_{oa}(t)<T_{fc}\ \land\ h(t)>h_{max}""",
  [("T_{oa}", "outdoor air temperature, degC"), ("h", "terminal reheat valve command, %"), ("C", "cooling mode (`cooling_operating_mode_status` above 0.05; assumed true when unbound)"),
   ("T_{fc}", "free-cooling outdoor temperature", "free_cool_oat"), ("h_{max}", "reheat valve limit", "reheat_pct")])

R("VAV-7",
  "VAV boxes should modulate between their minimum and maximum airflow. Airflow that is below its minimum setpoint, or that stays flat at a high value, means the minimum is set too high, the damper does not modulate or the flow sensor is wrong.",
  r"""c(t)=\underbrace{\dot V<\dot V_{min,sp}}_{\text{below minimum}}\ \lor\ \underbrace{\sigma<\sigma_{max}\land\mu>\mu_{min}}_{\text{fixed high flow}}\ \lor\ \underbrace{\dot V_{min,sp}>\dot V_{hi}\land\sigma<\sigma_{max}}_{\text{minimum set too high}}""",
  [(r"\dot V", "box airflow, L/s"), (r"\dot V_{min,sp}", "airflow minimum setpoint, L/s (when mapped)"), (r"\sigma, \mu", "standard deviation and mean of the airflow over the trailing hour (at least 6 samples)"),
   (r"\sigma_{max}", "flat-flow standard deviation", "fixed_flow_max_std"), (r"\mu_{min}", "high-flow mean", "fixed_flow_min_mean"), (r"\dot V_{hi}", "excessive minimum setpoint", "high_min_flow_sp")],
  note="The below-minimum test has no airflow floor: a box starved below its minimum is the fault. The two stuck-flow branches need air moving (airflow above `flow_on_min`).",
  piecewise=True)

R("VAV-AHU-LEAVE",
  "A VAV box's discharge air should be near the air handler's supply temperature unless it reheats. A large difference points to a broken reheat, a bad sensor or a box that is out of control. Needs the VAV-to-AHU feed relationship.",
  r"""c(t)=\dot V(t)>q_{on}\ \land\ \big\lvert T_{box}(t)-T_{ahu}(t)\big\rvert>\Delta""",
  [("T_{box}", "VAV discharge air temperature, degC"), ("T_{ahu}", "parent air handler discharge air temperature (from the fedBy relationship), degC"), (r"\dot V", "box airflow, L/s"), ("q_{on}", "air-flowing limit (the airflow point must be bound)", "flow_on_min"), (r"\Delta", "allowed difference", "delta")])

R("VAV-REHEAT",
  "With the reheat valve open and air flowing, the box discharge should be warmer than the air arriving from the duct. No temperature rise means a stuck or failed reheat valve or coil.",
  r"""c(t)=\dot V(t)>q_{on}\ \land\ h(t)>h_{cmd}\ \land\ T_{dis}(t)-T_{in}(t)<\Delta T_{min}""",
  [("T_{dis}, T_{in}", "box discharge and inlet air temperature, degC"), ("h", "reheat valve command, %"), (r"\dot V", "box airflow, L/s"), ("q_{on}", "air-flowing limit (the airflow point must be bound)", "flow_on_min"),
   ("h_{cmd}", "reheat command that should heat", "reheat_cmd"), (r"\Delta T_{min}", "minimum temperature rise", "min_rise")])

R("VAV-REHEAT-LEAK",
  "With the reheat valve commanded shut and air flowing, the box discharge should be at the duct inlet temperature. Discharge warmer than the inlet by more than the tolerance means the reheat valve is leaking hot water. The same leaking-valve test as FC15 (air handler heating coil) and FCU-VALVE-PASS-HTG (fan coil).",
  r"""c(t)=\dot V(t)>q_{on}\ \land\ h(t)\le h_{max}\ \land\ T_{dis}(t)-T_{in}(t)>\varepsilon""",
  [("T_{dis}, T_{in}", "box discharge and inlet air temperature, degC"), ("h", "reheat valve command, %"), (r"\dot V", "box airflow, L/s"), ("q_{on}", "air-flowing limit (the airflow point must be bound)", "flow_on_min"),
   ("h_{max}", "highest command that still counts as shut", "htg_inactive_max"), (r"\varepsilon", "temperature rise that counts as a leak", "eps_rise")],
  note="An unbound or missing valve command, temperature or airflow is not assessed.")

# ---------------------------------------------------------------- FCU
R("FCU-SENSOR-NULL",
  "A zone setpoint with a zone temperature that is almost always missing means the zone sensor is unbound, offline or failed, and the unit controls blind.",
  r"""c(t)=\mathbb{1}\big[T_z(t)\ \text{missing}\big]\cdot\mathbb{1}\Big[100\,\frac{T_{null}}{T_{sp}}\ge n\Big]""",
  [("T_{sp}", "time with a zone setpoint present, s"), ("T_{null}", "time within T_{sp} with no zone temperature, s"), ("n", "null share that triggers the fault, %", "null_fraction")],
  note="A window-level rule: no confirmation delay.")

R("FCU-VALVE-PASS-HTG",
  "With both valves commanded shut the discharge air should be at about the zone temperature. Discharge much warmer than the zone means the heating valve is passing hot water.",
  r"""c(t)=F\ \land\ h\le 5\ \land\ k\le 5\ \land\ T_{sa}-T_z>\Delta""",
  [("T_{sa}, T_z", "discharge and zone air temperature, degC"), ("h, k", "heating and cooling valve commands, % (shut means at most 5 %)"), ("F", "fan on"), (r"\Delta", "pass-through temperature difference", "pass_delta")])

R("FCU-VALVE-PASS-CLG",
  "With both valves commanded shut the discharge air should be at about the zone temperature. Discharge much colder than the zone means the cooling valve is passing chilled water.",
  r"""c(t)=F\ \land\ h\le 5\ \land\ k\le 5\ \land\ T_z-T_{sa}>\Delta""",
  [("T_{sa}, T_z", "discharge and zone air temperature, degC"), ("h, k", "heating and cooling valve commands, % (shut means at most 5 %)"), ("F", "fan on"), (r"\Delta", "pass-through temperature difference", "pass_delta")])

R("FCU-HTG-COIL",
  "With the heating valve (almost) fully open the discharge air should be warmer than the zone by a clear margin. A small rise means the coil, valve or hot water supply is not delivering.",
  r"""c(t)=F\ \land\ h\ge v_{open}\ \land\ T_{sa}-T_z<\Delta T_{min}""",
  [("T_{sa}, T_z", "discharge and zone air temperature, degC"), ("h", "heating valve command, %"), ("F", "fan on"), ("v_{open}", "valve open threshold", "valve_open"), (r"\Delta T_{min}", "minimum rise", "coil_delta")])

R("FCU-CLG-COIL",
  "With the cooling valve (almost) fully open and heating shut, the discharge air should be colder than the zone. Discharge that is not colder means the cooling coil, valve or chilled water supply is not delivering.",
  r"""c(t)=F\ \land\ k\ge v_{open}\ \land\ h\le 5\ \land\ T_{sa}-T_z\ge 0""",
  [("T_{sa}, T_z", "discharge and zone air temperature, degC"), ("h, k", "heating and cooling valve commands, %"), ("F", "fan on"), ("v_{open}", "valve open threshold", "valve_open")])

R("FCU-DAMPER-POS",
  "The outdoor-air damper position feedback should follow its command. A damper that sits far below the command is stuck, disconnected or its feedback is wrong.",
  r"""c(t)=F\ \land\ d_{cmd}\ge c_{min}\ \land\ d_{cmd}-d_{pos}>e""",
  [("d_{cmd}, d_{pos}", "damper command and position feedback, %"), ("F", "fan on"), ("c_{min}", "commands below this are ignored", "command_min"), ("e", "allowed position error", "position_error")])

R("FCU-CO2-DAMPER",
  "High carbon dioxide means the zone needs more fresh air. If the outdoor-air damper stays nearly closed then, the zone is under-ventilated.",
  r"""c(t)=F\ \land\ 300\le \mathrm{CO_2}(t)\ \land\ \mathrm{CO_2}(t)>C_{hi}\ \land\ d_{cmd}(t)<d_{low}""",
  [(r"\mathrm{CO_2}", "zone carbon dioxide, ppm (readings below 300 ppm are invalid and ignored)"), ("d_{cmd}", "outdoor-air damper command, %"), ("F", "fan on"),
   ("C_{hi}", "high CO2 limit", "co2_high_ppm"), ("d_{low}", "low damper command", "damper_low")])

R("FCU-DEADBAND",
  "The cooling and heating setpoints need a gap between them. If the gap collapses the unit heats and cools against itself. The rule counts all time with a collapsed gap.",
  r"""c(t)=T_{clg,sp}(t)-T_{htg,sp}(t)<\Delta_{db}""",
  [("T_{clg,sp}, T_{htg,sp}", "zone cooling and heating air temperature setpoints, degC"), (r"\Delta_{db}", "minimum deadband", "deadband")],
  note="No confirmation delay: the rule adds up the time the condition is true.")

R("FCU-MODE-CYCLE",
  "A unit that keeps changing between heating and cooling wastes energy. The rule counts mode changes (heating valve vs cooling valve open) across the window and flags the time after the count reaches the limit.",
  r"""c(t)=m(t)\ne 0\ \land\ N_{chg}(t)\ge N_{min},\qquad m=\begin{cases}-1 & k>v_{mode}\\ +1 & h>v_{mode}\\ 0 & \text{otherwise}\end{cases}""",
  [("m", "mode: cooling -1, heating +1, idle 0 (cooling wins when both are open)"), ("N_{chg}(t)", "cumulative heating-to-cooling or cooling-to-heating changes up to t, idle samples skipped"),
   ("h, k", "heating and cooling valve commands, %"), ("v_{mode}", "valve open threshold", "mode_valve_min"), ("N_{min}", "mode changes that trigger the fault", "mode_changes")],
  piecewise=True)

# ---------------------------------------------------------------- weather and utility
R("WX-1",
  "Outdoor temperature cannot jump by many kelvin between samples. A jump means a bad weather feed, a sensor glitch or a wiring problem; the limit scales with the time between samples so a gap in the data does not trigger it.",
  r"""c(t)=\big\lvert T_{oa}(t)-T_{oa}(t^-)\big\rvert>L\cdot\max\!\Big(1,\ \frac{t-t^-}{300\,\mathrm{s}}\Big)""",
  [("T_{oa}(t^-)", "the previous outdoor air temperature sample, degC"), ("t-t^-", "time since that sample, s"), ("L", "spike limit per 5 min step", "spike_limit")])

R("UTIL-INTERVAL",
  "The building automation system's energy for each interval should match the utility meter. A mean absolute difference above the limit means a mapping, scaling or timing error on the BAS meter.",
  r"""c=\frac{1}{n}\sum_{i=1}^{n}\big\lvert E_{bas,i}-E_{util,i}\big\rvert>\mathrm{MAE}_{max}""",
  [("E_{bas,i}, E_{util,i}", "BAS and utility energy for interval i, kWh (BAS power is integrated when no energy point exists)"), (r"\mathrm{MAE}_{max}", "mean absolute error limit", "util_interval_mae")],
  note="A single window-level check: a fault reports 720 h (one month) of fault time. SQL only (no pandas twin).", kind="metric")

R("UTIL-MONTHLY",
  "The building automation system's monthly energy should agree with the utility bill. A large deviation points to missing BAS data, wrong scaling or an unmetered load.",
  r"""c_m=\mathbb{1}\Big[100\,\frac{\lvert E_{bas,m}-E_{util,m}\rvert}{E_{util,m}}>e_{max}\Big]\quad(E_{util,m}>0),\qquad \text{fault hours}=720\sum_m c_m""",
  [("E_{bas,m}, E_{util,m}", "BAS and utility energy for billing month m, kWh"), ("e_{max}", "allowed deviation, %", "util_pct_err")],
  note="Each bad month counts as 720 h. SQL only (no pandas twin).", kind="metric")

# ---------------------------------------------------------------- summary metrics
R("AVG-ZONE-TEMP",
  "A summary, not a fault: the average, minimum and maximum zone temperature per equipment over the window.",
  r"""\bar T_z=\frac{1}{n}\sum_{i=1}^{n}T_{z,i},\qquad T_{z,\min}=\min_i T_{z,i},\qquad T_{z,\max}=\max_i T_{z,i}""",
  [("T_{z,i}", "zone air temperature samples that are not null, degC")],
  note="A plain statistic with no threshold: `zone_t_lo` and `zone_t_hi` were retired for this rule, and a saved value is ignored.", kind="metric")

R("FAN-RUNTIME-HOURS",
  "A summary, not a fault: how many hours the supply fan was commanded on. Each sample holds the time until the next one; a gap longer than one hour counts as unknown.",
  r"""H_{fan}=\frac{1}{3600}\sum_i \Delta t_i\cdot\mathbb{1}\big[u_i>0.05\big]""",
  [("u_i", "supply fan command at sample i, 0-1"), (r"\Delta t_i", "time to the next sample, s (zero after a gap over 1 h)")], kind="metric")

R("FAULT-ELAPSED-HOURS",
  "A summary: hours the zone temperature was outside the comfort band, and their share of the covered time. It looks at the zone temperature only, not at other rules.",
  r"""H=\frac{1}{3600}\sum_i \Delta t_i\cdot\mathbb{1}\big[T_{z,i}<T_{lo}\ \lor\ T_{z,i}>T_{hi}\big],\qquad \mathrm{fault\_pct}=100\,\frac{H}{H_{covered}}""",
  [("T_{z,i}", "zone air temperature, degC"), (r"\Delta t_i", "time to the next sample, s (zero after a gap over 1 h)"), ("T_{lo}", "comfort low", "zone_t_lo"), ("T_{hi}", "comfort high", "zone_t_hi")], kind="metric")

R("ZONE-COMFORT-PCT",
  "A summary: the share of time the zone temperature stayed in the comfort band.",
  r"""\mathrm{comfort\_pct}=100\,\frac{\sum_i \Delta t_i\cdot\mathbb{1}\big[T_{lo}\le T_{z,i}\le T_{hi}\big]}{\sum_i \Delta t_i}""",
  [("T_{z,i}", "zone air temperature, degC"), (r"\Delta t_i", "time to the next sample, s (zero after a gap over 1 h)"), ("T_{lo}", "comfort low", "zone_t_lo"), ("T_{hi}", "comfort high", "zone_t_hi")], kind="metric")

# ---------------------------------------------------------------- trim, valve leakage
R("TRIM-1",
  "In a trim-and-respond duct static reset the setpoint should fall when no VAV box asks for more pressure. High static with almost no requests means the reset is not working and the fan runs harder than needed. The rule is an advisory.",
  r"""c(t)=P(t)>P_{hi}\ \land\ N_{req}(t)\le r_{lo}""",
  [("P", "duct static pressure (the setpoint when the sensor is missing), Pa"), ("N_{req}", "duct static reset request count (0 when not bound)"), ("P_{hi}", "high static limit", "duct_hi"), ("r_{lo}", "request limit", "request_lo")])

R("VLV-1",
  "A cooling valve commanded closed should leave the supply air unchanged. Supply air that is colder than its setpoint or than the mixed air means the valve is leaking chilled water.",
  r"""c(t)=k\le 5\ \land\ \big(T_{sa}<T_{sp}-\varepsilon\ \lor\ T_{sa}<T_{ma}-\delta\big)""",
  [("T_{sa}, T_{sp}, T_{ma}", "supply air temperature, its setpoint and the mixed air temperature, degC"), ("k", "cooling valve command, % (closed means at most 5 %)"),
   (r"\varepsilon", "supply error", "sat_err"), (r"\delta", "leak delta against mixed air", "mat_leak_delta")])

# ---------------------------------------------------------------- sensor validation
R("SV-RANGE",
  "Every sensor has a physical range. A reading outside it (or a non-finite number such as the infinity a BACnet device sends on failure) is a failed sensor, wrong units or a wiring problem. One result per sensor; the equipment total is the worst sensor.",
  r"""c_s(t)=x_s(t)\notin\big[k\,L_{lo}(s),\,k\,L_{hi}(s)\big]\ \lor\ x_s(t)\ \text{not finite}""",
  [("x_s", "reading of sensor s, in its SI unit; 21 roles are checked (air and water temperatures, relative humidities, duct static and chilled-water differential pressure, airflow, water flow, chiller power)"),
   ("L_{lo}, L_{hi}", "hard limits of the sensor role (for example outdoor air -51 to 54 degC), from `open_fdd/data/sensor_sweep_limits.json`"),
   ("k", "range scale for temperature roles (pressure and humidity roles have their own scale; flow and power limits are fixed)", "range_scale_temperature")])

R("SV-FLATLINE",
  "A sensor whose value does not change at all for an hour is frozen: a failed transmitter, a stale gateway or a point stuck at the last value.",
  r"""c_s(t)=\max_{\tau\in[t-H,\,t]}x_s(\tau)-\min_{\tau\in[t-H,\,t]}x_s(\tau)\le\theta_s""",
  [("x_s", "reading of sensor s; 14 roles are checked (air and water temperatures and relative humidities)"), ("H", "flatline window", "flatline_hours"),
   (r"\theta_s", "flatline tolerance: this parameter for temperatures, a fixed 0.1 % for relative humidity", "flatline_tol")])

R("SV-SPIKE",
  "A sample-to-sample jump larger than any physical change is a glitch: a loose wire, a bad conversion or a reconnecting device.",
  r"""c_s(t)=\big\lvert x_s(t)-x_s(t^-)\big\rvert>\Delta_s,\qquad t-t^-\le 30\ \text{min}""",
  [("x_s(t^-)", "previous valid sample of sensor s"), (r"\Delta_s", "spike limit of the sensor role (for example 20 K for outdoor air); from `open_fdd/data/sensor_sweep_limits.json`, scaled per quantity", "spike_scale_temperature")],
  note="A longer gap between the two samples is not tested (the data is unknown, see SV-STALE).")

R("SV-RATE",
  "A sensor that keeps changing faster than the process can follow is suspect even when no single jump is large.",
  r"""c_s(t)=\frac{\lvert x_s(t)-x_s(t^-)\rvert}{t-t^-}>r\,\frac{S}{100}\ \ \text{at}\ t\ \text{and at}\ t^-""",
  [("x_s", "reading of sensor s; 5 air-temperature roles are checked (outdoor, mixed, return, discharge and zone air), degC"), ("t-t^-", "time between samples, h (a gap over 1 h is not tested)"),
   ("r", "rate limit", "steady_fault_per_hour"), ("S", "sensor span scale", "sensor_span")],
  note="The rate must be exceeded on two consecutive intervals.")

R("SV-STALE",
  "Data that stops arriving is the most basic fault: the dashboard looks fine but shows old values. A bound series with no valid sample for too long is reported, whether or not the equipment runs.",
  r"""c_s(t)=\big(t-t_{last}(s)\big)>H_{stale}""",
  [("t_{last}(s)", "time of the last valid sample of sensor s before t (the window start when there is none)"), ("H_{stale}", "stale threshold", "stale_after_hours")],
  note="Not gated by run proof. Every bound series the caller fetched successfully counts, even one with no sample at all.")

R("XS-CLIP",
  "A transmitter that reaches its full scale saturates there, and the values pile up at a round number (for example 2000 ppm CO2). If that top value holds a noticeable share of the samples, the sensor is clipped.",
  r"""c_s(t)=x_s(t)=x_{top}(s)\ \land\ x_{top}\in\text{round steps}\ \land\ 100\,\frac{n_{top}}{n}\ge p\ \land\ x_{min}<x_{top}""",
  [("x_{top}", "highest value of the role in the window; it must be a multiple of the round step"), ("n_{top}, n", "samples at the top and all valid samples"), ("p", "clip share, %", "clip_share"),
   (r"\text{step}", "round step for CO2 (100 ppm), static pressure (25 Pa) and flow (50 L/s)", "co2_round")],
  note="Checked per role (CO2, duct static, airflow).")

R("XS-COPY",
  "Two different temperatures that match to within a tiny tolerance while they move are probably one signal bound twice (a copied point or a wrong mapping).",
  r"""c(t)=\big\lvert T_a(t)-T_b(t)\big\rvert\le\varepsilon\ \ \text{for a run of samples in which}\ \max T_a-\min T_a\ge\delta""",
  [("T_a, T_b", "one of five pairs: return and discharge air, mixed and discharge air, mixed and return air, zone and discharge air, zone and terminal-unit discharge air, degC"), (r"\varepsilon", "copy tolerance", "copy_tol"), (r"\delta", "minimum change over the run", "change_min"),
   ("d_{oa}", "outdoor-air damper command, %; the mixed and return pair counts only when it is above the minimum", "oa_dmp_min"),
   (r"\rho", "minimum return to outdoor air difference for the mixed and return pair, degC; below it the two are indistinguishable", "rat_oat_min"),
   ("v", "heating or cooling valve command, %; a pair with discharge air counts only when one is above the minimum", "coil_open_min")],
  note="Discharge air equals mixed air with both coils closed, so pairs with discharge air are assessed only when a valve is open; both valves unbound means not assessed. Mixed and return air are equal by physics with the outdoor-air damper closed (full recirculation), so that pair is assessed only when d_oa is above the minimum and |T_ra - T_oa| is at least rho. An unbound damper or outdoor temperature means the pair is not assessed.",
  piecewise=True)

R("XS-MIX",
  "Mixed air is a blend of outdoor and return air, so it must lie between the two. A mixed-air reading outside that envelope means a sensor or mapping fault.",
  r"""c(t)=T_{ma}<\min(T_{oa},T_{ra})-b\ \lor\ T_{ma}>\max(T_{oa},T_{ra})+b""",
  [("T_{ma}, T_{oa}, T_{ra}", "mixed, outdoor and return air temperature, degC"), ("b", "envelope band", "mix_band")])

# ---------------------------------------------------------------- friendly names for the rules that have no pandas title
NAMES = {
    "AVG-ZONE-TEMP": "Average zone temperature", "FAN-RUNTIME-HOURS": "Fan runtime hours", "FAULT-ELAPSED-HOURS": "Comfort fault hours",
    "ZONE-COMFORT-PCT": "Zone comfort share", "UTIL-INTERVAL": "BAS vs utility interval energy", "UTIL-MONTHLY": "BAS vs utility monthly energy",
    "FC13-SAT-HIGH": "SAT above SP at full cooling (GL36 K)",
}

R("DMP-1",
  "A damper commanded closed should block outdoor air. If the mixed air still tracks the outdoor air closely, the damper or its seals leak and the unit takes in uncontrolled outdoor air.",
  r"""c(t)=d_{oa}(t)\le 5\ \land\ \lvert T_{ma}(t)-T_{oa}(t)\rvert<\delta""",
  [("d_{oa}", "outdoor-air damper command, % (closed means at most 5 %)"), ("T_{ma}, T_{oa}", "mixed and outdoor air temperature, degC"), (r"\delta", "leak temperature difference", "leak_delta")])
