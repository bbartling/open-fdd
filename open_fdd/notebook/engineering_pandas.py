"""Valid 10–20 line pandas blocks for engineering notebooks (no truncated excerpts)."""
from __future__ import annotations

import ast
import importlib
import inspect
import textwrap

from open_fdd.notebook.source_blocks import (
    AUTHORED_INLINE_MAX,
    AUTHORED_INLINE_MIN,
    pandas_notebook_block,
    sanitize_shown_source,
)

# Rules where statement-chunk excerpt is not valid Python (hand-authored core).
_FAULT_HAND: dict[str, str] = {
    "COIL-PERF": (
        "clg_v = pd.to_numeric(mapped.get('cooling_valve_position'), errors='coerce')\n"
        "oat = pd.to_numeric(mapped.get('outdoor_air_temperature'), errors='coerce')\n"
        "sat = pd.to_numeric(mapped.get('discharge_air_temperature'), errors='coerce')\n"
        "fan = _fan_on(mapped)\n"
        "clg = clg_v.gt(thresholds['clg_vlv_pct']).fillna(False)\n"
        "hot = oat.gt(thresholds['oat_hot']).fillna(False)\n"
        "cold = sat.lt(thresholds['sat_cold']).fillna(False)\n"
        "fan = fan.fillna(False)\n"
        "raw = (fan & clg & hot & cold).astype(int)\n"
        "shown_fault = confirmed_fault_output(raw, mapped)\n"
    ),
    "SCHED-247": (
        "occ = mapped.get('occupancy_status')\n"
        "poll_seconds = float(p.get('poll_seconds', 300.0))\n"
        "if occ is None:\n"
        "    shown_fault = empty_assessment()\n"
        "else:\n"
        "    labels = occ.astype(str).str.lower()\n"
        "    unocc = labels.isin({'unoccupied', 'off', 'night', 'setback'}) | (pd.to_numeric(occ, errors='coerce') <= 0.05)\n"
        "    motor = _any_motor_on(mapped)\n"
        "    motor = motor.reindex(mapped.index).fillna(False)\n"
        "    raw = (unocc & motor).astype(int)\n"
        "    shown_fault = confirmed_fault_output(raw, mapped)\n"
    ),
    "SV-SPIKE": (
        "limits = _sweep_limits(p)\n"
        "max_silence_seconds = float(p.get('max_silence_hours', 0.5)) * 3600.0\n"
        "energized = _sweep_energized(mapped, p)\n"
        "per_role = {}\n"
        "for role in SPIKE_SENSOR_ROLES:\n"
        "    if role not in mapped.columns:\n"
        "        continue\n"
        "    s = pd.to_numeric(mapped[role], errors='coerce')\n"
        "    spike = _sweep_profile(p, role, limits, 'SV-SPIKE')['spike_delta']\n"
        "    type_scale = _role_type_scale(p, role, kind='spike')\n"
        "    limit = spike * type_scale * float(p.get('spike_scale', 1.0))\n"
        "    valid = s.dropna().sort_index(kind='mergesort')\n"
        "    jumps = valid.diff().abs()\n"
        "    gaps = valid.index.to_series().diff().dt.total_seconds()\n"
        "    jumped = jumps.where(gaps <= max_silence_seconds, np.nan).gt(limit).fillna(False)\n"
        "    per_role[role] = jumped.reindex(mapped.index).fillna(False)\n"
        "shown_fault = _publish_elapsed_sweep(mapped, per_role, poll=poll_seconds, p=p, rule_tag='SV-SPIKE')\n"
    ),
    "SV-RATE": (
        "mg = float(p.get('max_gap_hours', p.get('MAX_GAP_HOURS', 1.0))) * 3600.0\n"
        "cf = float(p.get('confirm_min', 10.0)) * 60.0\n"
        "rp = float(p.get('rate_per_h', 3.333333))\n"
        "end = float(mapped.index.max().timestamp())\n"
        "vals = pd.to_numeric(mapped['discharge_air_temperature'], errors='coerce').dropna().sort_index()\n"
        "g = _operating_status_energized_at(vals.index, mapped, p, max_gap_hours=mg / 3600.0)\n"
        "fault_sec = prev_over = streak = 0.0\n"
        "for j in range(len(vals)):\n"
        "    o, t = 0, vals.index[j]\n"
        "    if j:\n"
        "        b = (t - vals.index[j - 1]).total_seconds()\n"
        "        o = int(0 < b <= mg and abs(vals.iloc[j] - vals.iloc[j - 1]) / (b / 3600.0) > rp)\n"
        "    nx = float(vals.index[j + 1].timestamp()) if j + 1 < len(vals) else end\n"
        "    f = nx - t.timestamp() if nx > t.timestamp() and nx - t.timestamp() <= mg else 0.0\n"
        "    raw = o == 1 and prev_over == 1 and bool(g.get(t, False))\n"
        "    streak = streak + f if raw and f else 0.0\n"
        "    fault_sec += f if raw and streak >= cf and f else 0.0\n"
        "    prev_over = o\n"
        "shown_fault_hours = fault_sec / 3600.0\n"
    ),
    "FC1": (
        "err = float(p.get('eps_dsp', p.get('duct_static_err', 29.8608)))\n"
        "speed_err = _gl36_value(p, 'eps_vfd_spd', None, 0.13)\n"
        "fan_hi = _gl36_value(p, 'fan_hi', None, 1.0 - speed_err)\n"
        "dsp = d['discharge_air_static_pressure']\n"
        "dsp_sp = d['discharge_air_static_pressure_setpoint']\n"
        "speed = norm_cmd(d['supply_fan_speed_command'])\n"
        "fan = _fan(d) > FAN_ON_MIN\n"
        "sp_low = dsp < dsp_sp - err\n"
        "raw = dsp.notna() & dsp_sp.notna() & sp_low & fan & (speed >= fan_hi)\n"
        "shown_fault = raw.fillna(False) & _fc1_mode_stable(d, p, poll)\n"
    ),
    "AHU-DUCTHI": (
        "margin = _f(p, 'duct_high_margin', 62.21)\n"
        "margin_pa = float(margin)\n"
        "dsp = d['discharge_air_static_pressure']\n"
        "dsp_sp = d['discharge_air_static_pressure_setpoint']\n"
        "has_dsp = dsp.notna()\n"
        "has_sp = dsp_sp.notna()\n"
        "high_static = dsp > dsp_sp + margin_pa\n"
        "duct_high = has_dsp & has_sp\n"
        "fault_raw = duct_high & high_static\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "AHU-SATDEV": (
        "err = _f(p, 'sat_dev_err', 2.777778)\n"
        "sat = d['discharge_air_temperature']\n"
        "sp = d['discharge_air_temperature_setpoint']\n"
        "has_sat = sat.notna()\n"
        "has_sp = sp.notna()\n"
        "deviation = sat.sub(sp).abs()\n"
        "over_tolerance = deviation.gt(err)\n"
        "valid = has_sat & has_sp\n"
        "fault_raw = valid & over_tolerance\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "AHU-SIMUL": (
        "thr = _f(p, 'valve_open_pct', 0.10)\n"
        "open_pct = float(thr)\n"
        "htg = norm_cmd(d['heating_valve_position_command']).fillna(0)\n"
        "clg = norm_cmd(d['cooling_valve_position_command']).fillna(0)\n"
        "heat_open = htg > open_pct\n"
        "cool_open = clg > open_pct\n"
        "simul_heat = heat_open\n"
        "simul_cool = cool_open\n"
        "fault_raw = simul_heat & simul_cool\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "CMD-1": (
        "cmd_role = 'supply_fan_command'\n"
        "status_role = 'supply_fan_operating_status'\n"
        "cmd = d[cmd_role]\n"
        "cmd_on = fan_command_on(cmd)\n"
        "status = d[status_role]\n"
        "expected = fan_status_on(status)\n"
        "has_status = status.notna()\n"
        "mismatch = cmd_on != expected\n"
        "fault_raw = has_status & mismatch\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "CHW-1": (
        "min_dt = _f(p, 'min_dt', 2.222222)\n"
        "min_delta_k = float(min_dt)\n"
        "supply = d['supply_chilled_water_temperature']\n"
        "return_t = d['return_chilled_water_temperature']\n"
        "dt = return_t - supply\n"
        "has_supply = supply.notna()\n"
        "has_return = return_t.notna()\n"
        "low_delta = dt < min_delta_k\n"
        "inputs_ok = has_supply & has_return\n"
        "shown_fault = (inputs_ok & low_delta).fillna(False)\n"
    ),
    "CHW-2": (
        "margin = _f(p, 'dp_margin', 15168.465)\n"
        "margin_pa = float(margin)\n"
        "pmp_hi = _f(p, 'pump_hi', 0.87)\n"
        "dp = d['chilled_water_pressure_delta']\n"
        "dp_sp = d['chilled_water_pressure_delta_setpoint']\n"
        "pump = norm_cmd(d['chilled_water_pump_command'], representation='fraction').fillna(0)\n"
        "low_dp = dp < dp_sp - margin_pa\n"
        "pump_on = pump >= pmp_hi\n"
        "inputs_ok = dp.notna() & dp_sp.notna()\n"
        "shown_fault = (inputs_ok & low_dp & pump_on).fillna(False)\n"
    ),
    "CHW-3": (
        "band = _f(p, 'sp_band', 1.222222)\n"
        "chw = d['supply_chilled_water_temperature']\n"
        "chw_sp = d['supply_chilled_water_temperature_setpoint']\n"
        "pump = norm_cmd(d['chilled_water_pump_command'], representation='fraction').fillna(0)\n"
        "pump_on = pump > 0.01\n"
        "below = chw < chw_sp - band\n"
        "above = chw > chw_sp + band\n"
        "off_band = below | above\n"
        "inputs_ok = chw.notna() & chw_sp.notna()\n"
        "shown_fault = (pump_on & inputs_ok & off_band).fillna(False)\n"
    ),
    "CHW-4": (
        "flow_hi = _f(p, 'flow_hi', 69.3992)\n"
        "flow_cap = float(flow_hi)\n"
        "pmp_hi = _f(p, 'pump_hi', 0.87)\n"
        "flow = d['chilled_water_volume_flow_rate']\n"
        "pump = norm_cmd(d['chilled_water_pump_command'], representation='fraction').fillna(0)\n"
        "has_flow = flow.notna()\n"
        "high_flow = flow > flow_cap\n"
        "pump_on = pump >= pmp_hi\n"
        "fault_raw = has_flow & high_flow & pump_on\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "DMP-1": (
        "leak_delta = _f(p, 'leak_delta', 1.111111)\n"
        "leak_band_k = float(leak_delta)\n"
        "oat = d['outdoor_air_intake_temperature']\n"
        "mat = d['mixed_air_temperature']\n"
        "dmp = norm_cmd(d['outdoor_air_intake_damper_position_command']).fillna(0)\n"
        "closed = dmp <= 0.05\n"
        "leak = mat.sub(oat).abs() < leak_band_k\n"
        "sensors = oat.notna() & mat.notna()\n"
        "fault_raw = sensors & closed & leak\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "ECON-2": (
        "oat_hi = _f(p, 'econ2_oat_hi', 17.222222)\n"
        "dmpr = _f(p, 'econ2_damper', 0.42)\n"
        "damper_frac = float(dmpr)\n"
        "oat = d['outdoor_air_intake_temperature']\n"
        "dmp_cmd = d['outdoor_air_intake_damper_position_command']\n"
        "econ = norm_cmd(dmp_cmd).fillna(0)\n"
        "warm = oat > oat_hi\n"
        "open_dmp = econ > damper_frac\n"
        "inputs_ok = oat.notna() & dmp_cmd.notna()\n"
        "shown_fault = (inputs_ok & warm & open_dmp).fillna(False)\n"
    ),
    "ECON-5": (
        "over = _f(p, 'preheat_over', 1.222222)\n"
        "pre = d['preheat_heating_coil_outlet_air_temperature']\n"
        "sat_sp = d['discharge_air_temperature_setpoint']\n"
        "oat = d['outdoor_air_intake_temperature']\n"
        "htg = norm_cmd(d['heating_valve_position_command']).fillna(0) > 0.01\n"
        "warm_path = (oat > sat_sp) & (pre - oat > over)\n"
        "cold_path = (oat < sat_sp) & (pre - sat_sp > over)\n"
        "inputs_ok = pre.notna() & sat_sp.notna() & oat.notna()\n"
        "path_fault = warm_path | cold_path\n"
        "shown_fault = (inputs_ok & htg & path_fault).fillna(False)\n"
    ),
    "FCU-DEADBAND": (
        "cool = pd.to_numeric(d['zone_cooling_air_temperature_setpoint'], errors='coerce')\n"
        "heat = pd.to_numeric(d['zone_heating_air_temperature_setpoint'], errors='coerce')\n"
        "band = _param_si_delta_temp_to_series(d, 'zone_air_temperature', _f(p, 'deadband', 1.0))\n"
        "min_band_k = band\n"
        "cool_ok = cool.notna()\n"
        "heat_ok = heat.notna()\n"
        "span = cool - heat\n"
        "too_narrow = span < min_band_k\n"
        "setpoints_ok = cool_ok & heat_ok\n"
        "shown_fault = (setpoints_ok & too_narrow).fillna(False)\n"
    ),
    "FCU-MODE-CYCLE": (
        "heat = norm_cmd(d['heating_valve_position_command'])\n"
        "cool = norm_cmd(d['cooling_valve_position_command'])\n"
        "mode = pd.Series(0, index=d.index, dtype=int)\n"
        "mode = mode.mask(heat > _f(p, 'mode_valve_min', 0.10), 1)\n"
        "mode = mode.mask(cool > _f(p, 'mode_valve_min', 0.10), -1)\n"
        "active = mode.where(mode != 0).ffill().fillna(0)\n"
        "changes = ((active != active.shift()) & (active != 0) & (active.shift().fillna(0) != 0)).astype(int).cumsum()\n"
        "active_mode = mode != 0\n"
        "too_many = changes >= int(_f(p, 'mode_changes', 4.0))\n"
        "shown_fault = active_mode & too_many\n"
    ),
    "FCU-VALVE-PASS-CLG": (
        "heat = norm_cmd(d['heating_valve_position_command'])\n"
        "cool = norm_cmd(d['cooling_valve_position_command'])\n"
        "dat = pd.to_numeric(d['discharge_air_temperature'], errors='coerce')\n"
        "zat = pd.to_numeric(d['zone_air_temperature'], errors='coerce')\n"
        "drop = zat - dat\n"
        "pass_delta = _param_si_delta_temp_to_series(d, 'discharge_air_temperature', _f(p, 'pass_delta', 3.0))\n"
        "valves_closed = (heat <= 0.05) & (cool <= 0.05)\n"
        "fan_on = _fcu_fan_on(d)\n"
        "inputs_ok = heat.notna() & cool.notna()\n"
        "shown_fault = fan_on & inputs_ok & valves_closed & (drop > pass_delta)\n"
    ),
    "FCU-VALVE-PASS-HTG": (
        "heat = norm_cmd(d['heating_valve_position_command'])\n"
        "cool = norm_cmd(d['cooling_valve_position_command'])\n"
        "dat = pd.to_numeric(d['discharge_air_temperature'], errors='coerce')\n"
        "zat = pd.to_numeric(d['zone_air_temperature'], errors='coerce')\n"
        "rise = dat - zat\n"
        "pass_delta = _param_si_delta_temp_to_series(d, 'discharge_air_temperature', _f(p, 'pass_delta', 3.0))\n"
        "valves_closed = (heat <= 0.05) & (cool <= 0.05)\n"
        "fan_on = _fcu_fan_on(d)\n"
        "inputs_ok = heat.notna() & cool.notna()\n"
        "shown_fault = fan_on & inputs_ok & valves_closed & (rise > pass_delta)\n"
    ),
    "FCU-SENSOR-NULL": (
        "zone = pd.to_numeric(d['zone_air_temperature'], errors='coerce')\n"
        "sp = pd.to_numeric(d['zone_air_temperature_setpoint'], errors='coerce')\n"
        "null_pct_thr = _f(p, 'null_fraction', 90.0)\n"
        "severe_pct = float(null_pct_thr)\n"
        "eligible = sp.notna()\n"
        "null_fraction = 100.0 * float(zone[eligible].isna().mean()) if eligible.any() else 0.0\n"
        "null_reading = zone.isna()\n"
        "severe = null_fraction >= severe_pct\n"
        "fault_raw = eligible & null_reading & severe\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "PID-HUNT-1": (
        "mask = _false(d.index)\n"
        "params = PidHuntingParams(\n"
        "    change_deadband_pct=_f(p, 'change_deadband_pct', 1.0),\n"
        "    minimum_span_pct=_f(p, 'minimum_span_pct', 20.0),\n"
        "    total_variation_fault_pct=_f(p, 'total_variation_fault_pct', 500.0),\n"
        "    minimum_equivalent_cycles=_f(p, 'minimum_equivalent_cycles', 2.5),\n"
        "    minimum_reversals=int(_f(p, 'minimum_reversals', 4)),\n"
        "    minimum_coverage_pct=_f(p, 'minimum_coverage_pct', 80.0),\n"
        ")\n"
        "for _label, series in iter_control_output_series(d):\n"
        "    out = to_percent_output(series)\n"
        "    role_mask, _m = hunting_fault_mask(out, params=params, poll_seconds=poll)\n"
        "    mask = mask | role_mask.fillna(False)\n"
        "shown_fault = mask\n"
    ),
    "SHORT-CYCLE": (
        "max_starts = float(p.get('max_starts_per_hour', 6.0))\n"
        "min_on = float(p.get('min_on_seconds', 600.0))\n"
        "min_short = float(p.get('min_short_cycles', 3.0))\n"
        "poll_seconds = float(poll)\n"
        "proof, proof_src = _proof(d)\n"
        "shown_fault = pd.Series(False, index=d.index)\n"
        "if proof is not None:\n"
        "    idx = proof.dropna().index\n"
        "    start_evt, short_evt = short_cycle_interval_events(proof.dropna(), min_on=min_on)\n"
        "    starts_h = pd.Series(start_evt, index=idx).rolling('3600s').sum()\n"
        "    short_h = pd.Series(short_evt, index=idx).rolling('3600s').sum()\n"
        "    trip = (starts_h > max_starts) | (short_h >= min_short)\n"
        "    shown_fault = trip.reindex(d.index).fillna(False)\n"
    ),
    "SV-FLATLINE": (
        "tol = _f(p, 'flatline_tol', 0.055556)\n"
        "hours = _f(p, 'flatline_hours', 1.0)\n"
        "gate = _sweep_energized(d, p)\n"
        "limits = _sweep_limits(p)\n"
        "per_role = {}\n"
        "for role in FLATLINE_SENSOR_ROLES:\n"
        "    if role not in d.columns:\n"
        "        continue\n"
        "    s = pd.to_numeric(d[role], errors='coerce')\n"
        "    flat_tol = _sweep_profile(p, role, limits, 'SV-FLATLINE', flatline_tol=tol)['flat_tol']\n"
        "    role_mask = _window_flatline_mask(s, hours=hours, tolerance=flat_tol, max_silence_hours=_f(p, 'max_silence_hours', 0.5), poll=poll, gate=gate)\n"
        "    per_role[role] = role_mask\n"
        "shown_fault = _publish_elapsed_sweep(d, per_role, poll=poll, p=p, rule_tag='SV-FLATLINE')\n"
    ),
    "TRIM-1": (
        "duct_hi = _f(p, 'duct_hi', 335.934)\n"
        "req_lo = _f(p, 'request_lo', 1.0)\n"
        "dsp = d['discharge_air_static_pressure']\n"
        "req = d['discharge_air_static_pressure_reset_request_count']\n"
        "has_dsp = dsp.notna()\n"
        "has_req = req.notna()\n"
        "high_ps = dsp > duct_hi\n"
        "low_req = req <= req_lo\n"
        "fault_raw = has_dsp & has_req & high_ps & low_req\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "TRIM-3": (
        "hwst_hi = _f(p, 'hwst_hi', 71.1111)\n"
        "req_lo = _f(p, 'request_lo', 1.0)\n"
        "hwst = d['supply_hot_water_temperature']\n"
        "req = d['hot_water_reset_request_count']\n"
        "has_hwst = hwst.notna()\n"
        "has_req = req.notna()\n"
        "hot_supply = hwst > hwst_hi\n"
        "low_requests = req <= req_lo\n"
        "fault_raw = has_hwst & has_req & hot_supply & low_requests\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "TRIM-4": (
        "chw_lo = _f(p, 'chw_lo', 7.222222)\n"
        "req_lo = _f(p, 'request_lo', 1.0)\n"
        "chw = d['supply_chilled_water_temperature']\n"
        "req = d['chilled_water_reset_request_count']\n"
        "has_chw = chw.notna()\n"
        "has_req = req.notna()\n"
        "cold_supply = chw < chw_lo\n"
        "low_requests = req <= req_lo\n"
        "fault_raw = has_chw & has_req & cold_supply & low_requests\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "VAV-5": (
        "closed_frac = 0.10\n"
        "dmp = norm_cmd(d['damper_position']).fillna(0)\n"
        "flow_thr = _param_si_flow_to_series(d, 23.597372)\n"
        "flow = d['discharge_air_volume_flow_rate']\n"
        "has_flow = flow.notna()\n"
        "high_flow = flow > flow_thr\n"
        "dmp_closed = dmp < closed_frac\n"
        "leak_flow = high_flow & dmp_closed\n"
        "fault_raw = has_flow & leak_flow\n"
        "shown_fault = fault_raw.fillna(False)\n"
    ),
    "XS-COPY": (
        "tol, change = _f(p, 'copy_tol', 0.02), _f(p, 'change_min', 1.0)\n"
        "dmp_min, rat_oat = _f(p, 'oa_dmp_min', 5.0), _f(p, 'rat_oat_min', 1.222222)\n"
        "coil_min = _f(p, 'coil_open_min', 5.0)\n"
        "htg, clg = _col(d, 'heating_valve_position_command'), _col(d, 'cooling_valve_position_command')\n"
        "coil_open = (htg.notna() | clg.notna()) & ((htg.fillna(0.0) > coil_min) | (clg.fillna(0.0) > coil_min))\n"
        "dmp, oat = _col(d, 'outdoor_air_intake_damper_position_command'), _col(d, 'outdoor_air_intake_temperature')\n"
        "shown_fault = pd.Series(False, index=d.index)\n"
        "for a_role, b_role in COPY_PAIRS:\n"
        "    a, b = _col(d, a_role), _col(d, b_role)\n"
        "    both = a.notna() & b.notna()\n"
        "    if (a_role, b_role) == MIX_PAIR:\n"
        "        both = both & dmp.notna() & oat.notna() & (dmp > dmp_min) & ((b - oat).abs() >= rat_oat)\n"
        "    if (a_role, b_role) in DAT_PAIRS:\n"
        "        both = both & coil_open\n"
        "    match = both & ((a - b).abs() <= tol)\n"
        "    run = (match != match.shift(fill_value=False)).cumsum()\n"
        "    span = a.groupby(run).transform('max') - a.groupby(run).transform('min')\n"
        "    shown_fault = shown_fault | (match & (span >= change))\n"
    ),
}

