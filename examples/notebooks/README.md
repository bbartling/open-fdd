# Open-FDD engineering notebook library

One notebook per fault rule (92) and per analytics query (22). Legacy family notebooks (`faults_*.ipynb`) remain for parity scoreboards; engineering paths below are the per-rule catalog.

## Featured examples

| ID | Kind | Notebook | Status |
|---|---|---|---|
| ECON-1 | Fault | [fault_detection/economizers/ECON-1.ipynb](fault_detection/economizers/ECON-1.ipynb) | Pilot |
| VAV-1 | Fault | [fault_detection/vav/VAV-1.ipynb](fault_detection/vav/VAV-1.ipynb) | Pilot |
| SV-SPIKE | Fault | [fault_detection/sensor_validation/SV-SPIKE.ipynb](fault_detection/sensor_validation/SV-SPIKE.ipynb) | Pilot |
| CHW-1 | Fault | [fault_detection/central_plant/CHW-1.ipynb](fault_detection/central_plant/CHW-1.ipynb) | Pilot |
| economizer_metrics | Analytics | [analytics/economizer_performance/economizer_metrics.ipynb](analytics/economizer_performance/economizer_metrics.ipynb) | Pilot |
| zone_comfort | Analytics | [analytics/zone_comfort/zone_comfort.ipynb](analytics/zone_comfort/zone_comfort.ipynb) | Pilot |
| RDF to fault detection | Walkthrough | [rdf_to_fault_detection.ipynb](rdf_to_fault_detection.ipynb) | Pilot |

## Regenerate

`python scripts/gen_engineering_notebooks.py --all --out examples/notebooks --jobs 3` (114 notebooks + `getting_started.ipynb`). Pilot-only: `--pilot`.

Install: `pip install -e ".[notebook,datafusion]"` (open-fdd **4.6.2**).

## Canonical inventory (114)

### analytics/anomaly_detection

| Computation | Path | Built |
|---|---|---|
| `anomaly_series_coverage` | [analytics/anomaly_detection/anomaly_series_coverage.ipynb](analytics/anomaly_detection/anomaly_series_coverage.ipynb) | ✓ |
| `anomaly_zscore` | [analytics/anomaly_detection/anomaly_zscore.ipynb](analytics/anomaly_detection/anomaly_zscore.ipynb) | ✓ |

### analytics/economizer_performance

| Computation | Path | Built |
|---|---|---|
| `economizer_metrics` | [analytics/economizer_performance/economizer_metrics.ipynb](analytics/economizer_performance/economizer_metrics.ipynb) | ✓ |
| `economizer_points` | [analytics/economizer_performance/economizer_points.ipynb](analytics/economizer_performance/economizer_points.ipynb) | ✓ |
| `mech_cooling_oat_bins` | [analytics/economizer_performance/mech_cooling_oat_bins.ipynb](analytics/economizer_performance/mech_cooling_oat_bins.ipynb) | ✓ |

### analytics/energy

| Computation | Path | Built |
|---|---|---|
| `meter_daily` | [analytics/energy/meter_daily.ipynb](analytics/energy/meter_daily.ipynb) | ✓ |
| `mv_change_point_daily` | [analytics/energy/mv_change_point_daily.ipynb](analytics/energy/mv_change_point_daily.ipynb) | ✓ |

### analytics/equipment_runtime

| Computation | Path | Built |
|---|---|---|
| `diurnal_hourly` | [analytics/equipment_runtime/diurnal_hourly.ipynb](analytics/equipment_runtime/diurnal_hourly.ipynb) | ✓ |
| `motor_weekly_runtime_skipped` | [analytics/equipment_runtime/motor_weekly_runtime_skipped.ipynb](analytics/equipment_runtime/motor_weekly_runtime_skipped.ipynb) | ✓ |
| `motor_weekly_runtime` | [analytics/equipment_runtime/motor_weekly_runtime.ipynb](analytics/equipment_runtime/motor_weekly_runtime.ipynb) | ✓ |
| `pid_hunting_proxy` | [analytics/equipment_runtime/pid_hunting_proxy.ipynb](analytics/equipment_runtime/pid_hunting_proxy.ipynb) | ✓ |
| `reset_scatter` | [analytics/equipment_runtime/reset_scatter.ipynb](analytics/equipment_runtime/reset_scatter.ipynb) | ✓ |
| `sensor_stats` | [analytics/equipment_runtime/sensor_stats.ipynb](analytics/equipment_runtime/sensor_stats.ipynb) | ✓ |

