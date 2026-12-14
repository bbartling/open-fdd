"""Fault-rule text for the parity notebooks, part A: AHU air side (FC*, AHU-*, CMD-1, COIL-PERF, FILTER-LOAD) and economizer / outdoor air.

Entry fields: ``eq`` LaTeX of the raw condition c(t); ``where`` list of (symbol, meaning[, tuning-catalog parameter key]); ``why`` plain English;
``note`` optional extra; ``piecewise`` True when ``eq`` is a case list; ``kind`` "metric" for summary rules without a fault condition.
Each parameter key is checked against sql/fdd/tuning_catalog.json by the generator; the default and unit are filled in from there.
"""
MATH: dict = {}


def R(rid, why, eq, where, note="", piecewise=False, kind="fault", name=None):
    MATH[rid] = dict(why=why, eq=eq.strip(), where=where, note=note, piecewise=piecewise, kind=kind, name=name)


def unused(*keys):
    """Note text for tuning-catalog keys whose placeholder the rule's SQL template does not contain."""
    k = ", ".join(f"`{x}`" for x in keys)
    it = "them" if len(keys) > 1 else "it"
    return f"The tuning catalog also lists {k} for this rule; the SQL does not use {it}, so changing {it} has no effect on the SQL result."


R("AHU-DUCTHI",
  "Duct static pressure that stays well above its setpoint over-works the supply fan and can burst or rattle ductwork. Where neither fan point has "
  "a sample, the pressure itself shows the fan is running; a proven-off fan is never overridden.",
  r"""c(t)=\begin{cases}0 & F(t)=0\\ P(t)>P_{sp}(t)+m & F(t)=1\\ \lvert P(t)\rvert>P_{on}\ \land\ P(t)>P_{sp}(t)+m & F(t)\text{ unknown}\end{cases}""",
  [("P, P_{sp}", "duct static pressure and its setpoint (`discharge_air_static_pressure`), Pa"),
   ("F", "supply fan proven on (status, else command)"),
   ("m", "high margin", "duct_high_margin"), ("P_{on}", "pressure that proves the fan is on when no fan signal exists", "pressure_on_min")],
  piecewise=True)

R("AHU-SATDEV",
  "The supply air temperature should follow its setpoint. A sustained deviation in either direction means the coils, valves, sensor or control loop are not doing what the sequence expects.",
  r"""c(t)=\lvert T_{sa}(t)-T_{sa,sp}(t)\rvert>\varepsilon_{sat}""",
  [("T_{sa}, T_{sa,sp}", "supply (discharge) air temperature and setpoint, degC"), (r"\varepsilon_{sat}", "allowed deviation", "sat_dev_err")])

R("AHU-SIMUL",
  "Heating and cooling valves open at the same time waste energy: the coils fight each other. It usually points to a leaking valve or a control sequence overlap.",
  r"""c(t)=h(t)>v_{on}\ \land\ k(t)>v_{on}""",
  [("h, k", "heating and cooling valve commands, %"), ("v_{on}", "valve open threshold", "valve_open_pct")])

R("AHU-OA-DMP-POS",
  "On the air handler, the outdoor-air damper position feedback should follow its command while the supply fan is on. A sustained large gap means a stuck damper, bad actuator or wrong feedback.",
  r"""c(t)=F\ \land\ \max(d_{cmd},d_{pos})\ge c_{min}\ \land\ \lvert d_{cmd}-d_{pos}\rvert>e""",
  [("d_{cmd}, d_{pos}", "outdoor-air damper command and position feedback, %"), ("F", "fan on"), ("c_{min}", "ignore command and feedback below this", "command_min"), ("e", "allowed position error", "position_error")])

R("AHU-CLG-VLV-POS",
  "The cooling valve position feedback should follow its command while the supply fan is on. A sustained large gap means a stuck valve, bad actuator or wrong feedback.",
  r"""c(t)=F\ \land\ \max(v_{cmd},v_{pos})\ge c_{min}\ \land\ \lvert v_{cmd}-v_{pos}\rvert>e""",
  [("v_{cmd}, v_{pos}", "cooling valve command and position feedback, %"), ("F", "fan on"), ("c_{min}", "ignore command and feedback below this", "command_min"), ("e", "allowed position error", "position_error")])