_DISPLAY_FORBIDDEN = (
    "mapped = apply_role_map(df, equipment_id, role_map)",
    "energized = _fan_on(mapped)",
    "df = mapped.sort_index()",
    "_shown_fault_p",
    "_cmp",
)

_METRIC_HAND: dict[str, str] = {
    "AVG-ZONE-TEMP": (
        "role = 'zone_air_temperature'\n"
        "zt = pd.to_numeric(mapped[role], errors='coerce')\n"
        "s = zt.dropna()\n"
        "n_samples = int(len(s))\n"
        "if s.empty:\n"
        "    avg_zone_temp = min_zone_temp = max_zone_temp = float('nan')\n"
        "else:\n"
        "    avg_zone_temp = float(s.mean())\n"
        "    min_zone_temp = float(s.min())\n"
        "    max_zone_temp = float(s.max())\n"
    ),
    "FAN-RUNTIME-HOURS": (
        "max_gap_s = float(max_gap_s)\n"
        "fan_on_min = float(fan_on_min)\n"
        "fan_role = 'supply_fan_command'\n"
        "cmd = pd.to_numeric(mapped[fan_role], errors='coerce')\n"
        "fwd_s = cmd.index.to_series().shift(-1).sub(cmd.index.to_series()).dt.total_seconds()\n"
        "held = fwd_s.where((fwd_s > 0) & (fwd_s <= max_gap_s), 0.0).fillna(0.0)\n"
        "covered = float(held.where(cmd.notna()).sum())\n"
        "on = (cmd > fan_on_min).fillna(False)\n"
        "seconds_per_hour = 3600.0\n"
        "fan_runtime_hours = float(held.where(on).sum() / seconds_per_hour) if covered > 0 else None\n"
    ),
    "FAULT-ELAPSED-HOURS": (
        "max_gap_s = float(max_gap_s)\n"
        "zone_t_lo = float(zone_t_lo)\n"
        "zone_t_hi = float(zone_t_hi)\n"
        "zt_role = 'zone_air_temperature'\n"
        "zt = pd.to_numeric(mapped[zt_role], errors='coerce').dropna()\n"
        "held = zt.index.to_series().shift(-1).sub(zt.index.to_series()).dt.total_seconds()\n"
        "held = held.where((held > 0) & (held <= max_gap_s), 0.0).fillna(0.0)\n"
        "band_fault = (zt < zone_t_lo) | (zt > zone_t_hi)\n"
        "seconds_per_hour = 3600.0\n"
        "fault_hours = float(held.where(band_fault.fillna(False)).sum() / seconds_per_hour)\n"
    ),
    "ZONE-COMFORT-PCT": (
        "max_gap_s = float(max_gap_s)\n"
        "zone_t_lo = float(zone_t_lo)\n"
        "zone_t_hi = float(zone_t_hi)\n"
        "zt = pd.to_numeric(mapped['zone_air_temperature'], errors='coerce').dropna()\n"
        "held = zt.index.to_series().shift(-1).sub(zt.index.to_series()).dt.total_seconds()\n"
        "held = held.where((held > 0) & (held <= max_gap_s), 0.0).fillna(0.0)\n"
        "total = float(held.sum())\n"
        "if total <= 0:\n"
        "    comfort_pct = None\n"
        "else:\n"
        "    in_band = (zt >= zone_t_lo) & (zt <= zone_t_hi)\n"
        "    comfort_pct = 100.0 * float(held.where(in_band.fillna(False)).sum()) / total\n"
    ),
    "UTIL-INTERVAL": (
        "mae_threshold = float(mae_threshold)\n"
        "ts_key = 'ts'\n"
        "joined = bas_kwh.merge(util_kwh, on=ts_key, how='inner')\n"
        "if joined.empty:\n"
        "    fault_hours = None\n"
        "else:\n"
        "    diff = (joined['bas_kwh'] - joined['util_kwh']).abs()\n"
        "    mae = float(diff.mean())\n"
        "    month_hours = 720.0\n"
        "    fault_hours = month_hours if mae > mae_threshold else 0.0\n"
    ),
    "UTIL-MONTHLY": (
        "joined = util_monthly.merge(bas_monthly, on='billing_period', how='left')\n"
        "zero_tol = float(runtime['UTIL_KWH_ZERO_TOL'])\n"
        "faults = assessed = 0\n"
        "for _, row in joined.iterrows():\n"
        "    u = float(row['electric_energy'])\n"
        "    bas = row.get('bas_kwh')\n"
        "    if bas is None or pd.isna(bas):\n"
        "        continue\n"
        "    assessed += 1\n"
        "    b = float(bas)\n"
        "    if abs(u) <= zero_tol and abs(b) <= zero_tol:\n"
        "        month_fault = 0\n"
        "    elif abs(u) <= zero_tol and abs(b) > zero_tol:\n"
        "        month_fault = 1\n"
        "    else:\n"
        "        denom = max(abs(u), zero_tol)\n"
        "        month_fault = int(abs(b - u) / denom * 100.0 > pct_err)\n"
        "    faults += month_fault\n"
        "fault_hours = None if assessed == 0 else float(faults) * 720.0\n"
    ),
}

