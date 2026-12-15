# PR #2056 — fault-hour delta (release `b915dea8` → `16ab40f7`)

SQL `duckdb-py`, summed over equipment. Profiles **basic / edge / inject**, **4×3**, seed **0**.

### basic (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 100.25 | 124.6667 | +24.4167 |  |
| AHU-DUCTHI | 0 | 0 | +0 | — |
| AHU-HTG-VLV-POS | 133.9167 | 141.1667 | +7.25 |  |
| AHU-OA-DMP-POS | 107 | 107 | +0 | — |
| AHU-SATDEV | 26.5833 | 26.5833 | +0 | — |
| AHU-SIMUL | 64.6667 | 0 | -64.6667 | Healthy AHUs: no both-valves-open; sick window A forces heat only (cooling zeroed). |
| AVG-ZONE-TEMP | 0 | 0 | +0 | — |
| CHW-1 | 7.0833 | 7.0833 | +0 | — |
| CHW-2 | 23.6667 | 23.6667 | +0 | — |
| CHW-3 | 0 | 0 | +0 | — |
| CHW-4 | 0 | 0 | +0 | — |
| CHW-NOLOAD-1 | 72.1667 | 72.1667 | +0 | — |
| CMD-1 | 56.75 | 56.75 | +0 | — |
| COIL-PERF | 2 | 5.0833 | +3.0833 | Concurrent coil commands reduced on healthy units; sick window tweak may add a few h. |
| CW-APR-1 | 14.5833 | 14.5833 | +0 | — |
| CW-FAN-1 | 12.75 | 12.75 | +0 | — |
| CW-OPT-1 | 0 | 0 | +0 | — |
| DMP-1 | 9.5 | 9.5 | +0 | — |
| ECON-1 | 7.5833 | 7.5833 | +0 | — |
| ECON-2 | 33.5 | 33.5 | +0 | — |
| ECON-3 | 31.9167 | 12.3333 | -19.5833 | Less false plant conflict when healthy valves no longer overlap. |
| ECON-4 | 0 | 0 | +0 | — |
| ECON-5 | 0 | 0 | +0 | — |
| ECON-6 | 0 | 0 | +0 | — |
| ECON-7 | 48.75 | 28.6667 | -20.0833 | Same family as ECON-3. |
| FAN-RUNTIME-HOURS | 0 | 0 | +0 | — |
| FAULT-ELAPSED-HOURS | 40.8333 | 40.8333 | +0 | — |
| FC1 | 7.75 | 7.75 | +0 | — |
| FC10 | 4.8333 | 1 | -3.8333 |  |
| FC11 | 1.6667 | 0 | -1.6667 |  |
| FC12 | 9.0833 | 4.5 | -4.5833 |  |
| FC13-SAT-HIGH | 0 | 0 | +0 | — |
| FC14 | 0 | 0 | +0 | — |
| FC15 | 0 | 0 | +0 | — |
| FC2 | 3.3333 | 3.3333 | +0 | — |
| FC3 | 0.6667 | 0.6667 | +0 | — |
| FC4 | 0 | 0 | +0 | — |
| FC5 | 74.6667 | 52.6667 | -22 |  |
| FC6 | 82.1667 | 82.1667 | +0 | — |
| FC7 | 7.5 | 7.5 | +0 | — |
| FC8 | 13.25 | 57.5833 | +44.3333 | Downstream of valve / economizer mix. |
| FC9 | 8 | 35.6667 | +27.6667 | Downstream of valve / economizer mix. |
| FCU-CLG-COIL | 0 | 0 | +0 | — |
| FCU-CO2-DAMPER | 0 | 0 | +0 | — |
| FCU-DAMPER-POS | 0 | 0 | +0 | — |
| FCU-DEADBAND | 0 | 0 | +0 | — |
| FCU-HTG-COIL | 7.25 | 7.25 | +0 | — |
| FCU-MODE-CYCLE | 55.75 | 94.0833 | +38.3333 | Mode/valve timing on synthetic plant. |
| FCU-SENSOR-NULL | 0 | 0 | +0 | — |
| FCU-VALVE-PASS-CLG | 3 | 10.6667 | +7.6667 |  |
| FCU-VALVE-PASS-HTG | 0 | 0 | +0 | — |
| FILTER-LOAD | 0 | 0 | +0 | — |
| HP-1 | 1.4167 | 1.4167 | +0 | — |
| HW-OAT-1 | 85.75 | 85.75 | +0 | — |
| MECH-OAT-1 | 6.0833 | 6.0833 | +0 | — |
| OA-1 | 0 | 0 | +0 | — |
| OAT-METEO | 57.75 | 57.75 | +0 | — |
| PID-HUNT-1 | 0 | 0 | +0 | — |
| RESET-1 | 69.6667 | 69.6667 | +0 | — |
| SCHED-1 | 5.5833 | 5.5833 | +0 | — |
| SCHED-247 | 0 | 0 | +0 | — |
| SCHED-MOTOR-OFFHRS | 2 | 2 | +0 | — |
| SHORT-CYCLE | 0 | 0 | +0 | — |
| SV-FLATLINE | 7 | 7 | +0 | — |
| SV-RANGE | 0.25 | 0.25 | +0 | — |
| SV-RATE | 58 | 58 | +0 | — |
| SV-SPIKE | 0 | 0 | +0 | — |
| SV-STALE | 0 | 0 | +0 | — |
| TRIM-1 | 0 | 0 | +0 | — |
| TRIM-3 | 1.25 | 1.25 | +0 | — |
| TRIM-4 | 3.5833 | 3.5833 | +0 | — |
| UTIL-INTERVAL | 0 | 0 | +0 | — |
| UTIL-MONTHLY | 1440 | 1440 | +0 | — |
| VAV-1 | 27.6667 | 27.6667 | +0 | — |
| VAV-2 | 100.3333 | 100.3333 | +0 | — |
| VAV-3 | 0 | 0 | +0 | — |
| VAV-4 | 0 | 0 | +0 | — |
| VAV-5 | 16.25 | 16.25 | +0 | — |
| VAV-6 | 9.5833 | 9.5833 | +0 | — |
| VAV-7 | 88.6667 | 88.6667 | +0 | — |
| VAV-AHU-LEAVE | 36.8333 | 20.75 | -16.0833 |  |
| VAV-REHEAT | 6.4167 | 0 | -6.4167 |  |
| VAV-REHEAT-LEAK | 0 | 0 | +0 | — |
| VLV-1 | 5.8333 | 56.5 | +50.6667 | Heating-only intervals on signed load; inactive cooling side effects. |
| WX-1 | 0 | 0 | +0 | — |
| XS-CLIP | 0 | 0 | +0 | — |
| XS-COPY | 0 | 0 | +0 | — |
| XS-MIX | 4 | 4 | +0 | — |
| ZONE-CO2-HI | 0 | 0 | +0 | — |
| ZONE-COMFORT-PCT | 0 | 0 | +0 | — |
| ZONE-RH | 0 | 0 | +0 | — |
| ZONE-TEMP-SP | 0 | 0 | +0 | — |