R("AHU-HTG-VLV-POS",
  "The heating valve position feedback should follow its command while the supply fan is on. A sustained large gap means a stuck valve, bad actuator or wrong feedback.",
  r"""c(t)=F\ \land\ \max(v_{cmd},v_{pos})\ge c_{min}\ \land\ \lvert v_{cmd}-v_{pos}\rvert>e""",
  [("v_{cmd}, v_{pos}", "heating valve command and position feedback, %"), ("F", "fan on"), ("c_{min}", "ignore command and feedback below this", "command_min"), ("e", "allowed position error", "position_error")])

R("CMD-1",
  "The supply fan command and the proven fan status should agree. A command with no running fan (failed drive, tripped breaker) or a running fan with no command (hand mode, wrong point) is a controls fault.",
  r"""c(t)=\big(u_{cmd}(t)>0.05\big)\ \ne\ \big(s(t)>0.05\big)""",
  [("u_{cmd}", "supply fan command, 0-1"), ("s", "supply fan operating status, 0-1")],
  note="Needs both points. The fan-on gate is not applied: the mismatch itself is the signal.")

R("COIL-PERF",
  "A coil valve that is almost fully open should change the air temperature across the coil. If the heating air rises (or the cooling air falls) by less than the minimum, the coil, valve actuator or water supply is not delivering.",
  r"""c(t)=F(t)\ \land\ \dot V(t)>q_{on}\ \land\ \big(H(t)\ \lor\ C(t)\big),\quad
H=\big(h\ge v_{open}\land k\le v_{shut}\land \Delta T^{+}<\Delta T_{min}\big),\quad
C=\big(k\ge v_{open}\land h\le v_{shut}\land \Delta T^{-}<\Delta T_{min}\big)""",
  [("h, k", "heating (or terminal reheat) and cooling valve commands, %"), ("v_{open}", "valve open threshold", "valve_open"), ("v_{shut}", "opposite valve shut threshold", "valve_shut"),
   (r"\Delta T^{+},\Delta T^{-}", "air temperature rise / drop across the coil, K: coil outlet minus inlet, else supply minus mixed, else terminal discharge minus inlet, else supply minus zone"),
   (r"\Delta T_{min}", "minimum coil temperature change", "min_dt"), (r"\dot V, q_{on}", "supply airflow and its fixed on-limit (11.8 L/s, not a tuning parameter); the airflow test is skipped when no flow point is bound")],
  piecewise=True)

R("ECON-1",
  "When the outdoor air is mild (above 12.8 degC) the economizer should open for free cooling. A closed damper with the fan on means free cooling is lost: a stuck damper, bad actuator or lockout. The rule has no upper outdoor limit; ECON-2 covers economizing when it is too warm.",
  r"""c(t)=d_{oa}(t)<d_{max}\ \land\ T_{oa}(t)>T_{min}""",
  [("d_{oa}", "outdoor-air damper command, %"), ("T_{oa}", "outdoor air temperature (building sensor), degC"), ("d_{max}", "damper treated as closed", "econ1_damper_max"), ("T_{min}", "favorable outdoor temperature", "econ1_oat_min")])

R("ECON-2",
  "Economizing when the outdoor air is warm brings in air that must then be cooled mechanically. It costs energy and humidity control; it often means a failed lockout or a drifting outdoor sensor.",
  r"""c(t)=T_{oa}(t)>T_{hi}\ \land\ d_{oa}(t)>d_{hi}""",
  [("T_{oa}", "outdoor air temperature, degC"), ("d_{oa}", "outdoor-air damper command, %"), ("T_{hi}", "high cutoff", "econ2_oat_hi"), ("d_{hi}", "damper open threshold", "econ2_damper")])