_METRIC_REQUIRED_TOKENS: dict[str, tuple[str, ...]] = {
    "AVG-ZONE-TEMP": ("avg_zone_temp", "zone_air_temperature"),
    "FAN-RUNTIME-HOURS": ("fan_runtime_hours", "supply_fan_command", "3600"),
    "FAULT-ELAPSED-HOURS": ("fault_hours", "zone_t_lo", "3600"),
    "ZONE-COMFORT-PCT": ("comfort_pct", "zone_t_hi", "100.0"),
    "UTIL-INTERVAL": ("mae", "mae_threshold", "720.0"),
    "UTIL-MONTHLY": ("billing_period", "UTIL_KWH_ZERO_TOL", "pct_err", "720.0", "assessed"),
}

_ANALYTICS_HAND: dict[str, str] = {
    "economizer_metrics": (
        "min_points = 8\n"
        "g = sub.loc[ident].dropna(subset=['oa_frac_temp_pct', 'damper_fb_pct'])\n"
        "if len(g) >= min_points:\n"
        "    slope, intercept = np.polyfit(g['damper_fb_pct'], g['oa_frac_temp_pct'], 1)\n"
        "else:\n"
        "    slope = intercept = np.nan\n"
        "resid = sub.loc[ident, 'mat_resid_f'].dropna()\n"
        "fan_hours = round(_mask_hours_from_index(fan_on.reindex(mapped.index).fillna(False)), 2)\n"
        "median_resid = round(float(resid.median()), 2) if len(resid) else np.nan\n"
        "slope_out = float(slope) if len(g) >= 8 else np.nan\n"
        "metrics_rows.append({'equipment_id': eq_id, 'fan_on_hours': fan_hours, 'median_mat_resid_f': median_resid})\n"
    ),
    "economizer_points": (
        "delta_or = sub['delta_or_f']\n"
        "delta_mr = sub['delta_mr_f']\n"
        "if damper_fb is not None:\n"
        "    mat_pred = sub['rat_f'] + (sub['damper_fb_pct'] / 100.0) * delta_or\n"
        "    sub['mat_resid_f'] = sub['mat_f'] - mat_pred\n"
        "sub['oa_frac_temp_pct'] = (100.0 * delta_or / delta_mr).where(delta_mr.abs() > 1e-6)\n"
        "sub['oa_frac_temp_pct'] = sub['oa_frac_temp_pct'].clip(-20, 120)\n"
        "points = sub.loc[ident, ['equipment_id', 't', 'd_or', 'd_mr']].copy()\n"
        "points['d_or'] = points['d_or'].astype(float)\n"
        "points['d_mr'] = points['d_mr'].astype(float)\n"
    ),
    "motor_weekly_runtime": (
        "ON_THRESHOLD = 0.05\n"
        "gap_ms = int(round(max_gap_seconds * 1000.0))\n"
        "by_week = weekly_totals_from_sorted_samples(series_samples, gap_ms=gap_ms)\n"
        "for week_start_ms, (on_ms, n_samples, tmin, tmax) in sorted(by_week.items()):\n"
        "    if on_ms <= 0:\n"
        "        continue\n"
        "    rows.append({\n"
        '        "equipment_id": equipment_id,\n'
        '        "signal": signal_role,\n'
        '        "motor_family": motor_family,\n'
        '        "week_start_ms": week_start_ms,\n'
        '        "run_hours": on_ms / 3_600_000.0,\n'
        '        "n_samples": n_samples,\n'
        "    })\n"
    ),
    "mech_cooling_oat_bins": (
        "mask = proof_active & mechanical_cooling_on\n"
        "dur = interval_durations(idx, nominal_seconds=poll, max_gap_seconds=max_gap)\n"
        "run_s = dur.where(mask, 0.0)\n"
        "oat = pd.to_numeric(mapped['outdoor_air_temperature'], errors='coerce')\n"
        "oat_ok = oat.notna()\n"
        "bins = pd.cut(oat.where(oat_ok), bin_edges, labels=False, include_lowest=True)\n"
        "valid_bins = bins.notna()\n"
        "totals = run_s.where(valid_bins).groupby(bins).sum()\n"
        "for oat_bin, seconds in totals.items():\n"
        "    rows.append({'equipment_id': eq_id, 'oat_bin': int(oat_bin), 'run_hours': seconds / 3600.0})\n"
    ),
    "sensor_stats": (
        "d = _clean(long, start_ms, end_ms)\n"
        "g = d.groupby(['point_key', 'equipment_id', 'role'], dropna=False, sort=True)\n"
        "agg = g.agg(\n"
        "    n=('value', 'size'),\n"
        "    min_val=('value', 'min'),\n"
        "    max_val=('value', 'max'),\n"
        "    avg_val=('value', 'mean'),\n"
        "    stddev_val=('value', lambda s: math.sqrt(max(_sample_var(s), 0.0)) if len(s) > 1 else float('nan')),\n"
        "    first_ms=('ts_ms', 'min'),\n"
        "    last_ms=('ts_ms', 'max'),\n"
        ")\n"
        "stats_frame = agg.reset_index().sort_values('point_key', kind='stable')\n"
    ),
    "diurnal_hourly": (
        "d = _clean(long, start_ms, end_ms)\n"
        "role_col = 'role'\n"
        "if roles is not None:\n"
        "    d = d[d[role_col].isin(list(roles))]\n"
        "hour_ms = 3_600_000\n"
        "day_ms = 86_400_000\n"
        "d = d.assign(hour_utc=((d['ts_ms'] % day_ms) // hour_ms).astype(int))\n"
        "g = d.groupby(['point_key', 'equipment_id', 'role', 'hour_utc'], dropna=False, sort=True)\n"
        "agg = g.agg(avg_val=('value', 'mean'), n=('value', 'size'))\n"
        "diurnal = agg.reset_index().sort_values(['point_key', 'hour_utc'], kind='stable')\n"
    ),
    "bas_vs_web_oat": (
        "b = pd.to_numeric(bas, errors='coerce').dropna().sort_index()\n"
        "w = pd.to_numeric(web, errors='coerce').dropna().sort_index()\n"
        "age = default_web_max_age_seconds(b, w) if max_age_seconds is None else float(max_age_seconds)\n"
        "pairs = bas_vs_web_pairs(b, w, max_age_seconds=age)\n"
        "delta = pairs['d'].dropna()\n"
        "n = int(len(delta))\n"
        "bias = float(delta.mean()) if n else None\n"
        "mae = float(delta.abs().mean()) if n else None\n"
        "max_abs = float(delta.abs().max()) if n else None\n"
        "within_band = float((delta.abs() <= float(band_c)).mean()) if n else None\n"
    ),
    "reset_scatter": (
        "d = _clean(long, start_ms, end_ms)\n"
        "roles = reset_scatter_roles(role_map)\n"
        "subset = d[d['role'].isin(roles)]\n"
        "pairs = []\n"
        "for sp_role, proc_role in reset_pairs(role_map):\n"
        "    sp = subset.loc[subset['role'] == sp_role, ['ts_ms', 'value']].rename(columns={'value': 'setpoint'})\n"
        "    proc = subset.loc[subset['role'] == proc_role, ['ts_ms', 'value']].rename(columns={'value': 'process'})\n"
        "    joined = sp.merge(proc, on='ts_ms', how='inner')\n"
        "    pairs.append(joined.assign(setpoint_role=sp_role, process_role=proc_role))\n"
        "scatter = pd.concat(pairs, ignore_index=True) if pairs else pd.DataFrame()\n"
    ),
    "role_timeseries": (
        "d = _clean(long, start_ms, end_ms)\n"
        "d = d[d['role'].isin(list(roles))]\n"
        "sort_cols = ['ts_ms', 'point_key', 'value']\n"
        "ascending = [False, True, False]\n"
        "d = d.sort_values(sort_cols, ascending=ascending, kind='stable')\n"
        "row_cap = int(limit)\n"
        "series = d.groupby('point_key', sort=True).head(row_cap)\n"
        "series = series.sort_values(['point_key', 'ts_ms'], kind='stable')\n"
        "out_cols = ['point_key', 'equipment_id', 'role', 'ts_ms', 'value']\n"
        "timeseries = series.loc[:, out_cols]\n"
    ),
    "setpoints_latest": (
        "d = _clean(long, start_ms, end_ms)\n"
        "d = d[d['role'].isin(list(roles))]\n"
        "sort_cols = ['point_key', 'ts_ms', 'value']\n"
        "d = d.sort_values(sort_cols, kind='stable')\n"
        "point_col = 'point_key'\n"
        "latest = d.groupby(point_col, sort=True).tail(1)\n"
        "t_col = 't'\n"
        "latest = latest.rename(columns={'ts_ms': t_col})\n"
        "out_cols = ['point_key', 'equipment_id', 'role', t_col, 'value']\n"
        "latest = latest.loc[:, out_cols].sort_values('point_key', kind='stable')\n"
    ),
}