### analytics/other

| Computation | Path | Built |
|---|---|---|
| `bas_vs_web_oat` | [analytics/other/bas_vs_web_oat.ipynb](analytics/other/bas_vs_web_oat.ipynb) | ✓ |
| `bas_vs_web_points` | [analytics/other/bas_vs_web_points.ipynb](analytics/other/bas_vs_web_points.ipynb) | ✓ |
| `box_plot_outliers` | [analytics/other/box_plot_outliers.ipynb](analytics/other/box_plot_outliers.ipynb) | ✓ |
| `box_plot_stats` | [analytics/other/box_plot_stats.ipynb](analytics/other/box_plot_stats.ipynb) | ✓ |
| `role_timeseries` | [analytics/other/role_timeseries.ipynb](analytics/other/role_timeseries.ipynb) | ✓ |
| `setpoints_latest` | [analytics/other/setpoints_latest.ipynb](analytics/other/setpoints_latest.ipynb) | ✓ |

### analytics/zone_comfort

| Computation | Path | Built |
|---|---|---|
| `zone_comfort` | [analytics/zone_comfort/zone_comfort.ipynb](analytics/zone_comfort/zone_comfort.ipynb) | ✓ |
| `zone_percentile_band` | [analytics/zone_comfort/zone_percentile_band.ipynb](analytics/zone_comfort/zone_percentile_band.ipynb) | ✓ |
| `zone_satisfied_fraction` | [analytics/zone_comfort/zone_satisfied_fraction.ipynb](analytics/zone_comfort/zone_satisfied_fraction.ipynb) | ✓ |

### fault/air_handling

| Computation | Path | Built |
|---|---|---|
| `AHU-CLG-VLV-POS` | [fault_detection/air_handling/AHU-CLG-VLV-POS.ipynb](fault_detection/air_handling/AHU-CLG-VLV-POS.ipynb) | ✓ |
| `AHU-DUCTHI` | [fault_detection/air_handling/AHU-DUCTHI.ipynb](fault_detection/air_handling/AHU-DUCTHI.ipynb) | ✓ |
| `AHU-HTG-VLV-POS` | [fault_detection/air_handling/AHU-HTG-VLV-POS.ipynb](fault_detection/air_handling/AHU-HTG-VLV-POS.ipynb) | ✓ |
| `AHU-OA-DMP-POS` | [fault_detection/air_handling/AHU-OA-DMP-POS.ipynb](fault_detection/air_handling/AHU-OA-DMP-POS.ipynb) | ✓ |
| `AHU-SATDEV` | [fault_detection/air_handling/AHU-SATDEV.ipynb](fault_detection/air_handling/AHU-SATDEV.ipynb) | ✓ |
| `AHU-SIMUL` | [fault_detection/air_handling/AHU-SIMUL.ipynb](fault_detection/air_handling/AHU-SIMUL.ipynb) | ✓ |
| `CMD-1` | [fault_detection/air_handling/CMD-1.ipynb](fault_detection/air_handling/CMD-1.ipynb) | ✓ |
| `COIL-PERF` | [fault_detection/air_handling/COIL-PERF.ipynb](fault_detection/air_handling/COIL-PERF.ipynb) | ✓ |
| `FC10` | [fault_detection/air_handling/FC10.ipynb](fault_detection/air_handling/FC10.ipynb) | ✓ |
| `FC11` | [fault_detection/air_handling/FC11.ipynb](fault_detection/air_handling/FC11.ipynb) | ✓ |
| `FC12` | [fault_detection/air_handling/FC12.ipynb](fault_detection/air_handling/FC12.ipynb) | ✓ |
| `FC13-SAT-HIGH` | [fault_detection/air_handling/FC13-SAT-HIGH.ipynb](fault_detection/air_handling/FC13-SAT-HIGH.ipynb) | ✓ |
| `FC14` | [fault_detection/air_handling/FC14.ipynb](fault_detection/air_handling/FC14.ipynb) | ✓ |
| `FC15` | [fault_detection/air_handling/FC15.ipynb](fault_detection/air_handling/FC15.ipynb) | ✓ |
| `FC1` | [fault_detection/air_handling/FC1.ipynb](fault_detection/air_handling/FC1.ipynb) | ✓ |
| `FC2` | [fault_detection/air_handling/FC2.ipynb](fault_detection/air_handling/FC2.ipynb) | ✓ |
| `FC3` | [fault_detection/air_handling/FC3.ipynb](fault_detection/air_handling/FC3.ipynb) | ✓ |
| `FC4` | [fault_detection/air_handling/FC4.ipynb](fault_detection/air_handling/FC4.ipynb) | ✓ |
| `FC5` | [fault_detection/air_handling/FC5.ipynb](fault_detection/air_handling/FC5.ipynb) | ✓ |
| `FC6` | [fault_detection/air_handling/FC6.ipynb](fault_detection/air_handling/FC6.ipynb) | ✓ |
| `FC7` | [fault_detection/air_handling/FC7.ipynb](fault_detection/air_handling/FC7.ipynb) | ✓ |
| `FC8` | [fault_detection/air_handling/FC8.ipynb](fault_detection/air_handling/FC8.ipynb) | ✓ |
| `FC9` | [fault_detection/air_handling/FC9.ipynb](fault_detection/air_handling/FC9.ipynb) | ✓ |
| `FILTER-LOAD` | [fault_detection/air_handling/FILTER-LOAD.ipynb](fault_detection/air_handling/FILTER-LOAD.ipynb) | ✓ |
| `RESET-1` | [fault_detection/air_handling/RESET-1.ipynb](fault_detection/air_handling/RESET-1.ipynb) | ✓ |
| `TRIM-1` | [fault_detection/air_handling/TRIM-1.ipynb](fault_detection/air_handling/TRIM-1.ipynb) | ✓ |
| `VLV-1` | [fault_detection/air_handling/VLV-1.ipynb](fault_detection/air_handling/VLV-1.ipynb) | ✓ |