R("ECON-3",
  "In mild, dry weather the cooling coil should not run while the economizer is only partly open. This rule flags mechanical cooling during free-cooling weather when the outdoor-air damper is below the integrated-economizer threshold.",
  r"""c(t)=T_{lo}\le T_{wx}(t)<T_{hi}\ \land\ T_{dp}(t)<T_{dp,max}\ \land\ k(t)>k_{min}\ \land\ d_{oa}(t)<d_{int}""",
  [("T_{wx}, T_{dp}", "web weather dry-bulb and dew point, degC"), ("k", "cooling valve command, %"), ("d_{oa}", "outdoor-air damper command, %"),
   ("T_{lo}", "free-cool dry-bulb minimum", "econ3_db_min"), ("T_{hi}", "free-cool dry-bulb maximum", "econ3_db_max"), ("T_{dp,max}", "free-cool dew point maximum", "econ3_dp_max"),
   ("k_{min}", "cooling valve open minimum", "clg_open_min"), ("d_{int}", "integrated-economizer damper", "econ3_damper_hi")],
  note="Weather comes from the web weather points: the equipment's own weather column, else the site weather table (the latest value at or before the sample, at most 25 min old). There is no fallback to the building outdoor sensor.")

R("ECON-4",
  "The outdoor-air fraction can be estimated from the three air temperatures. If it is far below the ventilation minimum, the building is under-ventilated even though the damper may be commanded open.",
  r"""c(t)=\lvert T_{ra}-T_{oa}\rvert>\Delta T_{min}\ \land\ f(t)<f_{min},\qquad f=100\,\frac{T_{ma}-T_{ra}}{T_{oa}-T_{ra}}""",
  [("T_{ma}, T_{ra}, T_{oa}", "mixed, return and outdoor air temperature, degC"), ("f", "estimated outdoor-air fraction, %"),
   ("f_{min}", "minimum outdoor-air percent", "oa_min_pct"), (r"\Delta T_{min}", "minimum |return - outdoor| for a valid estimate", "oat_rat_delta_min")])

R("ECON-5",
  "A preheat coil should only lift the air to where the supply setpoint needs it. Leaving air hotter than that is over-conditioning: wasted heat that the cooling coil may then remove.",
  r"""c(t)=h(t)>h_{min}\ \land\ \Big[\big(T_{oa}>T_{sp}\land T_{ph}-T_{oa}>\Delta_{over}\big)\ \lor\ \big(T_{oa}<T_{sp}\land T_{ph}-T_{sp}>\Delta_{over}\big)\Big]""",
  [("T_{ph}", "preheat coil leaving air temperature, degC"), ("T_{sp}", "supply air temperature setpoint, degC"), ("T_{oa}", "outdoor air temperature, degC"), ("h", "heating valve command, %"),
   ("h_{min}", "heating valve open minimum", "htg_open_min"), (r"\Delta_{over}", "preheat over-temperature", "preheat_over")])

R("ECON-6",
  "In freezing weather the outdoor-air damper should stay at its minimum position. Economizing above that risks frozen coils and cold complaints.",
  r"""c(t)=T_{wx}(t)<T_{max}\ \land\ d_{oa}(t)>d_{max}""",
  [("T_{wx}", "web outdoor dry-bulb temperature (equipment weather column, else the site weather table within 25 min), degC"), ("d_{oa}", "outdoor-air damper command, %"), ("T_{max}", "winter outdoor temperature ceiling", "econ6_oat_max"), ("d_{max}", "winter minimum-OA damper ceiling", "econ6_damper_max")])

R("ECON-7",
  "When outdoor air is cool and dry enough for free cooling and the unit calls for cooling, the economizer damper should be open. A damper that stays low wastes free cooling and leaves the load on the chiller or DX (direct-expansion) coil.",
  r"""c(t)=T_{lo}\le T_{wx}<T_{hi}\ \land\ T_{dp}<T_{dp,max}\ \land\ D(t)\ \land\ d_{oa}<d_{econ},\qquad D=k>k_{min}\ \lor\ M(t)""",
  [("T_{wx}, T_{dp}", "web dry-bulb and dew point (equipment weather column, else the site weather table within 25 min), degC"), ("d_{oa}", "outdoor-air damper command, %"), ("k", "cooling valve command, %"),
   ("M", "mechanical cooling proven. One proof is chosen per equipment: the first of compressor status (above 0.05), chiller status (above 0.05), chiller current (above 5 A) and chiller power (above 1 kW) that is ever on in the window, else the first one bound"),
   ("T_{lo}", "freeze-guard floor", "econ7_db_min"), ("T_{hi}", "dry-bulb maximum", "econ7_db_max"), ("T_{dp,max}", "dew point maximum", "econ7_dp_max"),
   ("d_{econ}", "economizing damper threshold", "econ7_damper_min"), ("k_{min}", "cooling valve open minimum", "clg_open_min")])