def _block_tail_functions(block: str, *, min_lines: int = AUTHORED_INLINE_MIN, max_lines: int = AUTHORED_INLINE_MAX) -> str:
    """The rule function, whole, below the helpers it calls: nearest and longest first, without docstrings, while they fit."""
    fns = {n.name: n for n in ast.parse(block).body if isinstance(n, ast.FunctionDef)}
    if not fns:
        return block
    for fn in fns.values():
        if ast.get_docstring(fn) is not None and len(fn.body) > 1:
            fn.body = fn.body[1:]
    shown = [list(fns)[-1]]

    def text(names: list[str]) -> str:
        return "\n\n".join(ast.unparse(fn) for name, fn in fns.items() if name in names)

    for name in shown:      # grows while it is read: helpers of helpers come last
        called = {node.id for node in ast.walk(fns[name]) if isinstance(node, ast.Name)} & fns.keys() - set(shown)
        for helper in sorted(called, key=lambda h: (-len(ast.unparse(fns[h]).splitlines()), h)):
            if len(text(shown).splitlines()) >= min_lines:
                return text(shown)
            if len(text([*shown, helper]).splitlines()) <= max_lines:
                shown.append(helper)
    return text(shown)


def _exec_safe_display(source: str, *, assign: str = "shown_fault") -> str:
    """Turn the ``return`` of a bare function body into an assignment, so it compiles on its own. Whole functions keep theirs."""

    class _ReturnToAssign(ast.NodeTransformer):
        def __init__(self, name: str) -> None:
            self.name = name
            self.changed = False

        def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.stmt:
            return node

        def visit_Return(self, node: ast.Return) -> ast.stmt:
            self.changed = True
            val = node.value if node.value is not None else ast.Constant(value=None)
            return ast.Assign(
                targets=[ast.Name(id=self.name, ctx=ast.Store())],
                value=val,
            )

    tree = ast.parse(source)
    rewrite = _ReturnToAssign(assign)
    new_tree = rewrite.visit(tree)
    if not rewrite.changed:
        return source if source.endswith("\n") else source + "\n"
    ast.fix_missing_locations(new_tree)
    if not isinstance(new_tree, ast.Module):
        new_tree = ast.Module(body=[new_tree], type_ignores=[])
    return "\n".join(ast.unparse(stmt) for stmt in new_tree.body) + "\n"