### edge (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 114.5719 | 132.2772 | +17.7053 |  |
| AHU-DUCTHI | 0 | 0 | +0 | — |
| AHU-HTG-VLV-POS | 137.0522 | 160.3936 | +23.3414 |  |
| AHU-OA-DMP-POS | 120.9561 | 120.9561 | +0 | — |
| AHU-SATDEV | 26.485 | 26.485 | +0 | — |
| AHU-SIMUL | 48.8728 | 0 | -48.8728 | Healthy AHUs: no both-valves-open; sick window A forces heat only (cooling zeroed). |
| AVG-ZONE-TEMP | 0 | 0 | +0 | — |
| CHW-1 | 0 | 0 | +0 | — |
| CHW-2 | 19.4272 | 19.4272 | +0 | — |
| CHW-3 | 0 | 0 | +0 | — |
| CHW-4 | 0 | 0 | +0 | — |
| CHW-NOLOAD-1 | 77.0603 | 77.0603 | +0 | — |
| CMD-1 | 54.6175 | 54.6175 | +0 | — |
| COIL-PERF | 2.0467 | 4.1847 | +2.1381 | Concurrent coil commands reduced on healthy units; sick window tweak may add a few h. |
| CW-APR-1 | 20.5797 | 20.5797 | +0 | — |
| CW-FAN-1 | 18.1703 | 18.1703 | +0 | — |
| CW-OPT-1 | 0 | 0 | +0 | — |
| DMP-1 | 14.3994 | 14.3994 | +0 | — |
| ECON-1 | 14.5942 | 14.5942 | +0 | — |
| ECON-2 | 32.0889 | 32.0889 | +0 | — |
| ECON-3 | 53.4186 | 27.0517 | -26.3669 | Less false plant conflict when healthy valves no longer overlap. |
| ECON-4 | 0 | 0 | +0 | — |
| ECON-5 | 0 | 0 | +0 | — |
| ECON-6 | 0 | 0 | +0 | — |
| ECON-7 | 47.4839 | 38.8947 | -8.5892 | Same family as ECON-3. |
| FAN-RUNTIME-HOURS | 0 | 0 | +0 | — |
| FAULT-ELAPSED-HOURS | 45.6017 | 45.6017 | +0 | — |
| FC1 | 0 | 0 | +0 | — |
| FC10 | 14.8219 | 7.5036 | -7.3183 |  |
| FC11 | 6.9756 | 4.3883 | -2.5872 |  |
| FC12 | 2.5672 | 0.9919 | -1.5753 |  |
| FC13-SAT-HIGH | 0 | 0 | +0 | — |
| FC14 | 0 | 0 | +0 | — |
| FC15 | 0 | 0 | +0 | — |
| FC2 | 0 | 0 | +0 | — |
| FC3 | 3.2778 | 3.2778 | +0 | — |
| FC4 | 0 | 0 | +0 | — |
| FC5 | 56.5664 | 43.9225 | -12.6439 |  |
| FC6 | 70.2517 | 70.2517 | +0 | — |
| FC7 | 0 | 0 | +0 | — |
| FC8 | 11.1475 | 47.4647 | +36.3172 | Downstream of valve / economizer mix. |
| FC9 | 8.8986 | 36.9319 | +28.0333 | Downstream of valve / economizer mix. |
| FCU-CLG-COIL | 0 | 0.2747 | +0.2747 |  |
| FCU-CO2-DAMPER | 0 | 0 | +0 | — |
| FCU-DAMPER-POS | 0 | 0 | +0 | — |
| FCU-DEADBAND | 0 | 0 | +0 | — |
| FCU-HTG-COIL | 0 | 0 | +0 | — |
| FCU-MODE-CYCLE | 70.5333 | 64.7444 | -5.7889 | Mode/valve timing on synthetic plant. |
| FCU-SENSOR-NULL | 0 | 0 | +0 | — |
| FCU-VALVE-PASS-CLG | 2.5556 | 8.8858 | +6.3303 |  |
| FCU-VALVE-PASS-HTG | 0 | 0 | +0 | — |
| FILTER-LOAD | 0 | 0 | +0 | — |
| HP-1 | 2.4756 | 2.4756 | +0 | — |
| HW-OAT-1 | 80.5342 | 80.5342 | +0 | — |
| MECH-OAT-1 | 52.2383 | 52.2383 | +0 | — |
| OA-1 | 0 | 0 | +0 | — |
| OAT-METEO | 57.4319 | 57.4319 | +0 | — |
| PID-HUNT-1 | 0 | 0 | +0 | — |
| RESET-1 | 57.6906 | 57.6906 | +0 | — |
| SCHED-1 | 5.4272 | 5.4272 | +0 | — |
| SCHED-247 | 0 | 0 | +0 | — |
| SCHED-MOTOR-OFFHRS | 1.9117 | 1.9117 | +0 | — |
| SHORT-CYCLE | 0 | 0 | +0 | — |
| SV-FLATLINE | 16.3394 | 16.3394 | +0 | — |
| SV-RANGE | 5.8661 | 5.8661 | +0 | — |
| SV-RATE | 57.2711 | 57.2711 | +0 | — |
| SV-SPIKE | 0.2128 | 0.2128 | +0 | — |
| SV-STALE | 85.5339 | 85.5339 | +0 | — |
| TRIM-1 | 0 | 0 | +0 | — |
| TRIM-3 | 0 | 0 | +0 | — |
| TRIM-4 | 7.6867 | 7.6867 | +0 | — |
| UTIL-INTERVAL | 0 | 0 | +0 | — |
| UTIL-MONTHLY | 1440 | 1440 | +0 | — |
| VAV-1 | 33.1156 | 33.1156 | +0 | — |
| VAV-2 | 91.5567 | 91.5567 | +0 | — |
| VAV-3 | 0 | 0 | +0 | — |
| VAV-4 | 0 | 0 | +0 | — |
| VAV-5 | 21.1636 | 21.1636 | +0 | — |
| VAV-6 | 4.6525 | 4.6525 | +0 | — |
| VAV-7 | 100.0736 | 100.0736 | +0 | — |
| VAV-AHU-LEAVE | 40.8419 | 17.7431 | -23.0989 |  |
| VAV-REHEAT | 8.3219 | 0 | -8.3219 |  |
| VAV-REHEAT-LEAK | 0 | 0 | +0 | — |
| VLV-1 | 4.9297 | 47.0147 | +42.085 | Heating-only intervals on signed load; inactive cooling side effects. |
| WX-1 | 0 | 0 | +0 | — |
| XS-CLIP | 0 | 0 | +0 | — |
| XS-COPY | 0 | 0 | +0 | — |
| XS-MIX | 3.5108 | 3.5108 | +0 | — |
| ZONE-CO2-HI | 0 | 0 | +0 | — |
| ZONE-COMFORT-PCT | 0 | 0 | +0 | — |
| ZONE-RH | 0 | 0 | +0 | — |
| ZONE-TEMP-SP | 7.0928 | 7.0928 | +0 | — |