### fault/central_plant

| Computation | Path | Built |
|---|---|---|
| `CHW-1` | [fault_detection/central_plant/CHW-1.ipynb](fault_detection/central_plant/CHW-1.ipynb) | ✓ |
| `CHW-2` | [fault_detection/central_plant/CHW-2.ipynb](fault_detection/central_plant/CHW-2.ipynb) | ✓ |
| `CHW-3` | [fault_detection/central_plant/CHW-3.ipynb](fault_detection/central_plant/CHW-3.ipynb) | ✓ |
| `CHW-4` | [fault_detection/central_plant/CHW-4.ipynb](fault_detection/central_plant/CHW-4.ipynb) | ✓ |
| `CHW-NOLOAD-1` | [fault_detection/central_plant/CHW-NOLOAD-1.ipynb](fault_detection/central_plant/CHW-NOLOAD-1.ipynb) | ✓ |
| `CW-APR-1` | [fault_detection/central_plant/CW-APR-1.ipynb](fault_detection/central_plant/CW-APR-1.ipynb) | ✓ |
| `CW-FAN-1` | [fault_detection/central_plant/CW-FAN-1.ipynb](fault_detection/central_plant/CW-FAN-1.ipynb) | ✓ |
| `CW-OPT-1` | [fault_detection/central_plant/CW-OPT-1.ipynb](fault_detection/central_plant/CW-OPT-1.ipynb) | ✓ |
| `HP-1` | [fault_detection/central_plant/HP-1.ipynb](fault_detection/central_plant/HP-1.ipynb) | ✓ |
| `HW-OAT-1` | [fault_detection/central_plant/HW-OAT-1.ipynb](fault_detection/central_plant/HW-OAT-1.ipynb) | ✓ |
| `TRIM-3` | [fault_detection/central_plant/TRIM-3.ipynb](fault_detection/central_plant/TRIM-3.ipynb) | ✓ |
| `TRIM-4` | [fault_detection/central_plant/TRIM-4.ipynb](fault_detection/central_plant/TRIM-4.ipynb) | ✓ |

### fault/economizers

| Computation | Path | Built |
|---|---|---|
| `DMP-1` | [fault_detection/economizers/DMP-1.ipynb](fault_detection/economizers/DMP-1.ipynb) | ✓ |
| `ECON-1` | [fault_detection/economizers/ECON-1.ipynb](fault_detection/economizers/ECON-1.ipynb) | ✓ |
| `ECON-2` | [fault_detection/economizers/ECON-2.ipynb](fault_detection/economizers/ECON-2.ipynb) | ✓ |
| `ECON-3` | [fault_detection/economizers/ECON-3.ipynb](fault_detection/economizers/ECON-3.ipynb) | ✓ |
| `ECON-4` | [fault_detection/economizers/ECON-4.ipynb](fault_detection/economizers/ECON-4.ipynb) | ✓ |
| `ECON-5` | [fault_detection/economizers/ECON-5.ipynb](fault_detection/economizers/ECON-5.ipynb) | ✓ |
| `ECON-6` | [fault_detection/economizers/ECON-6.ipynb](fault_detection/economizers/ECON-6.ipynb) | ✓ |
| `ECON-7` | [fault_detection/economizers/ECON-7.ipynb](fault_detection/economizers/ECON-7.ipynb) | ✓ |
| `MECH-OAT-1` | [fault_detection/economizers/MECH-OAT-1.ipynb](fault_detection/economizers/MECH-OAT-1.ipynb) | ✓ |
| `OA-1` | [fault_detection/economizers/OA-1.ipynb](fault_detection/economizers/OA-1.ipynb) | ✓ |