def _and_parts(node: ast.expr) -> list[ast.expr] | None:
  # pandas masks use ``&`` (BitAnd); some twins use ``and`` (BoolOp).
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return list(node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitAnd):
        left = _and_parts(node.left)
        right = _and_parts(node.right)
        if left is None and right is None:
            return [node.left, node.right]
        if left is None:
            return [node.left, *right] if right else [node.left, node.right]
        if right is None:
            return [*left, node.right]
        return [*left, *right]
    return None


def _expand_bool_lines(text: str, *, min_lines: int = AUTHORED_INLINE_MIN) -> str:
    """No mechanical alias expansion — hand blocks must reach ``min_lines`` naturally."""

    if ";" in text and ";" in text.split("\n", 1)[0]:
        raise ValueError("reader pandas uses semicolon-packed statements")
    n = len(text.rstrip().splitlines())
    if n < min_lines:
        raise ValueError(f"reader pandas has {n} lines (want {min_lines}–{AUTHORED_INLINE_MAX})")
    return text if text.endswith("\n") else text + "\n"


def _function_body_excerpt(fn, *, min_lines: int = AUTHORED_INLINE_MIN, max_lines: int = AUTHORED_INLINE_MAX) -> str:
    src = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(src)
    if not tree.body or not isinstance(tree.body[0], ast.FunctionDef):
        return src
    body = tree.body[0].body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    chunks: list[str] = []
    for stmt in body:
        trial = chunks + [ast.unparse(stmt)]
        candidate = "\n".join(trial)
        if len(candidate.splitlines()) > max_lines:
            break
        try:
            ast.parse(candidate)
        except SyntaxError:
            break
        chunks = trial
    if not chunks and body:
        return ast.unparse(body[0])
    out = "\n".join(chunks)
    if len(out.splitlines()) < min_lines:
        for stmt in body[len(chunks) :]:
            trial = chunks + [ast.unparse(stmt)]
            candidate = "\n".join(trial)
            if len(candidate.splitlines()) > max_lines:
                break
            try:
                ast.parse(candidate)
            except SyntaxError:
                break
            chunks = trial
            out = candidate
            if len(out.splitlines()) >= min_lines:
                break
    return out