R("FC1",
  "ASHRAE Guideline 36 fault condition 1. The duct static pressure is below its setpoint even though the supply fan is at (nearly) full speed: the fan cannot build the pressure, which means a fan, belt, damper or leakage problem.",
  r"""c(t)=P(t)<P_{sp}(t)-\varepsilon_{P}\ \land\ u(t)\ge 100-\varepsilon_{u}""",
  [("P, P_{sp}", "duct static pressure and its setpoint, Pa"), ("u", "supply fan speed command, %"), (r"\varepsilon_{P}", "duct static error", "eps_dsp"), (r"\varepsilon_{u}", "VFD speed error", "eps_vfd_spd")])

R("FC2",
  "Guideline 36 fault 2. Mixed air cannot be colder than both the return air and the outdoor air. If it is, the mixed-air sensor, a damper or the mixing box has a problem.",
  r"""c(t)=T_{ma}+\varepsilon_{m}<\begin{cases}T_{ra}-\varepsilon_{r} & T_{ra}<T_{oa}\\ T_{oa}-\varepsilon_{o} & \text{otherwise}\end{cases}""",
  [("T_{ma}, T_{ra}, T_{oa}", "mixed, return and outdoor air temperature, degC"), (r"\varepsilon_{m}", "mixed-air sensor error", "eps_mat"), (r"\varepsilon_{r}", "return-air sensor error", "eps_rat"), (r"\varepsilon_{o}", "outdoor-air sensor error", "eps_oat")],
  note="The colder of the return and outdoor readings is chosen first, then its own error is subtracted. " + unused("mix_tol"), piecewise=True)

R("FC3",
  "Guideline 36 fault 3, the mirror of FC2: mixed air warmer than both return and outdoor air cannot happen by mixing alone. It points to a bad sensor, heat gain in the mixing box or a recirculating damper.",
  r"""c(t)=T_{ma}-\varepsilon_{m}>\begin{cases}T_{ra}+\varepsilon_{r} & T_{ra}>T_{oa}\\ T_{oa}+\varepsilon_{o} & \text{otherwise}\end{cases}""",
  [("T_{ma}, T_{ra}, T_{oa}", "mixed, return and outdoor air temperature, degC"), (r"\varepsilon_{m}", "mixed-air sensor error", "eps_mat"), (r"\varepsilon_{r}", "return-air sensor error", "eps_rat"), (r"\varepsilon_{o}", "outdoor-air sensor error", "eps_oat")],
  note="The warmer of the return and outdoor readings is chosen first, then its own error is added. " + unused("mix_tol"), piecewise=True)

R("FC4",
  "Guideline 36 fault 4. A well-tuned air handler does not keep switching between operating states. Many entries into one state within a clock hour mean the control loops are hunting.",
  r"""c(t)=\max_{s\in\{1,2,3,4\}}N_s\big(\lfloor t\rfloor_{1\,\mathrm{h}}\big)>N_{max},\qquad s(t)=\begin{cases}0 & \text{fan off (never counted)}\\ 3 & k>0.1\\ 2 & d_{oa}>0.5\\ 4 & h>0\\ 1 & \text{otherwise}\end{cases}""",
  [("s", "operating state: 1 minimum outdoor air, 2 economizer, 3 mechanical cooling, 4 heating; tested in the order 3, 2, 4, 1"),
   ("k, d_{oa}, h", "cooling valve, outdoor-air damper and heating valve commands, % (fixed limits 0.1 %, 0.5 % and above 0 %)"),
   ("N_s(h)", "number of entries into state s during clock hour h: a change into s from the previous run-proven sample"), ("N_{max}", "allowed entries per hour", "delta_os_max")],
  note="Every sample of an hour with too many entries is a fault sample, and the confirmation time is one hour. The SQL and the pandas twin both count heating as its own operating state, so a unit that toggles heating on and off is flagged by both.", piecewise=True)