### fault/fan_coils

| Computation | Path | Built |
|---|---|---|
| `FCU-CLG-COIL` | [fault_detection/fan_coils/FCU-CLG-COIL.ipynb](fault_detection/fan_coils/FCU-CLG-COIL.ipynb) | ✓ |
| `FCU-CO2-DAMPER` | [fault_detection/fan_coils/FCU-CO2-DAMPER.ipynb](fault_detection/fan_coils/FCU-CO2-DAMPER.ipynb) | ✓ |
| `FCU-DAMPER-POS` | [fault_detection/fan_coils/FCU-DAMPER-POS.ipynb](fault_detection/fan_coils/FCU-DAMPER-POS.ipynb) | ✓ |
| `FCU-DEADBAND` | [fault_detection/fan_coils/FCU-DEADBAND.ipynb](fault_detection/fan_coils/FCU-DEADBAND.ipynb) | ✓ |
| `FCU-HTG-COIL` | [fault_detection/fan_coils/FCU-HTG-COIL.ipynb](fault_detection/fan_coils/FCU-HTG-COIL.ipynb) | ✓ |
| `FCU-MODE-CYCLE` | [fault_detection/fan_coils/FCU-MODE-CYCLE.ipynb](fault_detection/fan_coils/FCU-MODE-CYCLE.ipynb) | ✓ |
| `FCU-VALVE-PASS-CLG` | [fault_detection/fan_coils/FCU-VALVE-PASS-CLG.ipynb](fault_detection/fan_coils/FCU-VALVE-PASS-CLG.ipynb) | ✓ |
| `FCU-VALVE-PASS-HTG` | [fault_detection/fan_coils/FCU-VALVE-PASS-HTG.ipynb](fault_detection/fan_coils/FCU-VALVE-PASS-HTG.ipynb) | ✓ |

### fault/scheduling

| Computation | Path | Built |
|---|---|---|
| `PID-HUNT-1` | [fault_detection/scheduling/PID-HUNT-1.ipynb](fault_detection/scheduling/PID-HUNT-1.ipynb) | ✓ |
| `SCHED-1` | [fault_detection/scheduling/SCHED-1.ipynb](fault_detection/scheduling/SCHED-1.ipynb) | ✓ |
| `SCHED-247` | [fault_detection/scheduling/SCHED-247.ipynb](fault_detection/scheduling/SCHED-247.ipynb) | ✓ |
| `SCHED-MOTOR-OFFHRS` | [fault_detection/scheduling/SCHED-MOTOR-OFFHRS.ipynb](fault_detection/scheduling/SCHED-MOTOR-OFFHRS.ipynb) | ✓ |
| `SHORT-CYCLE` | [fault_detection/scheduling/SHORT-CYCLE.ipynb](fault_detection/scheduling/SHORT-CYCLE.ipynb) | ✓ |

### fault/sensor_validation

| Computation | Path | Built |
|---|---|---|
| `FCU-SENSOR-NULL` | [fault_detection/sensor_validation/FCU-SENSOR-NULL.ipynb](fault_detection/sensor_validation/FCU-SENSOR-NULL.ipynb) | ✓ |
| `SV-FLATLINE` | [fault_detection/sensor_validation/SV-FLATLINE.ipynb](fault_detection/sensor_validation/SV-FLATLINE.ipynb) | ✓ |
| `SV-RANGE` | [fault_detection/sensor_validation/SV-RANGE.ipynb](fault_detection/sensor_validation/SV-RANGE.ipynb) | ✓ |
| `SV-RATE` | [fault_detection/sensor_validation/SV-RATE.ipynb](fault_detection/sensor_validation/SV-RATE.ipynb) | ✓ |
| `SV-SPIKE` | [fault_detection/sensor_validation/SV-SPIKE.ipynb](fault_detection/sensor_validation/SV-SPIKE.ipynb) | ✓ |
| `SV-STALE` | [fault_detection/sensor_validation/SV-STALE.ipynb](fault_detection/sensor_validation/SV-STALE.ipynb) | ✓ |
| `XS-CLIP` | [fault_detection/sensor_validation/XS-CLIP.ipynb](fault_detection/sensor_validation/XS-CLIP.ipynb) | ✓ |
| `XS-COPY` | [fault_detection/sensor_validation/XS-COPY.ipynb](fault_detection/sensor_validation/XS-COPY.ipynb) | ✓ |
| `XS-MIX` | [fault_detection/sensor_validation/XS-MIX.ipynb](fault_detection/sensor_validation/XS-MIX.ipynb) | ✓ |