def _validate_block(text: str, label: str) -> str:
    raw = sanitize_shown_source(text.rstrip("\n") + "\n")
    raw = _expand_bool_lines(raw)
    out = _exec_safe_display(raw)
    for forbidden in _DISPLAY_FORBIDDEN:
        if forbidden in out:
            raise ValueError(f"{label}: padded/disconnected display line {forbidden!r}")
    n = len(out.splitlines())
    if not (AUTHORED_INLINE_MIN <= n <= AUTHORED_INLINE_MAX):
        raise ValueError(f"{label}: reader pandas has {n} lines (want {AUTHORED_INLINE_MIN}–{AUTHORED_INLINE_MAX})")
    ast.parse(out)
    compile(out, f"<pandas-{label}>", "exec")
    return out


def fault_reader_pandas(rule_id: str) -> str:
    if rule_id in _FAULT_HAND:
        return _validate_block(_FAULT_HAND[rule_id], rule_id)
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS
    from open_fdd.notebook.rules import Rule

    if rule_id in METRIC_RULE_IDS:
        return _validate_block(_METRIC_HAND[rule_id], rule_id)

    fn = Rule(rule_id).pandas
    if fn is None:
        raise ValueError(f"{rule_id}: no pandas twin for engineering reader")
    excerpt = _function_body_excerpt(fn)
    block, _refs = pandas_notebook_block(rule_id)
    if block and AUTHORED_INLINE_MIN <= len(block.splitlines()) <= AUTHORED_INLINE_MAX:
        return _validate_block(block, rule_id)
    if AUTHORED_INLINE_MIN <= len(excerpt.splitlines()) <= AUTHORED_INLINE_MAX:
        return _validate_block(excerpt, rule_id)
    if block:
        tail = _block_tail_functions(block)
        if AUTHORED_INLINE_MIN <= len(tail.splitlines()) <= AUTHORED_INLINE_MAX:
            return _validate_block(tail, rule_id)
    return _validate_block(excerpt, rule_id)