R("FC5",
  "Guideline 36 fault 5. With the heating valve open, the supply air should be warmer than the mixed air. If it is not, the heating coil, valve, or hot water supply is not delivering.",
  r"""c(t)=h(t)>h_{on}\ \land\ T_{sa}+\varepsilon_{s}\le T_{ma}-\varepsilon_{m}+\Delta T_{f}""",
  [("T_{sa}, T_{ma}", "supply and mixed air temperature, degC"), ("h", "heating valve command, %"), ("h_{on}", "heating-on threshold", "htg_on_min"),
   (r"\varepsilon_{s}", "supply sensor error", "eps_sat"), (r"\varepsilon_{m}", "mixed sensor error", "eps_mat"),
   (r"\Delta T_{f}", "temperature rise across the supply fan", "delta_supply_fan")],
  note=unused("mix_tol"))

R("FC6",
  "Guideline 36 fault 6. The outdoor-air fraction estimated from temperatures should match the design minimum outdoor air divided by the total supply airflow. A large difference means too little or too much outside air.",
  r"""c(t)=\lvert T_{ra}-T_{oa}\rvert\ge\Delta T_{min}\ \land\ 100\,\Big\lvert f(t)-\frac{\dot V_{oa,min}}{\dot V_{tu}(t)}\Big\rvert>\varepsilon_{F},\qquad f=\frac{T_{ma}-T_{ra}}{T_{oa}-T_{ra}}""",
  [("T_{ma}, T_{ra}, T_{oa}", "mixed, return, outdoor air temperature, degC"), (r"\dot V_{tu}", "total terminal-unit airflow, L/s (must be above 0)"),
   (r"\dot V_{oa,min}", "design minimum outdoor airflow, L/s", "min_flow_design"), (r"\Delta T_{min}", "minimum |return - outdoor|", "oat_rat_delta_min"), (r"\varepsilon_{F}", "airflow error", "eps_airflow")])

R("FC7",
  "Guideline 36 fault 7. With the heating valve fully open the supply air should reach its setpoint. A shortfall means the heating coil, its valve or the hot water supply is undersized or failed.",
  r"""c(t)=T_{sa}<T_{sp}-\varepsilon_{s}\ \land\ h(t)\ge h_{full}""",
  [("T_{sa}, T_{sp}", "supply air temperature and setpoint, degC"), ("h", "heating valve command, %"), (r"\varepsilon_{s}", "supply sensor error", "eps_sat"), ("h_{full}", "full-heating threshold", "htg_full_min")])