### fault/utility

| Computation | Path | Built |
|---|---|---|
| `AVG-ZONE-TEMP` | [fault_detection/utility/AVG-ZONE-TEMP.ipynb](fault_detection/utility/AVG-ZONE-TEMP.ipynb) | ✓ |
| `FAN-RUNTIME-HOURS` | [fault_detection/utility/FAN-RUNTIME-HOURS.ipynb](fault_detection/utility/FAN-RUNTIME-HOURS.ipynb) | ✓ |
| `FAULT-ELAPSED-HOURS` | [fault_detection/utility/FAULT-ELAPSED-HOURS.ipynb](fault_detection/utility/FAULT-ELAPSED-HOURS.ipynb) | ✓ |
| `OAT-METEO` | [fault_detection/utility/OAT-METEO.ipynb](fault_detection/utility/OAT-METEO.ipynb) | ✓ |
| `UTIL-INTERVAL` | [fault_detection/utility/UTIL-INTERVAL.ipynb](fault_detection/utility/UTIL-INTERVAL.ipynb) | ✓ |
| `UTIL-MONTHLY` | [fault_detection/utility/UTIL-MONTHLY.ipynb](fault_detection/utility/UTIL-MONTHLY.ipynb) | ✓ |
| `WX-1` | [fault_detection/utility/WX-1.ipynb](fault_detection/utility/WX-1.ipynb) | ✓ |
| `ZONE-COMFORT-PCT` | [fault_detection/utility/ZONE-COMFORT-PCT.ipynb](fault_detection/utility/ZONE-COMFORT-PCT.ipynb) | ✓ |

### fault/vav

| Computation | Path | Built |
|---|---|---|
| `VAV-1` | [fault_detection/vav/VAV-1.ipynb](fault_detection/vav/VAV-1.ipynb) | ✓ |
| `VAV-2` | [fault_detection/vav/VAV-2.ipynb](fault_detection/vav/VAV-2.ipynb) | ✓ |
| `VAV-3` | [fault_detection/vav/VAV-3.ipynb](fault_detection/vav/VAV-3.ipynb) | ✓ |
| `VAV-4` | [fault_detection/vav/VAV-4.ipynb](fault_detection/vav/VAV-4.ipynb) | ✓ |
| `VAV-5` | [fault_detection/vav/VAV-5.ipynb](fault_detection/vav/VAV-5.ipynb) | ✓ |
| `VAV-6` | [fault_detection/vav/VAV-6.ipynb](fault_detection/vav/VAV-6.ipynb) | ✓ |
| `VAV-7` | [fault_detection/vav/VAV-7.ipynb](fault_detection/vav/VAV-7.ipynb) | ✓ |
| `VAV-AHU-LEAVE` | [fault_detection/vav/VAV-AHU-LEAVE.ipynb](fault_detection/vav/VAV-AHU-LEAVE.ipynb) | ✓ |
| `VAV-REHEAT-LEAK` | [fault_detection/vav/VAV-REHEAT-LEAK.ipynb](fault_detection/vav/VAV-REHEAT-LEAK.ipynb) | ✓ |
| `VAV-REHEAT` | [fault_detection/vav/VAV-REHEAT.ipynb](fault_detection/vav/VAV-REHEAT.ipynb) | ✓ |
| `ZONE-CO2-HI` | [fault_detection/vav/ZONE-CO2-HI.ipynb](fault_detection/vav/ZONE-CO2-HI.ipynb) | ✓ |
| `ZONE-RH` | [fault_detection/vav/ZONE-RH.ipynb](fault_detection/vav/ZONE-RH.ipynb) | ✓ |
| `ZONE-TEMP-SP` | [fault_detection/vav/ZONE-TEMP-SP.ipynb](fault_detection/vav/ZONE-TEMP-SP.ipynb) | ✓ |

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