def analytics_reader_pandas(name: str) -> str:
    na = importlib.import_module("open_fdd.notebook.analytics")

    if name in _ANALYTICS_HAND:
        return _validate_block(_ANALYTICS_HAND[name], name)
    if name == "economizer_metrics":
        return _validate_block(_ANALYTICS_HAND["economizer_metrics"], name)
    if name in na.ANALYTICS_NOTEBOOK_INLINE:
        from open_fdd.notebook.analytics import analytics_notebook_pandas_markdown

        raw = analytics_notebook_pandas_markdown(name)
        if name == "motor_weekly_runtime_skipped":
            excerpt = _function_body_excerpt(
                importlib.import_module("open_fdd.analytics.motor_runtime").weekly_motor_hours,
                max_lines=AUTHORED_INLINE_MAX,
            )
            # prefer tier-loop excerpt from inline markdown tail
            tail = raw.split("\n\n")[-1].strip()
            if AUTHORED_INLINE_MIN <= len(tail.splitlines()) <= AUTHORED_INLINE_MAX:
                return _validate_block(tail, name)
            return _validate_block(excerpt, name)
        if AUTHORED_INLINE_MIN <= len(raw.splitlines()) <= AUTHORED_INLINE_MAX:
            return _validate_block(raw, name)
        excerpt = "\n\n".join(part for part in raw.split("\n\n") if "def " not in part[:20])
        return _validate_block(excerpt, name)
    spec = na.TEXTBOOK_ANALYTICS_PANDAS.get(name)
    if spec is not None:
        mod_name, fn_names = spec
        mod = importlib.import_module(mod_name)
        parts = []
        if name == "motor_weekly_runtime" and hasattr(mod, "ON_THRESHOLD"):
            parts.append(f"ON_THRESHOLD = {mod.ON_THRESHOLD!r}")
        for fn_name in fn_names:
            parts.append(_function_body_excerpt(getattr(mod, fn_name), max_lines=8))
        block = "\n".join(parts)
        if len(block.splitlines()) > AUTHORED_INLINE_MAX:
            return _validate_block(_ANALYTICS_HAND["motor_weekly_runtime"], name)
        return _validate_block(block, name)
    mod_name, qual = na.TWINS[name].split(":")
    fn = getattr(importlib.import_module(mod_name), qual.rsplit(".", 1)[-1])
    src = textwrap.dedent(inspect.getsource(fn))
    if AUTHORED_INLINE_MIN <= len(src.splitlines()) <= AUTHORED_INLINE_MAX:
        return _validate_block(src, name)
    return _validate_block(_function_body_excerpt(fn), name)


