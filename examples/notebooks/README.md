# Open-FDD engineering notebook library

One notebook per fault rule (92) and per analytics query (22). Family-scale parity notebooks (`faults_*.ipynb`) remain during the pilot; new paths below replace them after Codex approval.

## Featured engineering examples (pilot)

| ID | Kind | Notebook | Status |
|---|---|---|---|
| ECON-1 | Fault | [fault_detection/economizers/ECON-1.ipynb](fault_detection/economizers/ECON-1.ipynb) | Pilot |
| VAV-1 | Fault | [fault_detection/vav/VAV-1.ipynb](fault_detection/vav/VAV-1.ipynb) | Pilot |
| SV-SPIKE | Fault | [fault_detection/sensor_validation/SV-SPIKE.ipynb](fault_detection/sensor_validation/SV-SPIKE.ipynb) | Pilot |
| CHW-1 | Fault | [fault_detection/central_plant/CHW-1.ipynb](fault_detection/central_plant/CHW-1.ipynb) | Pilot |
| economizer_metrics | Analytics | [analytics/economizer_performance/economizer_metrics.ipynb](analytics/economizer_performance/economizer_metrics.ipynb) | Pilot |
| zone_comfort | Analytics | [analytics/zone_comfort/zone_comfort.ipynb](analytics/zone_comfort/zone_comfort.ipynb) | Pilot |

## Regenerate

`python scripts/gen_engineering_notebooks.py --pilot --out examples/notebooks --jobs 3` (pilot only). Full catalog: `--all` after approval.

Install: `pip install -e ".[notebook,datafusion]"` (open-fdd **4.6.2**).

## Canonical inventory (114)

### analytics/anomaly_detection

| Computation | Path | Built |
|---|---|---|
| `anomaly_series_coverage` | [analytics/anomaly_detection/anomaly_series_coverage.ipynb](analytics/anomaly_detection/anomaly_series_coverage.ipynb) | planned |
| `anomaly_zscore` | [analytics/anomaly_detection/anomaly_zscore.ipynb](analytics/anomaly_detection/anomaly_zscore.ipynb) | planned |

### analytics/economizer_performance

| Computation | Path | Built |
|---|---|---|
| `economizer_metrics` | [analytics/economizer_performance/economizer_metrics.ipynb](analytics/economizer_performance/economizer_metrics.ipynb) | ✓ |
| `economizer_points` | [analytics/economizer_performance/economizer_points.ipynb](analytics/economizer_performance/economizer_points.ipynb) | planned |
| `mech_cooling_oat_bins` | [analytics/economizer_performance/mech_cooling_oat_bins.ipynb](analytics/economizer_performance/mech_cooling_oat_bins.ipynb) | planned |

### analytics/energy

| Computation | Path | Built |
|---|---|---|
| `meter_daily` | [analytics/energy/meter_daily.ipynb](analytics/energy/meter_daily.ipynb) | planned |
| `mv_change_point_daily` | [analytics/energy/mv_change_point_daily.ipynb](analytics/energy/mv_change_point_daily.ipynb) | planned |

### analytics/equipment_runtime

| Computation | Path | Built |
|---|---|---|
| `diurnal_hourly` | [analytics/equipment_runtime/diurnal_hourly.ipynb](analytics/equipment_runtime/diurnal_hourly.ipynb) | planned |
| `motor_weekly_runtime_skipped` | [analytics/equipment_runtime/motor_weekly_runtime_skipped.ipynb](analytics/equipment_runtime/motor_weekly_runtime_skipped.ipynb) | planned |
| `motor_weekly_runtime` | [analytics/equipment_runtime/motor_weekly_runtime.ipynb](analytics/equipment_runtime/motor_weekly_runtime.ipynb) | planned |
| `pid_hunting_proxy` | [analytics/equipment_runtime/pid_hunting_proxy.ipynb](analytics/equipment_runtime/pid_hunting_proxy.ipynb) | planned |
| `reset_scatter` | [analytics/equipment_runtime/reset_scatter.ipynb](analytics/equipment_runtime/reset_scatter.ipynb) | planned |
| `sensor_stats` | [analytics/equipment_runtime/sensor_stats.ipynb](analytics/equipment_runtime/sensor_stats.ipynb) | planned |

### analytics/other

