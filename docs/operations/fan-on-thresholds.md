# Run and fan-on thresholds

Repo-only reference (not published). It records the thresholds as shipped. Since 5.1.0 (#1916) the supply fan has one
fan-on test in SQL and pandas: the status above `FAN_ON_MIN` (0.05), else the command above it, else unknown (not on). A fan-gated
rule does not assess an unknown sample, and with neither point bound the rule is not assessed (SQL `fault_hours` NULL and
`covered_hours` 0, pandas SKIPPED_MISSING_ROLES; `FAN_STATE_RULES` lists them). The VAV box rules (no fan of their own) are the
exception and read an unbound fan as on. `FAN_ON_MIN`
is a runtime default in `sql/fdd/runtime_defaults.json` (the `{{FAN_ON_MIN}}` placeholder of every SQL rule) and a
constant in `open_fdd/rules/cookbook_catalog.py`; `tests/parity/test_fan_on.py` pins both and the run-proof threshold
to the same number. The roles
`supply_fan_operating_status`, `supply_fan_command`, `*_pump_*` and the other on/off roles are `boolean` in the roles
contract (0/1); the code also accepts a 0-1 fraction. `supply_fan_speed_command` is `PERCENT` (0-100).

| Location | Threshold | Units | Gates |
|---|---|---|---|
| `sql/fdd/run_proof.json` (`threshold`), SQL rules `operating_status > 0.05` | 0.05 | boolean or 0-1 fraction | the resolved run proof (`operating_status`) of every gated rule |
| SQL rules, own fan condition (`supply_fan_operating_status`) | `> {{FAN_ON_MIN}}` (0.05) | boolean or 0-1 fraction | fan on: AHU, ECON, FC, VAV rules and the SQL fan-restart holdoff |
| SQL rules, own fan condition (`supply_fan_command`, used when no status) | `> {{FAN_ON_MIN}}` (0.05) | boolean or 0-1 fraction | same rules, fallback proof |
| SQL chilled-water and condenser rules (`pump_operating_status`, `chiller_operating_status`, `compressor_operating_status`) | `> 0.05` | boolean or 0-1 fraction | CHW, CW and ECON-7 proof |
| SQL `CHW-*` / `CW-*` command fallback (`pump`) | `> 0.05` | boolean or 0-1 fraction | same proof, command fallback |
| SQL `CW-APR-1`, `CW-FAN-1` (`cooling_tower_fan_command`) | `>= 0.5` | boolean (0/1) | the fault condition itself (fan commanded on) |
| SQL `CMD-1` (`supply_fan_command` vs status) | both `> {{FAN_ON_MIN}}` (0.05) | boolean or 0-1 fraction | the command-versus-status mismatch |
| SQL `fan_runtime_hours.sql` | `supply_fan_command > {{FAN_ON_MIN}}` (0.05) | boolean or 0-1 fraction | fan runtime hours (command only, no status) |
| SQL `FC1` (`supply_fan_speed_command`) | `>= 100 - EPS_VFD_SPD` | PERCENT 0-100 | fan at full speed (not an on test) |
| `sql/analytics/motor_weekly_runtime.sql`, `mech_cooling_oat_bins.sql`, `economizer_metrics.sql` | `> 0.05` after dividing a value above 1.5 by 100 | boolean, 0-1 fraction or PERCENT | motor run hours, mechanical cooling bins, economizer fan-on time |
| `sql/analytics/box_plot_stats.sql` (`{proof_threshold}` from `run_proof.json`) | 0.05 | boolean or 0-1 fraction | the "only while the fan runs" filter |
| `open_fdd/rules/operational_gate.py` (`_series_on`, `threshold=0.05`; the fan proof passes `FAN_ON_MIN`) | `> 0.05` | boolean or 0-1 fraction, no magnitude guess | pandas fan, pump and compressor proof |
| `open_fdd/rules/cookbook_catalog.py` `FAN_ON_MIN`, `fan_on_mask` (GL36 `_fan`, FCU, COIL-PERF, FILTER-LOAD, XS-MIX, RESET-1, SCHED-1, CMD-1, SV-FLATLINE and SV-RATE energized tests) | `> 0.05` | boolean or 0-1 fraction | the pandas twin of the SQL fan-on test |
| `open_fdd/run_proof.py` (`>= 0.5`) | 0.5 | `require_run_proof` parameter, not a point | whether the run-proof gate is on |
| `open_fdd/analytics/motor_runtime.py` (`ON_THRESHOLD`) | 0.05 | boolean, 0-1 fraction or PERCENT | pandas twin of the motor run hours |
| `open_fdd/rules/cookbook_catalog.py` `SCHED-MOTOR-OFFHRS` | status `> 0.05`, else command `> 0.5`, except `supply_fan_command` (`> 0.05`, `FAN_ON_MIN`); the pump and tower fan commands keep `> 0.5` | boolean | ranked run proof of rule 85 |
| `open_fdd/rules/cookbook_catalog.py` `CHW-3` (`pump > 0.01`) | 0.01 | 0-1 fraction | pandas pump-on gate of the supply band rule |
| `nf-app/static/rcx.js` (`rcxAhuOnBuckets`), `rcx-overview.js` (`ON`) | `> 0.05` after `frac` (a value above 1 is divided by 100) | boolean, 0-1 fraction or PERCENT | AHU run buckets for the box plots and the weekly run chart |
| `nf-app/static/rcx-presets.js` (VAV box fan filter) | `> 0.5` after `frac` | boolean, 0-1 fraction or PERCENT | the browser-side fan-running filter of one VAV chart |

## Inconsistencies still open

- **`rcx-presets.js` uses 0.5, the other fan filters use 0.05.** A fan status or command of 0.05-0.5 (a slow VFD
  fraction, or 5-50 on a PERCENT scale) counts as running everywhere else but not in that chart.
- **Pandas `CHW-3` uses `pump > 0.01`, SQL uses `pump > 0.05`.** A pump command between 0.01 and 0.05 is on in
  pandas only. Not in the parity known-difference list; the parity datasets carry 0/1 commands.
- **Magnitude guess in the analytics SQL** (a value above 1.5 is a percent) differs from the rules, which read the
  value as given. A PERCENT point at 1.0-1.5 would be read as a fraction, so as fully on.
- **`fan_runtime_hours.sql` uses the command only**, while the run proof prefers the status.
- No 0.05 test is applied to a PERCENT 0-100 role in the rules. `supply_fan_speed_command` is only compared with
  `100 - EPS_VFD_SPD`.
