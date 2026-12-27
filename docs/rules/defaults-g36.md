---
title: Default tolerances and G36
parent: Rules
nav_order: 8
---

# Default tolerances and G36

Open-FDD's shipped tolerances are starting values. This page compares them with the published SI values in ASHRAE
Guideline 36-2018 (Tables 5.16.14.5 multi-zone VAV and 5.18.13.5 single-zone VAV, with
[Addendum u, 2021](https://www.ashrae.org/file%20library/technical%20resources/standards%20and%20guidelines/standards%20addenda/g36_2018_u_20210330.pdf)).
It is an audit, not a G36 compliance claim. This audit changes labels and documentation only; numeric defaults
and saved overrides are unchanged. Behavior changes are tracked in #1763.

## AHU fault-equation tolerances (multi-sensor equations)

| Parameter | Rules | Current default | G36-2018 SI | Status |
|---|---|---|---|---|
| SAT / RAT sensor error | FC2–FC12 `eps_sat`, `eps_rat` | 0.639 °C | 1 °C | Differs (current = 1.15 °F) |
| MAT sensor error | FC2, FC3, FC5, FC8, FC10, FC12 `eps_mat` | 0.639 °C | 3 °C | Differs |
| OAT sensor error | FC2, FC3, FC9–FC11 `eps_oat` | 0.639 °C | 1 °C local, 3 °C shared | Differs; needs placement metadata |
| Supply-fan temperature rise | FC5, FC8, FC9, FC11, FC12 `delta_supply_fan` | 0.306 °C | 1 °C multi-zone, 0.5 °C single-zone | Differs |
| Minimum \|OAT − RAT\| | FC6 `oat_rat_delta_min` | 2.78 °C | 6 °C | Differs |
| Airflow error | FC6 `eps_airflow` | 0.15 | 0.30 | Differs |
| VFD speed error | FC1 `eps_vfd_spd` | 0.13 | 0.05 | Differs (label corrected in 5.0.21) |
| Duct-static error | FC1 `eps_dsp` | 29.86 Pa | 25 Pa | Differs (current = 0.12 inH2O) |
| Operating-state changes | FC4 `delta_os_max` | 5 per hour | 7 in a trailing 60 min | Differs |
| Design minimum OA airflow | FC6 `min_flow_design` | 2359.7 L/s | Site-specific | Not a G36 constant; set per AHU |

G36 also gives 30 min mode-change suppression, 30 min alarm persistence and 120 min commissioning expiry. These are
three separate functions; their mapping to Open-FDD timers is tracked with #1758 and the one-timer contract.

## Sensor-validation starters (engineering proposals, not G36)

| Check | Current | Proposed starter (#1763) |
|---|---|---|
| Range confirm | per rule | 5 min |
| Flatline window / span | 1 h, 0.0556 °C | 1 h; 0.1 °C temperature, 0.5 %RH humidity |
| Missing data | SV-STALE gap rules | max(30 min, 3 expected intervals); COV-only data is not a fault by absence |
| Spike, unknown quantity | none | 25 % of declared rated span, adjacent samples ≤ 10 min apart |
| Rate per hour | role-specific | stays role-specific; unknown context is unassessed |

Each sensor takes the first value that exists, per field (SI, one source: `sensor_sweep_limits.json`):

| Order | Source |
|---|---|
| 1 | Saved sensor override (one point, by series id) |
| 2 | Saved equipment, then site, role override |
| 3 | Saved rule tuner (temperature flatline, rate) |
| 4 | Shipped role entry, then quantity starter (temperature, %RH, pressure band) |

Flow and power need a role entry; commands, setpoints, unknown quantities and non-SI units are unassessed, never PASS.
The FC equation tolerances above are separate and unchanged.

Sensor-error allowances belong in the multi-sensor equations above. They are not flatline tolerances, sensor
validity bands or setpoints. A constant reading can be legitimate (a well-controlled loop or idle equipment), so
flatline is a suspected-stuck indication only.

Limits of SV-FLATLINE, by design:

- It waits as long as the sensor's own steps ask for: 1 h for fine steps, 9 h for half degrees, 12 h for one degree, whole percent
  and coarser. A coarse sensor that gets stuck is found that much later.
- A sensor that changes fewer than three times, or fewer than 2.5 times a day, is reported as stuck, also when a very steady room is the
  reason: also a room that changes three times a day but then stands still for more than 9.6 hours. A stuck sensor with three or more
  jumps a day can pass.
- Two changes in the window that split it into stands no longer than the display explains (at most 9.6 hours) are not judged. The same
  readings come from a healthy sensor whose third change falls just outside the window.

A single odd reading counts for as long as it stands for. On data stored every 5 minutes, one value out of range is 5 minutes, long enough to
confirm SV-RANGE and SV-SPIKE. On 1-minute data it is 1 minute and is not confirmed. The same sensor can so be a short fault on a host that keeps
the last value of each 5 minutes and none on a host that keeps every reading.
- It needs four readings in a row, each at most 65 minutes after the last.

## Inputs that report rarely

- **Occupancy** that reports only when it changes is known for an hour after each change. The rest of the day is not judged by
  ZONE-TEMP-SP, ZONE-RH, ZONE-CO2-HI and VAV-1. Trend it at least once an hour, or use a schedule instead of the point.
- **Outdoor air** falls back to the web weather when the site's own sensor sent nothing in the whole window (ECON-4, OA-1 and the others that read
  outdoor air). The web differs from the sensor by a degree or two, which can turn into fault hours. SV-STALE reports the silent sensor.

## Known label and default issues

- FC1 `eps_vfd_spd` was labelled "GL36 default 5 %" with a 0.13 default. The label is corrected; the value is unchanged.
- FC7 `htg_full_min` and the pandas `clg_full_min` were labelled "GL36 99 %". Labels corrected. The pandas
  `clg_full_min` default is now 0.9, the SQL FC13 value (it was 0.01, below its own 0.5 minimum).