| Computation | Path | Built |
|---|---|---|
| `bas_vs_web_oat` | [analytics/other/bas_vs_web_oat.ipynb](analytics/other/bas_vs_web_oat.ipynb) | planned |
| `bas_vs_web_points` | [analytics/other/bas_vs_web_points.ipynb](analytics/other/bas_vs_web_points.ipynb) | planned |
| `box_plot_outliers` | [analytics/other/box_plot_outliers.ipynb](analytics/other/box_plot_outliers.ipynb) | planned |
| `box_plot_stats` | [analytics/other/box_plot_stats.ipynb](analytics/other/box_plot_stats.ipynb) | planned |
| `role_timeseries` | [analytics/other/role_timeseries.ipynb](analytics/other/role_timeseries.ipynb) | planned |
| `setpoints_latest` | [analytics/other/setpoints_latest.ipynb](analytics/other/setpoints_latest.ipynb) | planned |

### analytics/zone_comfort

| Computation | Path | Built |
|---|---|---|
| `zone_comfort` | [analytics/zone_comfort/zone_comfort.ipynb](analytics/zone_comfort/zone_comfort.ipynb) | ✓ |
| `zone_percentile_band` | [analytics/zone_comfort/zone_percentile_band.ipynb](analytics/zone_comfort/zone_percentile_band.ipynb) | planned |
| `zone_satisfied_fraction` | [analytics/zone_comfort/zone_satisfied_fraction.ipynb](analytics/zone_comfort/zone_satisfied_fraction.ipynb) | planned |

### fault/air_handling

| Computation | Path | Built |
|---|---|---|
| `AHU-CLG-VLV-POS` | [fault_detection/air_handling/AHU-CLG-VLV-POS.ipynb](fault_detection/air_handling/AHU-CLG-VLV-POS.ipynb) | planned |
| `AHU-DUCTHI` | [fault_detection/air_handling/AHU-DUCTHI.ipynb](fault_detection/air_handling/AHU-DUCTHI.ipynb) | planned |
| `AHU-HTG-VLV-POS` | [fault_detection/air_handling/AHU-HTG-VLV-POS.ipynb](fault_detection/air_handling/AHU-HTG-VLV-POS.ipynb) | planned |
| `AHU-OA-DMP-POS` | [fault_detection/air_handling/AHU-OA-DMP-POS.ipynb](fault_detection/air_handling/AHU-OA-DMP-POS.ipynb) | planned |
| `AHU-SATDEV` | [fault_detection/air_handling/AHU-SATDEV.ipynb](fault_detection/air_handling/AHU-SATDEV.ipynb) | planned |
| `AHU-SIMUL` | [fault_detection/air_handling/AHU-SIMUL.ipynb](fault_detection/air_handling/AHU-SIMUL.ipynb) | planned |
| `CMD-1` | [fault_detection/air_handling/CMD-1.ipynb](fault_detection/air_handling/CMD-1.ipynb) | planned |
| `COIL-PERF` | [fault_detection/air_handling/COIL-PERF.ipynb](fault_detection/air_handling/COIL-PERF.ipynb) | planned |
| `FC10` | [fault_detection/air_handling/FC10.ipynb](fault_detection/air_handling/FC10.ipynb) | planned |
| `FC11` | [fault_detection/air_handling/FC11.ipynb](fault_detection/air_handling/FC11.ipynb) | planned |
| `FC12` | [fault_detection/air_handling/FC12.ipynb](fault_detection/air_handling/FC12.ipynb) | planned |
| `FC13-SAT-HIGH` | [fault_detection/air_handling/FC13-SAT-HIGH.ipynb](fault_detection/air_handling/FC13-SAT-HIGH.ipynb) | planned |
| `FC14` | [fault_detection/air_handling/FC14.ipynb](fault_detection/air_handling/FC14.ipynb) | planned |
| `FC15` | [fault_detection/air_handling/FC15.ipynb](fault_detection/air_handling/FC15.ipynb) | planned |
| `FC1` | [fault_detection/air_handling/FC1.ipynb](fault_detection/air_handling/FC1.ipynb) | planned |
| `FC2` | [fault_detection/air_handling/FC2.ipynb](fault_detection/air_handling/FC2.ipynb) | planned |
| `FC3` | [fault_detection/air_handling/FC3.ipynb](fault_detection/air_handling/FC3.ipynb) | planned |
| `FC4` | [fault_detection/air_handling/FC4.ipynb](fault_detection/air_handling/FC4.ipynb) | planned |
| `FC5` | [fault_detection/air_handling/FC5.ipynb](fault_detection/air_handling/FC5.ipynb) | planned |
| `FC6` | [fault_detection/air_handling/FC6.ipynb](fault_detection/air_handling/FC6.ipynb) | planned |
| `FC7` | [fault_detection/air_handling/FC7.ipynb](fault_detection/air_handling/FC7.ipynb) | planned |
| `FC8` | [fault_detection/air_handling/FC8.ipynb](fault_detection/air_handling/FC8.ipynb) | planned |
| `FC9` | [fault_detection/air_handling/FC9.ipynb](fault_detection/air_handling/FC9.ipynb) | planned |
| `FILTER-LOAD` | [fault_detection/air_handling/FILTER-LOAD.ipynb](fault_detection/air_handling/FILTER-LOAD.ipynb) | planned |
| `RESET-1` | [fault_detection/air_handling/RESET-1.ipynb](fault_detection/air_handling/RESET-1.ipynb) | planned |
| `TRIM-1` | [fault_detection/air_handling/TRIM-1.ipynb](fault_detection/air_handling/TRIM-1.ipynb) | planned |
| `VLV-1` | [fault_detection/air_handling/VLV-1.ipynb](fault_detection/air_handling/VLV-1.ipynb) | planned |

