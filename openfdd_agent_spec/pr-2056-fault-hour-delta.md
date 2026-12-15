# PR #2056 — fault-hour delta (release `b915dea8` → head)

SQL `duckdb-py`, summed over equipment. Profiles **basic / edge / inject**, **4×3**, seed **0**.

<!-- content generated at c6ef7503 review; see PR comments -->### basic (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 100.25 | 122.0 | +21.7500 | Expected: single signed load changes cooling command waveform vs independent wave; command/feedback pairs still aligned in generator — modest hour shift. |
| AHU-DUCTHI | 0.0 | 0.0 | +0.0000 | — |
| AHU-HTG-VLV-POS | 133.9167 | 141.1667 | +7.2500 | Expected: signed-load heating command waveform change (still cmd==feedback in data). |
| AHU-OA-DMP-POS | 107.0 | 107.0 | +0.0000 | — |
| AHU-SATDEV | 26.5833 | 26.5833 | +0.0000 | — |
| AHU-SIMUL | 64.6667 | 6.0833 | -58.5834 | Expected: healthy AHUs no longer have both valves open; removes false simultaneous-cooling/heating hits on AHU-1/3/4 (sick AHU-2 only). |
| AVG-ZONE-TEMP | 0.0 | 0.0 | +0.0000 | — |
| CHW-1 | 7.0833 | 7.0833 | +0.0000 | — |
| CHW-2 | 23.6667 | 23.6667 | +0.0000 | — |
| CHW-3 | 0.0 | 0.0 | +0.0000 | — |
| CHW-4 | 0.0 | 0.0 | +0.0000 | — |
| CHW-NOLOAD-1 | 72.1667 | 72.1667 | +0.0000 | — |
| CMD-1 | 56.75 | 56.75 | +0.0000 | — |
| COIL-PERF | 2.0 | 0.1667 | -1.8333 | Expected: fewer concurrent heating+cooling commands → fewer coil performance conflicts. |
| CW-APR-1 | 14.5833 | 14.5833 | +0.0000 | — |
| CW-FAN-1 | 12.75 | 12.75 | +0.0000 | — |
| CW-OPT-1 | 0.0 | 0.0 | +0.0000 | — |
| DMP-1 | 9.5 | 9.5 | +0.0000 | — |
| ECON-1 | 7.5833 | 7.5833 | +0.0000 | — |
| ECON-2 | 33.5 | 33.5 | +0.0000 | — |
| ECON-3 | 31.9167 | 13.1667 | -18.7500 | Expected: less false economizer/coil conflict when both valves were open. |
| ECON-4 | 0.0 | 0.0 | +0.0000 | — |
| ECON-5 | 0.0 | 0.0 | +0.0000 | — |
| ECON-6 | 0.0 | 0.0 | +0.0000 | — |
| ECON-7 | 48.75 | 31.6667 | -17.0833 | Expected: same as ECON-3 family — heating/cooling plant state cleaner on healthy AHUs. |
| FAN-RUNTIME-HOURS | 0.0 | 0.0 | +0.0000 | — |
| FAULT-ELAPSED-HOURS | 40.8333 | 40.8333 | +0.0000 | — |
| FC1 | 7.75 | 7.75 | +0.0000 | — |
| FC10 | 4.8333 | 1.0 | -3.8333 | Expected: downstream of valve/coils state on synthetic AHUs. |
| FC11 | 1.6667 | 0.0 | -1.6667 | Expected: heating/economizer state mix shift. |
| FC12 | 9.0833 | 4.5 | -4.5833 | Expected: downstream of economizer/valve state changes. |
| FC13-SAT-HIGH | 0.0 | 0.0 | +0.0000 | — |
| FC14 | 0.0 | 0.0 | +0.0000 | — |
| FC15 | 0.0 | 0.0 | +0.0000 | — |
| FC2 | 3.3333 | 3.3333 | +0.0000 | — |
| FC3 | 0.6667 | 0.6667 | +0.0000 | — |
| FC4 | 0.0 | 0.0 | +0.0000 | — |
| FC5 | 74.6667 | 55.0 | -19.6667 | Expected: valve exclusivity + discharge physics alter coil/economizer state mix; fewer FC5 hits. |
| FC6 | 82.1667 | 82.1667 | +0.0000 | — |
| FC7 | 7.5 | 7.5 | +0.0000 | — |
| FC8 | 13.25 | 54.1667 | +40.9167 | Expected: more economizer hours with cooling inactive (exclusive valves); SAT ≠ MAT while dampers economize trips FC8 more often; not simultaneous-valve artifact. |
| FC9 | 8.0 | 34.8333 | +26.8333 | Same economizer + inactive-cooling pattern as FC8 while OAT high vs SAT SP. |
| FCU-CLG-COIL | 0.0 | 0.0 | +0.0000 | — |
| FCU-CO2-DAMPER | 0.0 | 0.0 | +0.0000 | — |
| FCU-DAMPER-POS | 0.0 | 0.0 | +0.0000 | — |
| FCU-DEADBAND | 0.0 | 0.0 | +0.0000 | — |
| FCU-HTG-COIL | 7.25 | 7.25 | +0.0000 | — |
| FCU-MODE-CYCLE | 55.75 | 94.0833 | +38.3333 | Expected: VAV discharge now follows inlet + reheat (#2011); terminal reheat cycling changes FCU mode detections on synthetic boxes. |
| FCU-SENSOR-NULL | 0.0 | 0.0 | +0.0000 | — |
| FCU-VALVE-PASS-CLG | 3.0 | 10.6667 | +7.6667 | Expected: reheat/discharge path changes when AHU cooling valve pattern changes. |
| FCU-VALVE-PASS-HTG | 0.0 | 0.0 | +0.0000 | — |
| FILTER-LOAD | 0.0 | 0.0 | +0.0000 | — |
| HP-1 | 1.4167 | 1.4167 | +0.0000 | — |
| HW-OAT-1 | 85.75 | 85.75 | +0.0000 | — |
| MECH-OAT-1 | 6.0833 | 6.0833 | +0.0000 | — |
| OA-1 | 0.0 | 0.0 | +0.0000 | — |
| OAT-METEO | 57.75 | 57.75 | +0.0000 | — |
| PID-HUNT-1 | 0.0 | 0.0 | +0.0000 | — |
| RESET-1 | 69.6667 | 69.6667 | +0.0000 | — |
| SCHED-1 | 5.5833 | 5.5833 | +0.0000 | — |
| SCHED-247 | 0.0 | 0.0 | +0.0000 | — |
| SCHED-MOTOR-OFFHRS | 2.0 | 2.0 | +0.0000 | — |
| SHORT-CYCLE | 0.0 | 0.0 | +0.0000 | — |
| SV-FLATLINE | 7.0 | 7.0 | +0.0000 | — |
| SV-RANGE | 0.25 | 0.25 | +0.0000 | — |
| SV-RATE | 58.0 | 58.0 | +0.0000 | — |
| SV-SPIKE | 0.0 | 0.0 | +0.0000 | — |
| SV-STALE | 0.0 | 0.0 | +0.0000 | — |
| TRIM-1 | 0.0 | 0.0 | +0.0000 | — |
| TRIM-3 | 1.25 | 1.25 | +0.0000 | — |
| TRIM-4 | 3.5833 | 3.5833 | +0.0000 | — |
| UTIL-INTERVAL | 0.0 | 0.0 | +0.0000 | — |
| UTIL-MONTHLY | 1440.0 | 1440.0 | +0.0000 | — |
| VAV-1 | 27.6667 | 27.6667 | +0.0000 | — |
| VAV-2 | 100.3333 | 100.3333 | +0.0000 | — |
| VAV-3 | 0.0 | 0.0 | +0.0000 | — |
| VAV-4 | 0.0 | 0.0 | +0.0000 | — |
| VAV-5 | 16.25 | 16.25 | +0.0000 | — |
| VAV-6 | 9.5833 | 9.5833 | +0.0000 | — |
| VAV-7 | 88.6667 | 88.6667 | +0.0000 | — |
| VAV-AHU-LEAVE | 36.8333 | 20.75 | -16.0833 | Expected: #2011 inlet/discharge decoupling + exclusive AHU valves change VAV leave-air relation vs upstream. |
| VAV-REHEAT | 6.4167 | 0.0 | -6.4167 | Expected: #2011 discharge ≈ inlet when reheat valve ≤5% — clears false reheat-on-box faults on sick AHU-2 window. |
| VAV-REHEAT-LEAK | 0.0 | 0.0 | +0.0000 | — |
| VLV-1 | 5.8333 | 53.1667 | +47.3334 | Expected side effect: longer heating-only occupied periods (cooling cmd ≤5%). VLV-1 faults when cooling is commanded shut but DAT < SAT SP or DAT < MAT; unchanged coil/DAT physics with heating active looks like a “leak” to the rule — not re-planted overlap. |
| WX-1 | 0.0 | 0.0 | +0.0000 | — |
| XS-CLIP | 0.0 | 0.0 | +0.0000 | — |
| XS-COPY | 0.0 | 0.0 | +0.0000 | — |
| XS-MIX | 4.0 | 4.0 | +0.0000 | — |
| ZONE-CO2-HI | 0.0 | 0.0 | +0.0000 | — |
| ZONE-COMFORT-PCT | 0.0 | 0.0 | +0.0000 | — |
| ZONE-RH | 0.0 | 0.0 | +0.0000 | — |
| ZONE-TEMP-SP | 0.0 | 0.0 | +0.0000 | — |

**Moved:** 17 rules.

### edge (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 114.5719 | 132.2772 | +17.7053 | Expected: single signed load changes cooling command waveform vs independent wave; command/feedback pairs still aligned in generator — modest hour shift. |
| AHU-DUCTHI | 0.0 | 0.0 | +0.0000 | — |
| AHU-HTG-VLV-POS | 137.0522 | 160.3936 | +23.3414 | Expected: signed-load heating command waveform change (still cmd==feedback in data). |
| AHU-OA-DMP-POS | 120.9561 | 120.9561 | +0.0000 | — |
| AHU-SATDEV | 26.485 | 26.485 | +0.0000 | — |
| AHU-SIMUL | 48.8728 | 2.4142 | -46.4586 | Expected: healthy AHUs no longer have both valves open; removes false simultaneous-cooling/heating hits on AHU-1/3/4 (sick AHU-2 only). |
| AVG-ZONE-TEMP | 0.0 | 0.0 | +0.0000 | — |
| CHW-1 | 0.0 | 0.0 | +0.0000 | — |
| CHW-2 | 19.4272 | 19.4272 | +0.0000 | — |
| CHW-3 | 0.0 | 0.0 | +0.0000 | — |
| CHW-4 | 0.0 | 0.0 | +0.0000 | — |
| CHW-NOLOAD-1 | 77.0603 | 77.0603 | +0.0000 | — |
| CMD-1 | 54.6175 | 54.6175 | +0.0000 | — |
| COIL-PERF | 2.0467 | 2.5925 | +0.5458 | Expected: fewer concurrent heating+cooling commands → fewer coil performance conflicts. |
| CW-APR-1 | 20.5797 | 20.5797 | +0.0000 | — |
| CW-FAN-1 | 18.1703 | 18.1703 | +0.0000 | — |
| CW-OPT-1 | 0.0 | 0.0 | +0.0000 | — |
| DMP-1 | 14.3994 | 14.3994 | +0.0000 | — |
| ECON-1 | 14.5942 | 14.5942 | +0.0000 | — |
| ECON-2 | 32.0889 | 32.0889 | +0.0000 | — |
| ECON-3 | 53.4186 | 27.0517 | -26.3669 | Expected: less false economizer/coil conflict when both valves were open. |
| ECON-4 | 0.0 | 0.0 | +0.0000 | — |
| ECON-5 | 0.0 | 0.0 | +0.0000 | — |
| ECON-6 | 0.0 | 0.0 | +0.0000 | — |
| ECON-7 | 47.4839 | 38.8947 | -8.5892 | Expected: same as ECON-3 family — heating/cooling plant state cleaner on healthy AHUs. |
| FAN-RUNTIME-HOURS | 0.0 | 0.0 | +0.0000 | — |
| FAULT-ELAPSED-HOURS | 45.6017 | 45.6017 | +0.0000 | — |
| FC1 | 0.0 | 0.0 | +0.0000 | — |
| FC10 | 14.8219 | 7.5036 | -7.3183 | Expected: downstream of valve/coils state on synthetic AHUs. |
| FC11 | 6.9756 | 4.3883 | -2.5873 | Expected: heating/economizer state mix shift. |
| FC12 | 2.5672 | 0.9919 | -1.5753 | Expected: downstream of economizer/valve state changes. |
| FC13-SAT-HIGH | 0.0 | 0.0 | +0.0000 | — |
| FC14 | 0.0 | 0.0 | +0.0000 | — |
| FC15 | 0.0 | 0.0 | +0.0000 | — |
| FC2 | 0.0 | 0.0 | +0.0000 | — |
| FC3 | 3.2778 | 3.2778 | +0.0000 | — |
| FC4 | 0.0 | 0.0 | +0.0000 | — |
| FC5 | 56.5664 | 46.2881 | -10.2783 | Expected: valve exclusivity + discharge physics alter coil/economizer state mix; fewer FC5 hits. |
| FC6 | 70.2517 | 70.2517 | +0.0000 | — |
| FC7 | 0.0 | 0.0 | +0.0000 | — |
| FC8 | 11.1475 | 47.4647 | +36.3172 | Expected: more economizer hours with cooling inactive (exclusive valves); SAT ≠ MAT while dampers economize trips FC8 more often; not simultaneous-valve artifact. |
| FC9 | 8.8986 | 36.9319 | +28.0333 | Same economizer + inactive-cooling pattern as FC8 while OAT high vs SAT SP. |
| FCU-CLG-COIL | 0.0 | 0.2747 | +0.2747 | Edge only tiny move from VAV/discharge + plant state (0 → 0.27 h). |
| FCU-CO2-DAMPER | 0.0 | 0.0 | +0.0000 | — |
| FCU-DAMPER-POS | 0.0 | 0.0 | +0.0000 | — |
| FCU-DEADBAND | 0.0 | 0.0 | +0.0000 | — |
| FCU-HTG-COIL | 0.0 | 0.0 | +0.0000 | — |
| FCU-MODE-CYCLE | 70.5333 | 66.9808 | -3.5525 | Expected: VAV discharge now follows inlet + reheat (#2011); terminal reheat cycling changes FCU mode detections on synthetic boxes. |
| FCU-SENSOR-NULL | 0.0 | 0.0 | +0.0000 | — |
| FCU-VALVE-PASS-CLG | 2.5556 | 8.8858 | +6.3302 | Expected: reheat/discharge path changes when AHU cooling valve pattern changes. |
| FCU-VALVE-PASS-HTG | 0.0 | 0.0 | +0.0000 | — |
| FILTER-LOAD | 0.0 | 0.0 | +0.0000 | — |
| HP-1 | 2.4756 | 2.4756 | +0.0000 | — |
| HW-OAT-1 | 80.5342 | 80.5342 | +0.0000 | — |
| MECH-OAT-1 | 52.2383 | 52.2383 | +0.0000 | — |
| OA-1 | 0.0 | 0.0 | +0.0000 | — |
| OAT-METEO | 57.4319 | 57.4319 | +0.0000 | — |
| PID-HUNT-1 | 0.0 | 0.0 | +0.0000 | — |
| RESET-1 | 57.6906 | 57.6906 | +0.0000 | — |
| SCHED-1 | 5.4272 | 5.4272 | +0.0000 | — |
| SCHED-247 | 0.0 | 0.0 | +0.0000 | — |
| SCHED-MOTOR-OFFHRS | 1.9117 | 1.9117 | +0.0000 | — |
| SHORT-CYCLE | 0.0 | 0.0 | +0.0000 | — |
| SV-FLATLINE | 16.3394 | 16.3394 | +0.0000 | — |
| SV-RANGE | 5.8661 | 5.8661 | +0.0000 | — |
| SV-RATE | 57.2711 | 57.2711 | +0.0000 | — |
| SV-SPIKE | 0.2128 | 0.2128 | +0.0000 | — |
| SV-STALE | 85.5339 | 85.5339 | +0.0000 | — |
| TRIM-1 | 0.0 | 0.0 | +0.0000 | — |
| TRIM-3 | 0.0 | 0.0 | +0.0000 | — |
| TRIM-4 | 7.6867 | 7.6867 | +0.0000 | — |
| UTIL-INTERVAL | 0.0 | 0.0 | +0.0000 | — |
| UTIL-MONTHLY | 1440.0 | 1440.0 | +0.0000 | — |
| VAV-1 | 33.1156 | 33.1156 | +0.0000 | — |
| VAV-2 | 91.5567 | 91.5567 | +0.0000 | — |
| VAV-3 | 0.0 | 0.0 | +0.0000 | — |
| VAV-4 | 0.0 | 0.0 | +0.0000 | — |
| VAV-5 | 21.1636 | 21.1636 | +0.0000 | — |
| VAV-6 | 4.6525 | 4.6525 | +0.0000 | — |
| VAV-7 | 100.0736 | 100.0736 | +0.0000 | — |
| VAV-AHU-LEAVE | 40.8419 | 17.7431 | -23.0988 | Expected: #2011 inlet/discharge decoupling + exclusive AHU valves change VAV leave-air relation vs upstream. |
| VAV-REHEAT | 8.3219 | 0.0 | -8.3219 | Expected: #2011 discharge ≈ inlet when reheat valve ≤5% — clears false reheat-on-box faults on sick AHU-2 window. |
| VAV-REHEAT-LEAK | 0.0 | 0.0 | +0.0000 | — |
| VLV-1 | 4.9297 | 47.0147 | +42.0850 | Expected side effect: longer heating-only occupied periods (cooling cmd ≤5%). VLV-1 faults when cooling is commanded shut but DAT < SAT SP or DAT < MAT; unchanged coil/DAT physics with heating active looks like a “leak” to the rule — not re-planted overlap. |
| WX-1 | 0.0 | 0.0 | +0.0000 | — |
| XS-CLIP | 0.0 | 0.0 | +0.0000 | — |
| XS-COPY | 0.0 | 0.0 | +0.0000 | — |
| XS-MIX | 3.5108 | 3.5108 | +0.0000 | — |
| ZONE-CO2-HI | 0.0 | 0.0 | +0.0000 | — |
| ZONE-COMFORT-PCT | 0.0 | 0.0 | +0.0000 | — |
| ZONE-RH | 0.0 | 0.0 | +0.0000 | — |
| ZONE-TEMP-SP | 7.0928 | 7.0928 | +0.0000 | — |

**Moved:** 18 rules.

### inject (4×3, seed 0) — SQL duckdb-py fault hours (summed over equipment)

| Rule | before | after | Δ | Notes |
|---|---:|---:|---:|---|
| AHU-CLG-VLV-POS | 152.5 | 174.1667 | +21.6667 | Expected: single signed load changes cooling command waveform vs independent wave; command/feedback pairs still aligned in generator — modest hour shift. |
| AHU-DUCTHI | 4.0 | 4.0 | +0.0000 | — |
| AHU-HTG-VLV-POS | 182.1667 | 188.4167 | +6.2500 | Expected: signed-load heating command waveform change (still cmd==feedback in data). |
| AHU-OA-DMP-POS | 159.0833 | 159.0833 | +0.0000 | — |
| AHU-SATDEV | 44.75 | 44.75 | +0.0000 | — |
| AHU-SIMUL | 64.5833 | 10.0833 | -54.5000 | Expected: healthy AHUs no longer have both valves open; removes false simultaneous-cooling/heating hits on AHU-1/3/4 (sick AHU-2 only). |
| AVG-ZONE-TEMP | 0.0 | 0.0 | +0.0000 | — |
| CHW-1 | 8.9167 | 8.9167 | +0.0000 | — |
| CHW-2 | 24.6667 | 24.6667 | +0.0000 | — |
| CHW-3 | 2.0 | 2.0 | +0.0000 | — |
| CHW-4 | 2.0 | 2.0 | +0.0000 | — |
| CHW-NOLOAD-1 | 73.25 | 73.25 | +0.0000 | — |
| CMD-1 | 39.9167 | 39.9167 | +0.0000 | — |
| COIL-PERF | 2.1667 | 0.5833 | -1.5834 | Expected: fewer concurrent heating+cooling commands → fewer coil performance conflicts. |
| CW-APR-1 | 14.5833 | 14.5833 | +0.0000 | — |
| CW-FAN-1 | 12.75 | 12.75 | +0.0000 | — |
| CW-OPT-1 | 1.8333 | 1.8333 | +0.0000 | — |
| DMP-1 | 9.5 | 9.5 | +0.0000 | — |
| ECON-1 | 9.5 | 9.5 | +0.0000 | — |
| ECON-2 | 35.0833 | 35.0833 | +0.0000 | — |
| ECON-3 | 31.8333 | 14.9167 | -16.9166 | Expected: less false economizer/coil conflict when both valves were open. |
| ECON-4 | 0.25 | 0.25 | +0.0000 | — |
| ECON-5 | 1.9167 | 1.9167 | +0.0000 | — |
| ECON-6 | 1.9167 | 1.9167 | +0.0000 | — |
| ECON-7 | 46.5 | 29.8333 | -16.6667 | Expected: same as ECON-3 family — heating/cooling plant state cleaner on healthy AHUs. |
| FAN-RUNTIME-HOURS | 0.0 | 0.0 | +0.0000 | — |
| FAULT-ELAPSED-HOURS | 41.3333 | 41.3333 | +0.0000 | — |
| FC1 | 7.75 | 7.75 | +0.0000 | — |
| FC10 | 4.9167 | 1.1667 | -3.7500 | Expected: downstream of valve/coils state on synthetic AHUs. |
| FC11 | 1.75 | 0.0 | -1.7500 | Expected: heating/economizer state mix shift. |
| FC12 | 11.9167 | 7.3333 | -4.5834 | Expected: downstream of economizer/valve state changes. |
| FC13-SAT-HIGH | 2.8333 | 2.8333 | +0.0000 | — |
| FC14 | 0.8333 | 0.8333 | +0.0000 | — |
| FC15 | 2.75 | 2.1667 | -0.5833 | Inject-only small move from coil window timing with new discharge path. |
| FC2 | 5.0833 | 5.0833 | +0.0000 | — |
| FC3 | 0.6667 | 0.6667 | +0.0000 | — |
| FC4 | 2.0833 | 2.0833 | +0.0000 | — |
| FC5 | 68.9167 | 51.6667 | -17.2500 | Expected: valve exclusivity + discharge physics alter coil/economizer state mix; fewer FC5 hits. |
| FC6 | 102.4167 | 102.4167 | +0.0000 | — |
| FC7 | 7.5 | 7.5 | +0.0000 | — |
| FC8 | 17.0833 | 52.0 | +34.9167 | Expected: more economizer hours with cooling inactive (exclusive valves); SAT ≠ MAT while dampers economize trips FC8 more often; not simultaneous-valve artifact. |
| FC9 | 7.1667 | 30.6667 | +23.5000 | Same economizer + inactive-cooling pattern as FC8 while OAT high vs SAT SP. |
| FCU-CLG-COIL | 1.8333 | 1.8333 | +0.0000 | — |
| FCU-CO2-DAMPER | 1.8333 | 1.8333 | +0.0000 | — |
| FCU-DAMPER-POS | 1.8333 | 1.8333 | +0.0000 | — |
| FCU-DEADBAND | 3.0 | 3.0 | +0.0000 | — |
| FCU-HTG-COIL | 8.5833 | 8.5833 | +0.0000 | — |
| FCU-MODE-CYCLE | 41.6667 | 107.5833 | +65.9166 | Expected: VAV discharge now follows inlet + reheat (#2011); terminal reheat cycling changes FCU mode detections on synthetic boxes. |
| FCU-SENSOR-NULL | 68.25 | 68.25 | +0.0000 | — |
| FCU-VALVE-PASS-CLG | 17.5833 | 22.25 | +4.6667 | Expected: reheat/discharge path changes when AHU cooling valve pattern changes. |
| FCU-VALVE-PASS-HTG | 1.8333 | 1.8333 | +0.0000 | — |
| FILTER-LOAD | 1.75 | 1.75 | +0.0000 | — |
| HP-1 | 1.4167 | 1.4167 | +0.0000 | — |
| HW-OAT-1 | 85.75 | 85.75 | +0.0000 | — |
| MECH-OAT-1 | 6.0833 | 6.0833 | +0.0000 | — |
| OA-1 | 0.0833 | 0.0833 | +0.0000 | — |
| OAT-METEO | 64.0833 | 64.0833 | +0.0000 | — |
| PID-HUNT-1 | 3.8333 | 3.8333 | +0.0000 | — |
| RESET-1 | 83.9167 | 83.9167 | +0.0000 | — |
| SCHED-1 | 23.75 | 23.75 | +0.0000 | — |
| SCHED-247 | 71.0 | 71.0 | +0.0000 | — |
| SCHED-MOTOR-OFFHRS | 12.0 | 12.0 | +0.0000 | — |
| SHORT-CYCLE | 2.0 | 2.0 | +0.0000 | — |
| SV-FLATLINE | 14.0 | 14.0 | +0.0000 | — |
| SV-RANGE | 0.25 | 0.25 | +0.0000 | — |
| SV-RATE | 66.0 | 66.0 | +0.0000 | — |
| SV-SPIKE | 1.0833 | 1.0833 | +0.0000 | — |
| SV-STALE | 51.75 | 51.75 | +0.0000 | — |
| TRIM-1 | 1.5833 | 1.5833 | +0.0000 | — |
| TRIM-3 | 1.25 | 1.25 | +0.0000 | — |
| TRIM-4 | 3.5833 | 3.5833 | +0.0000 | — |
| UTIL-INTERVAL | 0.0 | 0.0 | +0.0000 | — |
| UTIL-MONTHLY | 1440.0 | 1440.0 | +0.0000 | — |
| VAV-1 | 29.0 | 29.0 | +0.0000 | — |
| VAV-2 | 70.5833 | 70.5833 | +0.0000 | — |
| VAV-3 | 2.0 | 2.0 | +0.0000 | — |
| VAV-4 | 1.9167 | 1.9167 | +0.0000 | — |
| VAV-5 | 35.0 | 35.0 | +0.0000 | — |
| VAV-6 | 9.5833 | 9.5833 | +0.0000 | — |
| VAV-7 | 107.3333 | 107.3333 | +0.0000 | — |
| VAV-AHU-LEAVE | 44.3333 | 20.75 | -23.5833 | Expected: #2011 inlet/discharge decoupling + exclusive AHU valves change VAV leave-air relation vs upstream. |
| VAV-REHEAT | 8.0833 | 1.8333 | -6.2500 | Expected: #2011 discharge ≈ inlet when reheat valve ≤5% — clears false reheat-on-box faults on sick AHU-2 window. |
| VAV-REHEAT-LEAK | 1.8333 | 1.8333 | +0.0000 | — |
| VLV-1 | 23.75 | 64.0 | +40.2500 | Expected side effect: longer heating-only occupied periods (cooling cmd ≤5%). VLV-1 faults when cooling is commanded shut but DAT < SAT SP or DAT < MAT; unchanged coil/DAT physics with heating active looks like a “leak” to the rule — not re-planted overlap. |
| WX-1 | 1.25 | 1.25 | +0.0000 | — |
| XS-CLIP | 43.0833 | 43.0833 | +0.0000 | — |
| XS-COPY | 2.0833 | 2.0833 | +0.0000 | — |
| XS-MIX | 5.5833 | 5.5833 | +0.0000 | — |
| ZONE-CO2-HI | 1.8333 | 1.8333 | +0.0000 | — |
| ZONE-COMFORT-PCT | 0.0 | 0.0 | +0.0000 | — |
| ZONE-RH | 1.8333 | 1.8333 | +0.0000 | — |
| ZONE-TEMP-SP | 1.8333 | 1.8333 | +0.0000 | — |

**Moved:** 18 rules.