### inject (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 152.5 | 176.8333 | +24.3333 |  |
| AHU-DUCTHI | 4 | 4 | +0 | — |
| AHU-HTG-VLV-POS | 182.1667 | 188.4167 | +6.25 |  |
| AHU-OA-DMP-POS | 159.0833 | 159.0833 | +0 | — |
| AHU-SATDEV | 44.75 | 44.75 | +0 | — |
| AHU-SIMUL | 64.5833 | 4 | -60.5833 | Healthy AHUs: no both-valves-open; sick window A forces heat only (cooling zeroed). |
| AVG-ZONE-TEMP | 0 | 0 | +0 | — |
| CHW-1 | 8.9167 | 8.9167 | +0 | — |
| CHW-2 | 24.6667 | 24.6667 | +0 | — |
| CHW-3 | 2 | 2 | +0 | — |
| CHW-4 | 2 | 2 | +0 | — |
| CHW-NOLOAD-1 | 73.25 | 73.25 | +0 | — |
| CMD-1 | 39.9167 | 39.9167 | +0 | — |
| COIL-PERF | 2.1667 | 5.5 | +3.3333 | Concurrent coil commands reduced on healthy units; sick window tweak may add a few h. |
| CW-APR-1 | 14.5833 | 14.5833 | +0 | — |
| CW-FAN-1 | 12.75 | 12.75 | +0 | — |
| CW-OPT-1 | 1.8333 | 1.8333 | +0 | — |
| DMP-1 | 9.5 | 9.5 | +0 | — |
| ECON-1 | 9.5 | 9.5 | +0 | — |
| ECON-2 | 35.0833 | 35.0833 | +0 | — |
| ECON-3 | 31.8333 | 14.0833 | -17.75 | Less false plant conflict when healthy valves no longer overlap. |
| ECON-4 | 0.25 | 0.25 | +0 | — |
| ECON-5 | 1.9167 | 1.9167 | +0 | — |
| ECON-6 | 1.9167 | 1.9167 | +0 | — |
| ECON-7 | 46.5 | 26.8333 | -19.6667 | Same family as ECON-3. |
| FAN-RUNTIME-HOURS | 0 | 0 | +0 | — |
| FAULT-ELAPSED-HOURS | 41.3333 | 41.3333 | +0 | — |
| FC1 | 7.75 | 7.75 | +0 | — |
| FC10 | 4.9167 | 1.1667 | -3.75 |  |
| FC11 | 1.75 | 0 | -1.75 |  |
| FC12 | 11.9167 | 7.3333 | -4.5833 |  |
| FC13-SAT-HIGH | 2.8333 | 2.8333 | +0 | — |
| FC14 | 0.8333 | 0.8333 | +0 | — |
| FC15 | 2.75 | 2.1667 | -0.5833 |  |
| FC2 | 5.0833 | 5.0833 | +0 | — |
| FC3 | 0.6667 | 0.6667 | +0 | — |
| FC4 | 2.0833 | 2.0833 | +0 | — |
| FC5 | 68.9167 | 49.3333 | -19.5833 |  |
| FC6 | 102.4167 | 102.4167 | +0 | — |
| FC7 | 7.5 | 7.5 | +0 | — |
| FC8 | 17.0833 | 55.4167 | +38.3333 | Downstream of valve / economizer mix. |
| FC9 | 7.1667 | 31.5 | +24.3333 | Downstream of valve / economizer mix. |
| FCU-CLG-COIL | 1.8333 | 1.8333 | +0 | — |
| FCU-CO2-DAMPER | 1.8333 | 1.8333 | +0 | — |
| FCU-DAMPER-POS | 1.8333 | 1.8333 | +0 | — |
| FCU-DEADBAND | 3 | 3 | +0 | — |
| FCU-HTG-COIL | 8.5833 | 8.5833 | +0 | — |
| FCU-MODE-CYCLE | 41.6667 | 107.5833 | +65.9167 | Mode/valve timing on synthetic plant. |
| FCU-SENSOR-NULL | 68.25 | 68.25 | +0 | — |
| FCU-VALVE-PASS-CLG | 17.5833 | 22.25 | +4.6667 |  |
| FCU-VALVE-PASS-HTG | 1.8333 | 1.8333 | +0 | — |
| FILTER-LOAD | 1.75 | 1.75 | +0 | — |
| HP-1 | 1.4167 | 1.4167 | +0 | — |
| HW-OAT-1 | 85.75 | 85.75 | +0 | — |
| MECH-OAT-1 | 6.0833 | 6.0833 | +0 | — |
| OA-1 | 0.0833 | 0.0833 | +0 | — |
| OAT-METEO | 64.0833 | 64.0833 | +0 | — |
| PID-HUNT-1 | 3.8333 | 3.8333 | +0 | — |
| RESET-1 | 83.9167 | 83.9167 | +0 | — |
| SCHED-1 | 23.75 | 23.75 | +0 | — |
| SCHED-247 | 71 | 71 | +0 | — |
| SCHED-MOTOR-OFFHRS | 12 | 12 | +0 | — |
| SHORT-CYCLE | 2 | 2 | +0 | — |
| SV-FLATLINE | 14 | 14 | +0 | — |
| SV-RANGE | 0.25 | 0.25 | +0 | — |
| SV-RATE | 66 | 66 | +0 | — |
| SV-SPIKE | 1.0833 | 1.0833 | +0 | — |
| SV-STALE | 51.75 | 51.75 | +0 | — |
| TRIM-1 | 1.5833 | 1.5833 | +0 | — |
| TRIM-3 | 1.25 | 1.25 | +0 | — |
| TRIM-4 | 3.5833 | 3.5833 | +0 | — |
| UTIL-INTERVAL | 0 | 0 | +0 | — |
| UTIL-MONTHLY | 1440 | 1440 | +0 | — |
| VAV-1 | 29 | 29 | +0 | — |
| VAV-2 | 70.5833 | 70.5833 | +0 | — |
| VAV-3 | 2 | 2 | +0 | — |
| VAV-4 | 1.9167 | 1.9167 | +0 | — |
| VAV-5 | 35 | 35 | +0 | — |
| VAV-6 | 9.5833 | 9.5833 | +0 | — |
| VAV-7 | 107.3333 | 107.3333 | +0 | — |
| VAV-AHU-LEAVE | 44.3333 | 20.75 | -23.5833 |  |
| VAV-REHEAT | 8.0833 | 1.8333 | -6.25 |  |
| VAV-REHEAT-LEAK | 1.8333 | 1.8333 | +0 | — |
| VLV-1 | 23.75 | 67.3333 | +43.5833 | Heating-only intervals on signed load; inactive cooling side effects. |
| WX-1 | 1.25 | 1.25 | +0 | — |
| XS-CLIP | 43.0833 | 43.0833 | +0 | — |
| XS-COPY | 2.0833 | 2.0833 | +0 | — |
| XS-MIX | 5.5833 | 5.5833 | +0 | — |
| ZONE-CO2-HI | 1.8333 | 1.8333 | +0 | — |
| ZONE-COMFORT-PCT | 0 | 0 | +0 | — |
| ZONE-RH | 1.8333 | 1.8333 | +0 | — |
| ZONE-TEMP-SP | 1.8333 | 1.8333 | +0 | — |