### fault/central_plant

| Computation | Path | Built |
|---|---|---|
| `CHW-1` | [fault_detection/central_plant/CHW-1.ipynb](fault_detection/central_plant/CHW-1.ipynb) | ✓ |
| `CHW-2` | [fault_detection/central_plant/CHW-2.ipynb](fault_detection/central_plant/CHW-2.ipynb) | planned |
| `CHW-3` | [fault_detection/central_plant/CHW-3.ipynb](fault_detection/central_plant/CHW-3.ipynb) | planned |
| `CHW-4` | [fault_detection/central_plant/CHW-4.ipynb](fault_detection/central_plant/CHW-4.ipynb) | planned |
| `CHW-NOLOAD-1` | [fault_detection/central_plant/CHW-NOLOAD-1.ipynb](fault_detection/central_plant/CHW-NOLOAD-1.ipynb) | planned |
| `CW-APR-1` | [fault_detection/central_plant/CW-APR-1.ipynb](fault_detection/central_plant/CW-APR-1.ipynb) | planned |
| `CW-FAN-1` | [fault_detection/central_plant/CW-FAN-1.ipynb](fault_detection/central_plant/CW-FAN-1.ipynb) | planned |
| `CW-OPT-1` | [fault_detection/central_plant/CW-OPT-1.ipynb](fault_detection/central_plant/CW-OPT-1.ipynb) | planned |
| `HP-1` | [fault_detection/central_plant/HP-1.ipynb](fault_detection/central_plant/HP-1.ipynb) | planned |
| `HW-OAT-1` | [fault_detection/central_plant/HW-OAT-1.ipynb](fault_detection/central_plant/HW-OAT-1.ipynb) | planned |
| `TRIM-3` | [fault_detection/central_plant/TRIM-3.ipynb](fault_detection/central_plant/TRIM-3.ipynb) | planned |
| `TRIM-4` | [fault_detection/central_plant/TRIM-4.ipynb](fault_detection/central_plant/TRIM-4.ipynb) | planned |

### fault/economizers

| Computation | Path | Built |
|---|---|---|
| `DMP-1` | [fault_detection/economizers/DMP-1.ipynb](fault_detection/economizers/DMP-1.ipynb) | planned |
| `ECON-1` | [fault_detection/economizers/ECON-1.ipynb](fault_detection/economizers/ECON-1.ipynb) | ✓ |
| `ECON-2` | [fault_detection/economizers/ECON-2.ipynb](fault_detection/economizers/ECON-2.ipynb) | planned |
| `ECON-3` | [fault_detection/economizers/ECON-3.ipynb](fault_detection/economizers/ECON-3.ipynb) | planned |
| `ECON-4` | [fault_detection/economizers/ECON-4.ipynb](fault_detection/economizers/ECON-4.ipynb) | planned |
| `ECON-5` | [fault_detection/economizers/ECON-5.ipynb](fault_detection/economizers/ECON-5.ipynb) | planned |
| `ECON-6` | [fault_detection/economizers/ECON-6.ipynb](fault_detection/economizers/ECON-6.ipynb) | planned |
| `ECON-7` | [fault_detection/economizers/ECON-7.ipynb](fault_detection/economizers/ECON-7.ipynb) | planned |
| `MECH-OAT-1` | [fault_detection/economizers/MECH-OAT-1.ipynb](fault_detection/economizers/MECH-OAT-1.ipynb) | planned |
| `OA-1` | [fault_detection/economizers/OA-1.ipynb](fault_detection/economizers/OA-1.ipynb) | planned |