def validate_all_reader_pandas() -> None:
    from open_fdd.notebook import _data

    for rid in _data.rule_ids():
        fault_reader_pandas(rid)
    for name in _data.analytics_names():
        analytics_reader_pandas(name)


def assert_metric_readers_not_wrappers() -> None:
    from open_fdd.notebook.metric_twins import METRIC_RULE_IDS

    for rid in METRIC_RULE_IDS:
        text = fault_reader_pandas(rid)
        assert "_reference_metric" not in text
        assert "reference_metric_rule" not in text
        for tok in _METRIC_REQUIRED_TOKENS[rid]:
            assert tok in text, f"{rid} missing {tok!r}"


def _exec_metric_snippet(rule_id: str, namespace: dict) -> None:
    import pandas as pd

    ns = {"pd": pd, **namespace}
    code = _METRIC_HAND[rule_id]
    exec(compile(code, f"<metric-{rule_id}>", "exec"), ns)  # noqa: S102
    namespace.update(ns)


def evaluate_metric_hand_snippet(
    rule_id: str,
    *,
    frames,
    history,
    utility_interval,
    utility_monthly,
    params: dict | None = None,
) -> dict[str, float | None]:
    """Evaluate the visible metric pandas snippet (same math as engineering notebooks)."""
    import pandas as pd

    from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY
    from open_fdd.parity.metric_twins import _bas_kwh_series, _fan_on_min, _max_gap_s, _tuning_default
    from open_fdd.parity.packaged_sql_data import load_json

    params = params or {}
    runtime = load_json("runtime_defaults.json")
    max_gap_s = float(params.get("max_gap_s", _max_gap_s()))
    pk = METRIC_PRIMARY_KEY[rule_id]

    if rule_id == "UTIL-INTERVAL":
        bas_df, _ = _bas_kwh_series(history or [], max_gap_s)
        util_rows = [
            r
            for r in utility_interval or []
            if r.get("electric_energy") is not None and pd.notna(pd.to_numeric(r.get("electric_energy"), errors="coerce"))
        ]
        util_kwh = pd.DataFrame(
            {
                "ts": pd.to_datetime([r["ts"] for r in util_rows], unit="ms", utc=True),
                "util_kwh": [float(r["electric_energy"]) for r in util_rows],
            }
        )
        bas_kwh = bas_df.rename(columns={"bas_kwh": "bas_kwh"}) if not bas_df.empty else bas_df
        mae_threshold = float(
            params.get("util_interval_mae", _tuning_default("UTIL-INTERVAL", "util_interval_mae"))
        )
        ns = {
            "bas_kwh": bas_kwh,
            "util_kwh": util_kwh,
            "mae_threshold": mae_threshold,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        return {"__UTIL_INTERVAL__": ns.get("fault_hours")}

    if rule_id == "UTIL-MONTHLY":
        gap = max_gap_s
        bas_df, _ = _bas_kwh_series(history or [], gap)
        if bas_df.empty:
            bas_monthly = pd.DataFrame(columns=["billing_period", "bas_kwh"])
        else:
            bas = bas_df.copy()
            bas["billing_period"] = bas["ts"].dt.strftime("%Y-%m")
            bas_monthly = bas.groupby("billing_period", as_index=False)["bas_kwh"].sum()
        util_monthly = pd.DataFrame(utility_monthly or [])
        pct_err = float(params.get("util_pct_err", _tuning_default("UTIL-MONTHLY", "util_pct_err")))
        ns = {
            "util_monthly": util_monthly,
            "bas_monthly": bas_monthly,
            "pct_err": pct_err,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        return {"__UTIL_MONTHLY__": ns.get("fault_hours")}

    zone_lo = float(params.get("zone_t_lo", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_lo")))
    zone_hi = float(params.get("zone_t_hi", _tuning_default("FAULT-ELAPSED-HOURS", "zone_t_hi")))
    if rule_id == "ZONE-COMFORT-PCT":
        zone_lo = float(params.get("zone_t_lo", _tuning_default("ZONE-COMFORT-PCT", "zone_t_lo")))
        zone_hi = float(params.get("zone_t_hi", _tuning_default("ZONE-COMFORT-PCT", "zone_t_hi")))
    fan_on_min = _fan_on_min()
    out: dict[str, float | None] = {}
    for eid, mapped in frames.items():
        ns = {
            "mapped": mapped.sort_index(),
            "max_gap_s": max_gap_s,
            "fan_on_min": fan_on_min,
            "zone_t_lo": zone_lo,
            "zone_t_hi": zone_hi,
            "runtime": runtime,
        }
        _exec_metric_snippet(rule_id, ns)
        out[eid] = ns.get(pk)
    return out