R("FC8",
  "Guideline 36 fault 8. In economizer mode with the cooling valve shut, the supply air should be the mixed air plus the small fan heat. A different value means a sensor error or an unwanted heat or cool source.",
  r"""c(t)=d_{oa}>d_{min}\ \land\ k<k_{off}\ \land\ \big\lvert T_{sa}-\Delta T_{f}-T_{ma}\big\rvert>\sqrt{\varepsilon_{s}^{2}+\varepsilon_{m}^{2}}""",
  [("T_{sa}, T_{ma}", "supply and mixed air temperature, degC"), ("d_{oa}, k", "outdoor-air damper and cooling valve commands, %"), ("d_{min}", "economizer minimum damper", "econ_min_pos"),
   ("k_{off}", "cooling-inactive limit", "clg_inactive_max"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan"), (r"\varepsilon_{s}", "supply sensor error", "eps_sat"), (r"\varepsilon_{m}", "mixed sensor error", "eps_mat")])

R("FC9",
  "Guideline 36 fault 9. If the outdoor air is warmer than the supply setpoint, economizing cannot cool the supply air to setpoint. Staying in economizer mode is a lockout or sensor problem.",
  r"""c(t)=d_{oa}>d_{min}\ \land\ k<k_{off}\ \land\ T_{oa}-\varepsilon_{o}>T_{sp}-\Delta T_{f}+\varepsilon_{s}""",
  [("T_{oa}, T_{sp}", "outdoor air temperature and supply setpoint, degC"), ("d_{oa}, k", "outdoor-air damper and cooling valve commands, %"), ("d_{min}", "economizer minimum damper", "econ_min_pos"),
   ("k_{off}", "cooling-inactive limit", "clg_inactive_max"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan"), (r"\varepsilon_{o}", "outdoor sensor error", "eps_oat"), (r"\varepsilon_{s}", "supply sensor error", "eps_sat")],
  note=unused("mix_tol"))

R("FC10",
  "Guideline 36 fault 10. With the damper fully open and the cooling valve on, mixed air should equal outdoor air. A difference means a sensor error or a damper that is not really open.",
  r"""c(t)=k>k_{on}\ \land\ d_{oa}>d_{full}\ \land\ \lvert T_{ma}-T_{oa}\rvert>\sqrt{\varepsilon_{m}^{2}+\varepsilon_{o}^{2}}""",
  [("T_{ma}, T_{oa}", "mixed and outdoor air temperature, degC"), ("k, d_{oa}", "cooling valve and outdoor-air damper commands, %"), ("k_{on}", "cooling-on minimum", "clg_on_min"),
   ("d_{full}", "damper fully open", "econ_full_open"), (r"\varepsilon_{m}", "mixed sensor error", "eps_mat"), (r"\varepsilon_{o}", "outdoor sensor error", "eps_oat")],
  note=unused("mix_tol"))

R("FC11",
  "Guideline 36 fault 11. Cooling in full economizer mode means the outdoor air alone should be cold enough. An outdoor temperature far below the supply setpoint means the sensor reads wrong or the air is being over-cooled.",
  r"""c(t)=k>k_{on}\ \land\ d_{oa}>d_{full}\ \land\ T_{oa}+\varepsilon_{o}<T_{sp}-\Delta T_{f}-\varepsilon_{s}""",
  [("T_{oa}, T_{sp}", "outdoor air temperature and supply setpoint, degC"), ("k, d_{oa}", "cooling valve and outdoor-air damper commands, %"), ("k_{on}", "cooling-on minimum", "clg_on_min"),
   ("d_{full}", "damper fully open", "econ_full_open"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan"), (r"\varepsilon_{o}", "outdoor sensor error", "eps_oat"), (r"\varepsilon_{s}", "supply sensor error", "eps_sat")],
  note=unused("mix_tol"))

R("FC12",
  "Guideline 36 fault 12. When cooling, the supply air should be colder than the mixed air. Supply above mixed (beyond the fan heat) with the damper at minimum or fully open means the cooling coil is not working or a sensor is wrong.",
  r"""c(t)=k>k_{on}\ \land\ T_{sa}-\varepsilon_{s}-\Delta T_{f}>T_{ma}+\varepsilon_{m}\ \land\ \big(d_{oa}\le d_{min}\ \lor\ d_{oa}>d_{full}\big)""",
  [("T_{sa}, T_{ma}", "supply and mixed air temperature, degC"), ("k, d_{oa}", "cooling valve and outdoor-air damper commands, %"), ("k_{on}", "cooling-on minimum", "clg_on_min"),
   ("d_{min}", "economizer minimum damper", "econ_min_pos"), ("d_{full}", "damper fully open", "econ_full_open"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan"),
   (r"\varepsilon_{s}", "supply sensor error", "eps_sat"), (r"\varepsilon_{m}", "mixed sensor error", "eps_mat")],
  note=unused("mix_tol", "supply_tol"))

R("FC13-SAT-HIGH",
  "Guideline 36 fault 13. With the cooling valve (almost) fully open the supply air should reach its setpoint. If it stays above, the coil, chilled water supply or valve is not delivering.",
  r"""c(t)=k\ge k_{full}\ \land\ T_{sa}>T_{sp}+\varepsilon_{s}\ \land\ \big(d_{oa}\le d_{low}\ \lor\ d_{oa}>d_{full}\big)""",
  [("T_{sa}, T_{sp}", "supply air temperature and setpoint, degC"), ("k, d_{oa}", "cooling valve and outdoor-air damper commands, %"), ("k_{full}", "full-cooling threshold", "clg_full_min"),
   (r"\varepsilon_{s}", "supply sensor error", "eps_sat"), ("d_{low}", "economizer low damper position", "econ_min_pos"), ("d_{full}", "damper fully open", "econ_full_open")],
  note="A valve held exactly at the threshold counts as fully open in both the SQL and the pandas twin.")

R("FC14",
  "Guideline 36 fault 14. When the cooling coil should be idle, the air should not cool across it. A drop means a leaking chilled-water valve or a sensor error.",
  r"""c(t)=k<k_{off}\ \land\ \big[d>d_{min}\ \lor\ h>h_{on}\big]\ \land\ T_{in}-T_{out}\ge\sqrt{\varepsilon_{in}^2+\varepsilon_{out}^2}+\Delta T_{f}""",
  [("T_{in}, T_{out}", "cooling coil inlet and outlet air temperature, degC (required roles: with either one unbound FC14 is not assessed, and there is no fallback to other sensors)"),
   ("k, d, h", "cooling valve, outdoor-air damper and heating valve commands, % (unbound counts as 0)"),
   ("k_{off}", "cooling inactive ceiling", "clg_inactive_max"), ("d_{min}", "economizer minimum position", "econ_min_pos"), ("h_{on}", "heating-on limit", "htg_on_min"),
   (r"\varepsilon_{in}", "coil entering sensor error", "eps_ccet"), (r"\varepsilon_{out}", "coil leaving sensor error", "eps_cclt"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan")],
  note="The coil is inactive in the economizer state (damper above its minimum) or with the heating valve on, and in both the cooling valve is below its ceiling (Guideline 36 OS#1 has cooling off). The test is the signed drop, entering minus leaving; the pandas twin is the same. The legacy `mix_tol` sets both sensor errors unless they are saved themselves.")

R("FC15",
  "Guideline 36 fault 15. When the heating coil should be idle the air should not warm across it. A rise means a leaking hot-water valve or a sensor error.",
  r"""c(t)=h\le h_{on}\ \land\ \big[(d>d_{min}\land k<k_{off})\lor(k>k_{on}\land d\le d_{min})\lor(k>k_{on}\land d>d_{full})\big]\ \land\ T_{out}-T_{in}\ge\sqrt{\varepsilon_{in}^2+\varepsilon_{out}^2}+\Delta T_{f}""",
  [("T_{in}, T_{out}", "heating coil inlet and outlet air temperature, degC (no fallback to other sensors)"), ("h, k, d", "heating valve, cooling valve and outdoor-air damper commands, % (unbound counts as 0)"),
   ("h_{on}", "heating-on limit", "htg_on_min"), ("k_{on}", "cooling-on limit", "clg_on_min"), ("k_{off}", "cooling inactive ceiling", "clg_inactive_max"),
   ("d_{min}", "economizer minimum position", "econ_min_pos"), ("d_{full}", "economizer full-open position", "econ_full_open"),
   (r"\varepsilon_{in}", "coil entering sensor error", "eps_hcet"), (r"\varepsilon_{out}", "coil leaving sensor error", "eps_hclt"), (r"\Delta T_{f}", "supply fan temperature rise", "delta_supply_fan")],
  note="The three states are the economizer, mechanical cooling, and economizer plus mechanical cooling; the pandas twin is the same. The legacy `mix_tol` sets both sensor errors unless they are saved themselves.")

R("FILTER-LOAD",
  "A dirty filter raises the pressure drop across it and makes the fan work harder for the same airflow. Either path flags a filter that needs changing.",
  r"""c(t)=\begin{cases}0\le\Delta P_f\le 2500\ \land\ \Delta P_f>\Delta P_{dirty}\ \land\ \big(\dot V\ge q\,\dot V_{ref}\ \text{or no airflow point}\big) & \text{filter pressure drop bound}\\ \dot V\ge q\,\dot V_{ref}\ \land\ e(t)>r\,e_{base}(b) & \text{otherwise: fan effort } e=P_{fan}/\dot V\end{cases}""",
  [(r"\Delta P_f", "filter pressure drop, Pa (readings outside 0 to 2500 Pa are never a filter fault)"), (r"\dot V, \dot V_{ref}", "supply airflow and its reference, the 90th percentile of the fan-on airflow, L/s"),
   (r"\Delta P_{dirty}", "dirty-filter pressure drop", "dp_dirty"), ("q", "airflow fraction below which the sample is ignored", "flow_frac"),
   ("P_{fan}", "supply fan electric power, kW"), ("b", "airflow bin: the sample's airflow in steps of 0.1 times the reference (1.2 and above is one bin)"),
   ("e, e_{base}(b)", "fan effort, kW per L/s, and the 10th percentile effort of bin b"), ("r", "effort ratio", "effort_ratio")],
  note="The path is chosen per equipment: the pressure-drop path whenever a filter pressure drop is ever reported, else the fan-effort path when both fan power and airflow are bound; with neither the rule reports not assessed. On the effort path a bin is judged only with at least 1 h of samples, and the judged bins need 4 h in total, otherwise the rule reports not assessed.", piecewise=True)