### fault/fan_coils

| Computation | Path | Built |
|---|---|---|
| `FCU-CLG-COIL` | [fault_detection/fan_coils/FCU-CLG-COIL.ipynb](fault_detection/fan_coils/FCU-CLG-COIL.ipynb) | planned |
| `FCU-CO2-DAMPER` | [fault_detection/fan_coils/FCU-CO2-DAMPER.ipynb](fault_detection/fan_coils/FCU-CO2-DAMPER.ipynb) | planned |
| `FCU-DAMPER-POS` | [fault_detection/fan_coils/FCU-DAMPER-POS.ipynb](fault_detection/fan_coils/FCU-DAMPER-POS.ipynb) | planned |
| `FCU-DEADBAND` | [fault_detection/fan_coils/FCU-DEADBAND.ipynb](fault_detection/fan_coils/FCU-DEADBAND.ipynb) | planned |
| `FCU-HTG-COIL` | [fault_detection/fan_coils/FCU-HTG-COIL.ipynb](fault_detection/fan_coils/FCU-HTG-COIL.ipynb) | planned |
| `FCU-MODE-CYCLE` | [fault_detection/fan_coils/FCU-MODE-CYCLE.ipynb](fault_detection/fan_coils/FCU-MODE-CYCLE.ipynb) | planned |
| `FCU-VALVE-PASS-CLG` | [fault_detection/fan_coils/FCU-VALVE-PASS-CLG.ipynb](fault_detection/fan_coils/FCU-VALVE-PASS-CLG.ipynb) | planned |
| `FCU-VALVE-PASS-HTG` | [fault_detection/fan_coils/FCU-VALVE-PASS-HTG.ipynb](fault_detection/fan_coils/FCU-VALVE-PASS-HTG.ipynb) | planned |

### fault/scheduling

| Computation | Path | Built |
|---|---|---|
| `PID-HUNT-1` | [fault_detection/scheduling/PID-HUNT-1.ipynb](fault_detection/scheduling/PID-HUNT-1.ipynb) | planned |
| `SCHED-1` | [fault_detection/scheduling/SCHED-1.ipynb](fault_detection/scheduling/SCHED-1.ipynb) | planned |
| `SCHED-247` | [fault_detection/scheduling/SCHED-247.ipynb](fault_detection/scheduling/SCHED-247.ipynb) | planned |
| `SCHED-MOTOR-OFFHRS` | [fault_detection/scheduling/SCHED-MOTOR-OFFHRS.ipynb](fault_detection/scheduling/SCHED-MOTOR-OFFHRS.ipynb) | planned |
| `SHORT-CYCLE` | [fault_detection/scheduling/SHORT-CYCLE.ipynb](fault_detection/scheduling/SHORT-CYCLE.ipynb) | planned |

### fault/sensor_validation

| Computation | Path | Built |
|---|---|---|
| `FCU-SENSOR-NULL` | [fault_detection/sensor_validation/FCU-SENSOR-NULL.ipynb](fault_detection/sensor_validation/FCU-SENSOR-NULL.ipynb) | planned |
| `SV-FLATLINE` | [fault_detection/sensor_validation/SV-FLATLINE.ipynb](fault_detection/sensor_validation/SV-FLATLINE.ipynb) | planned |
| `SV-RANGE` | [fault_detection/sensor_validation/SV-RANGE.ipynb](fault_detection/sensor_validation/SV-RANGE.ipynb) | planned |
| `SV-RATE` | [fault_detection/sensor_validation/SV-RATE.ipynb](fault_detection/sensor_validation/SV-RATE.ipynb) | planned |
| `SV-SPIKE` | [fault_detection/sensor_validation/SV-SPIKE.ipynb](fault_detection/sensor_validation/SV-SPIKE.ipynb) | ✓ |
| `SV-STALE` | [fault_detection/sensor_validation/SV-STALE.ipynb](fault_detection/sensor_validation/SV-STALE.ipynb) | planned |
| `XS-CLIP` | [fault_detection/sensor_validation/XS-CLIP.ipynb](fault_detection/sensor_validation/XS-CLIP.ipynb) | planned |
| `XS-COPY` | [fault_detection/sensor_validation/XS-COPY.ipynb](fault_detection/sensor_validation/XS-COPY.ipynb) | planned |
| `XS-MIX` | [fault_detection/sensor_validation/XS-MIX.ipynb](fault_detection/sensor_validation/XS-MIX.ipynb) | planned |

### fault/utility

| Computation | Path | Built |
|---|---|---|
| `AVG-ZONE-TEMP` | [fault_detection/utility/AVG-ZONE-TEMP.ipynb](fault_detection/utility/AVG-ZONE-TEMP.ipynb) | planned |
| `FAN-RUNTIME-HOURS` | [fault_detection/utility/FAN-RUNTIME-HOURS.ipynb](fault_detection/utility/FAN-RUNTIME-HOURS.ipynb) | planned |
| `FAULT-ELAPSED-HOURS` | [fault_detection/utility/FAULT-ELAPSED-HOURS.ipynb](fault_detection/utility/FAULT-ELAPSED-HOURS.ipynb) | planned |
| `OAT-METEO` | [fault_detection/utility/OAT-METEO.ipynb](fault_detection/utility/OAT-METEO.ipynb) | planned |
| `UTIL-INTERVAL` | [fault_detection/utility/UTIL-INTERVAL.ipynb](fault_detection/utility/UTIL-INTERVAL.ipynb) | planned |
| `UTIL-MONTHLY` | [fault_detection/utility/UTIL-MONTHLY.ipynb](fault_detection/utility/UTIL-MONTHLY.ipynb) | planned |
| `WX-1` | [fault_detection/utility/WX-1.ipynb](fault_detection/utility/WX-1.ipynb) | planned |
| `ZONE-COMFORT-PCT` | [fault_detection/utility/ZONE-COMFORT-PCT.ipynb](fault_detection/utility/ZONE-COMFORT-PCT.ipynb) | planned |

### fault/vav

| Computation | Path | Built |
|---|---|---|
| `VAV-1` | [fault_detection/vav/VAV-1.ipynb](fault_detection/vav/VAV-1.ipynb) | ✓ |
| `VAV-2` | [fault_detection/vav/VAV-2.ipynb](fault_detection/vav/VAV-2.ipynb) | planned |
| `VAV-3` | [fault_detection/vav/VAV-3.ipynb](fault_detection/vav/VAV-3.ipynb) | planned |
| `VAV-4` | [fault_detection/vav/VAV-4.ipynb](fault_detection/vav/VAV-4.ipynb) | planned |
| `VAV-5` | [fault_detection/vav/VAV-5.ipynb](fault_detection/vav/VAV-5.ipynb) | planned |
| `VAV-6` | [fault_detection/vav/VAV-6.ipynb](fault_detection/vav/VAV-6.ipynb) | planned |
| `VAV-7` | [fault_detection/vav/VAV-7.ipynb](fault_detection/vav/VAV-7.ipynb) | planned |
| `VAV-AHU-LEAVE` | [fault_detection/vav/VAV-AHU-LEAVE.ipynb](fault_detection/vav/VAV-AHU-LEAVE.ipynb) | planned |
| `VAV-REHEAT-LEAK` | [fault_detection/vav/VAV-REHEAT-LEAK.ipynb](fault_detection/vav/VAV-REHEAT-LEAK.ipynb) | planned |
| `VAV-REHEAT` | [fault_detection/vav/VAV-REHEAT.ipynb](fault_detection/vav/VAV-REHEAT.ipynb) | planned |
| `ZONE-CO2-HI` | [fault_detection/vav/ZONE-CO2-HI.ipynb](fault_detection/vav/ZONE-CO2-HI.ipynb) | planned |
| `ZONE-RH` | [fault_detection/vav/ZONE-RH.ipynb](fault_detection/vav/ZONE-RH.ipynb) | planned |
| `ZONE-TEMP-SP` | [fault_detection/vav/ZONE-TEMP-SP.ipynb](fault_detection/vav/ZONE-TEMP-SP.ipynb) | planned |

## Legacy parity notebook map

| Legacy file | Engineering folder |
|---|---|
| `faults_sensor_validation.ipynb` | Browse `fault_detection/sensor_validation/` |
| `faults_ahu_air_side.ipynb` | Browse `fault_detection/air_handling/` |
| `faults_ahu_economizer.ipynb` | Browse `fault_detection/economizers/` |
| `faults_vav.ipynb` | Browse `fault_detection/vav/` |
| `faults_fcu.ipynb` | Browse `fault_detection/fan_coils/` |
| `faults_central_plant.ipynb` | Browse `fault_detection/central_plant/` |
| `faults_operation.ipynb` | Browse `fault_detection/scheduling/` |
| `faults_weather_utility_metrics.ipynb` | Browse `fault_detection/utility/` |
| `analytics_sql_vs_pandas.ipynb` | Browse `analytics/` |
